"""Bind submission and worker environments without importing the Harness."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile

REPOSITORY = Path(__file__).resolve().parents[3]
NEXAU_REVISION = "28511d9f0362191a6c378fd441b2be55309a9e32"


def packages(python: str | Path, names: list[str]) -> dict:
    """Inspect installed code and provenance in the selected interpreter."""
    program = """
import importlib.metadata as m, json, sys
from pathlib import Path
result = {}
for name in json.loads(sys.argv[1]):
    dist = m.distribution(name)
    origin = json.loads(dist.read_text('direct_url.json') or '{}')
    files = []
    for item in dist.files or ():
        if '__pycache__' in item.parts or item.suffix in {'.pyc', '.pyo'}:
            continue
        path = Path(dist.locate_file(item)).absolute()
        stat = path.stat()
        files.append({'path': str(path), 'resolved': str(path.resolve()),
                      'bytes': stat.st_size, 'mtime_ns': stat.st_mtime_ns})
    result[name] = {'version': dist.version, 'editable': origin.get('dir_info', {}).get('editable', False),
                    'vcs_commit': origin.get('vcs_info', {}).get('commit_id'),
                    'origin_url': origin.get('url'), 'root': str(Path(dist.locate_file('')).absolute()),
                    'files': files}
print(json.dumps(result))
"""
    result = subprocess.run(
        [str(python), "-I", "-c", program, json.dumps(names)],
        capture_output=True,
        text=True,
        check=True,
        timeout=20,
    )
    return json.loads(result.stdout)


def metadata(path: str | Path) -> dict:
    path = Path(path).resolve(strict=True)
    stat = path.stat()
    return {"path": str(path), "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def _environment_files(python: str | Path) -> list[dict]:
    """The executable's original venv path determines its package environment."""
    path = Path(python).absolute().parent.parent / "pyvenv.cfg"
    return [{"path": str(path), "metadata": metadata(path) if path.exists() else None}]


def _bind_actor_wheel(manifest: dict, package: dict) -> dict:
    if manifest.get("distribution") != "jevduo" or manifest.get("distribution_version") != package["version"]:
        raise ValueError("Actor manifest distribution/version differs from the installed package")
    wheel = manifest.get("wheel")
    if not isinstance(wheel, dict) or set(wheel) != {"path", "bytes", "mtime_ns"}:
        raise ValueError("Actor manifest requires wheel file metadata")
    if metadata(wheel["path"]) != wheel:
        raise ValueError("Actor release wheel changed")
    origin = urlsplit(package.get("origin_url") or "")
    if (
        origin.scheme != "file"
        or origin.netloc not in {"", "localhost"}
        or origin.query
        or origin.fragment
        or Path(unquote(origin.path)).resolve() != Path(wheel["path"])
    ):
        raise ValueError("Installed actor wheel source differs from the release manifest")
    # Installation rewrites RECORD and adds provenance/entry-point files. Compare
    # the published payload itself, without calculating hashes or checksums.
    root = Path(package["root"])
    with ZipFile(wheel["path"]) as archive:
        for member in archive.infolist():
            relative = Path(member.filename)
            if relative.is_absolute() or ".." in relative.parts or not relative.parts:
                raise ValueError("Invalid actor wheel member")
            if member.is_dir() or member.filename.endswith(".dist-info/RECORD"):
                continue
            if relative.parts[0].endswith(".data"):
                raise ValueError("Actor release wheel must install its payload directly into site-packages")
            installed = root / relative
            if not installed.is_file() or installed.read_bytes() != archive.read(member):
                raise ValueError(f"Installed actor payload differs from release wheel: {relative}")
    return wheel


def bind(config: dict) -> dict:
    """Snapshot explicit runtime references before any cluster side effect."""
    raw = config.get("runtime", {})
    mode = raw.get("mode", "dev")
    if mode not in {"dev", "release"}:
        raise ValueError("runtime.mode must be dev or release")
    harness_root = Path(raw.get("harness_source", REPOSITORY)).resolve()
    python = Path(raw.get("actor_python", harness_root / "venv/bin/python")).absolute()
    result = {
        "mode": mode,
        "actor_python": str(python),
        "actor_interpreter": metadata(python),
        "worker_script": metadata(
            raw.get("worker_script", REPOSITORY.parent / "JevDuo-infra/infra/worker.sh")
        ),
        "benchmark_runtime": metadata(Path(config["benchmark"]["task_root"]) / "desktop_env/desktop_env.py"),
        "base_image": metadata(config["benchmark"]["vm"]),
        "actor_packages": packages(python, ["jevduo", "nexau"]),
    }
    if mode == "dev":
        result["harness_source"] = str(harness_root)
        status = subprocess.run(
            ["git", "-C", str(harness_root), "status", "--short", "--branch"],
            capture_output=True,
            text=True,
            check=True,
        )
        revision = subprocess.run(
            ["git", "-C", str(harness_root), "rev-parse", "HEAD"],
            capture_output=True,
            text=True,
            check=True,
        )
        result["harness_revision"] = revision.stdout.strip()
        result["harness_worktree"] = status.stdout.splitlines()
    else:
        # Release installs must carry their build provenance next to the environment.
        result["worker_python"] = str(Path(raw["worker_python"]).absolute())
        result["worker_interpreter"] = metadata(result["worker_python"])
        manifest = Path(raw["actor_manifest"]).resolve(strict=True)
        actor = json.loads(manifest.read_text())
        if not actor.get("tag") or not actor.get("commit") or actor.get("dirty", True):
            raise ValueError("Release actor manifest requires a clean tagged commit")
        if result["actor_packages"]["jevduo"]["editable"]:
            raise ValueError("Release actor must be installed from a wheel")
        if result["actor_packages"]["nexau"]["vcs_commit"] != NEXAU_REVISION:
            raise ValueError("Release actor NexAU revision differs from the supported revision")
        result["worker_packages"] = packages(result["worker_python"], ["jevduo-infra"])
        if result["worker_packages"]["jevduo-infra"]["editable"]:
            raise ValueError("Release worker must be installed from a wheel")
        result["actor_wheel"] = _bind_actor_wheel(actor, result["actor_packages"]["jevduo"])
        result["environment_files"] = [
            *_environment_files(python),
            *_environment_files(result["worker_python"]),
        ]
        result["actor_manifest"] = {**metadata(manifest), "contents": actor}
    return result


def actor_environment(runtime: dict, environment: dict) -> dict:
    """Only dev mode adds checkout paths; release imports installed wheels."""
    result = dict(environment)
    result.pop("PYTHONPATH", None)
    if runtime["mode"] == "dev":
        root = Path(runtime["harness_source"])
        result["PYTHONPATH"] = str(root / "src")
    elif runtime["mode"] != "release":
        raise ValueError("Unsupported bound runtime mode")
    return result


def verify_bound(runtime: dict) -> None:
    """Fail before execution if a bound release reference has drifted."""
    if runtime["mode"] == "release":
        for role in ("actor", "worker"):
            if metadata(runtime[f"{role}_python"]) != runtime[f"{role}_interpreter"]:
                raise ValueError(f"Bound runtime launch path changed: {role}_python")
        for name in (
            "actor_interpreter",
            "worker_interpreter",
            "worker_script",
            "benchmark_runtime",
            "base_image",
        ):
            expected = runtime[name]
            if metadata(expected["path"]) != expected:
                raise ValueError(f"Bound runtime reference changed: {name}")
        expected = runtime["actor_manifest"]
        if metadata(expected["path"]) != {k: expected[k] for k in ("path", "bytes", "mtime_ns")}:
            raise ValueError("Actor release manifest changed")
        if json.loads(Path(expected["path"]).read_text()) != expected["contents"]:
            raise ValueError("Actor release manifest contents changed")
        wheel = runtime["actor_wheel"]
        if metadata(wheel["path"]) != wheel:
            raise ValueError("Actor release wheel changed")
        for item in runtime["environment_files"]:
            path = Path(item["path"])
            current = metadata(path) if path.exists() else None
            if current != item["metadata"]:
                raise ValueError("Bound interpreter environment changed: pyvenv.cfg")
        for inventory in (runtime.get("actor_packages", {}), runtime.get("worker_packages", {})):
            for package in inventory.values():
                if not package.get("files"):
                    raise ValueError("Release package file inventory is absent; rebind the runtime")
                for file in package["files"]:
                    current = metadata(file["path"])
                    expected = {
                        "path": file["resolved"],
                        "bytes": file["bytes"],
                        "mtime_ns": file["mtime_ns"],
                    }
                    if current != expected:
                        raise ValueError(f"Bound installed package file changed: {file['path']}")
