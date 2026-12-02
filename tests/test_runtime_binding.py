import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from zipfile import ZipFile

from jevduo.execution.runtime_binding import (
    NEXAU_REVISION,
    actor_environment,
    bind,
    metadata,
    packages,
    verify_bound,
)


class RuntimeBindingTest(unittest.TestCase):
    def fixture(self, root, site=None):
        site = site or root / "site-packages"
        (root / "desktop_env").mkdir()
        for name in ("python", "worker.sh", "base.qcow2", "desktop_env/desktop_env.py"):
            (root / name).write_text("fixture")
        wheel = root / "jevduo-0.3.0-py3-none-any.whl"
        inventory = {}
        for name in ("jevduo", "nexau", "jevduo-infra"):
            module = name.replace("-", "_")
            dist = f"{module}-0.3.0.dist-info"
            payload = {
                f"{module}/__init__.py": b"VALUE = 1\n",
                f"{dist}/METADATA": f"Name: {name}\nVersion: 0.3.0\n".encode(),
            }
            if name == "jevduo":
                with ZipFile(wheel, "w") as archive:
                    for path, content in payload.items():
                        archive.writestr(path, content)
                    archive.writestr(f"{dist}/RECORD", "")
            origin = {"url": wheel.as_uri()} if name == "jevduo" else {
                "url": "https://example.invalid/package", "vcs_info": {"commit_id": NEXAU_REVISION},
            }
            payload[f"{dist}/direct_url.json"] = json.dumps(origin).encode()
            payload[f"{dist}/RECORD"] = "".join(f"{path},,\n" for path in payload).encode()
            files = []
            for path, content in payload.items():
                target = site / path
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                files.append({**metadata(target), "resolved": str(target.resolve())})
            inventory[name] = {
                "version": "0.3.0", "editable": False, "vcs_commit": NEXAU_REVISION,
                "origin_url": origin["url"], "root": str(site), "files": files,
            }
        manifest = root / "actor.json"
        manifest.write_text(json.dumps({
            "tag": "v-test", "commit": "fixture", "dirty": False,
            "distribution": "jevduo", "distribution_version": "0.3.0", "wheel": metadata(wheel),
        }))
        config = {
            "runtime": {
                "mode": "release", "actor_python": str(root / "python"),
                "worker_python": str(root / "python"), "worker_script": str(root / "worker.sh"),
                "actor_manifest": str(manifest),
            },
            "benchmark": {"task_root": str(root), "vm": str(root / "base.qcow2")},
        }
        return config, inventory

    def test_release_binds_files_and_detects_replacement(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, package_info = self.fixture(root)
            with patch("jevduo.execution.runtime_binding.packages", return_value=package_info):
                runtime = bind(config)
                self.assertNotIn("harness_source", runtime)
                verify_bound(runtime)
            (root / "worker.sh").write_text("different fixture")
            with self.assertRaisesRegex(ValueError, "worker_script"):
                verify_bound(runtime)

    def test_actor_manifest_must_match_installed_distribution_version_and_wheel_source(self):
        for field, value, error in (
            ("version", "0.2.0", "distribution/version"),
            ("origin_url", "https://example.invalid/other.whl", "wheel source"),
        ):
            with self.subTest(field=field), tempfile.TemporaryDirectory() as temporary:
                config, inventory = self.fixture(Path(temporary))
                inventory["jevduo"][field] = value
                with patch("jevduo.execution.runtime_binding.packages", return_value=inventory):
                    with self.assertRaisesRegex(ValueError, error):
                        bind(config)

    def test_installed_payload_must_match_manifest_wheel_at_submission(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            config, inventory = self.fixture(root)
            (root / "site-packages/jevduo/__init__.py").write_text("VALUE = 2\n")
            with patch("jevduo.execution.runtime_binding.packages", return_value=inventory):
                with self.assertRaisesRegex(ValueError, "payload differs"):
                    bind(config)

    def test_interpreter_link_retarget_is_rejected_for_actor_and_worker(self):
        for role in ("actor", "worker"):
            with self.subTest(role=role), tempfile.TemporaryDirectory() as temporary:
                root = Path(temporary)
                config, inventory = self.fixture(root)
                link = root / f"{role}-python"
                link.symlink_to(root / "python")
                config["runtime"][f"{role}_python"] = str(link)
                with patch("jevduo.execution.runtime_binding.packages", return_value=inventory):
                    runtime = bind(config)
                replacement = root / "other-python"
                replacement.write_text("different interpreter")
                link.unlink()
                link.symlink_to(replacement)
                with self.assertRaisesRegex(ValueError, f"{role}_python"):
                    verify_bound(runtime)

    def test_real_package_inventory_detects_code_and_venv_config_changes(self):
        import venv

        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            environment = root / "environment"
            venv.EnvBuilder(with_pip=False, symlinks=True).create(environment)
            site = environment / f"lib/python{sys.version_info.major}.{sys.version_info.minor}/site-packages"
            config, _ = self.fixture(root, site)
            python = environment / "bin/python"
            config["runtime"].update(actor_python=str(python), worker_python=str(python))
            runtime = bind(config)
            verify_bound(runtime)
            self.assertIn("files", packages(python, ["jevduo"])["jevduo"])
            code = site / "jevduo/__init__.py"
            before, stat = code.read_bytes(), code.stat()
            code.write_text("VALUE = 100\n")
            with self.assertRaisesRegex(ValueError, "package file changed"):
                verify_bound(runtime)
            code.write_bytes(before)
            os.utime(code, ns=(stat.st_atime_ns, stat.st_mtime_ns))
            verify_bound(runtime)
            with (environment / "pyvenv.cfg").open("a") as stream:
                stream.write("\n# changed\n")
            with self.assertRaisesRegex(ValueError, "pyvenv.cfg"):
                verify_bound(runtime)

    def test_release_never_injects_source_paths(self):
        env = actor_environment({"mode": "release"}, {"PYTHONPATH": "/old/source", "A": "B"})
        self.assertEqual(env, {"A": "B"})
        env = actor_environment({"mode": "dev", "harness_source": "/work/harness"}, {})
        self.assertIn("/work/harness/src", env["PYTHONPATH"])



def temporary_directory():
    # An existing neutral directory prevents a source checkout from masking missing dependencies.
    return tempfile.gettempdir()
