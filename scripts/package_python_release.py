"""Build a wheel and provenance manifest from a clean tagged Python checkout."""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path

NEXAU_REVISION = "28511d9f0362191a6c378fd441b2be55309a9e32"


def command(project, *args):
    return subprocess.check_output(args, cwd=project, text=True).strip()


def source_identity(project, tag):
    if command(project, "git", "status", "--porcelain", "--untracked-files=normal"):
        raise ValueError("Release requires a clean checkout, including untracked files")
    revision = command(project, "git", "rev-parse", "HEAD")
    if command(project, "git", "rev-parse", "--verify", f"refs/tags/{tag}^{{commit}}") != revision:
        raise ValueError("Release tag must point to HEAD")
    return revision


def metadata(path):
    stat = path.stat()
    return {"path": str(path.resolve()), "bytes": stat.st_size, "mtime_ns": stat.st_mtime_ns}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--project", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--tag", required=True)
    parser.add_argument("--output-dir", type=Path, required=True)
    args = parser.parse_args()
    try:
        project, output = args.project.resolve(), args.output_dir.resolve()
        revision = source_identity(project, args.tag)
        config = tomllib.loads((project / "pyproject.toml").read_text())["project"]
        if output.exists():
            raise FileExistsError("Release output already exists")
        output.mkdir(parents=True)
        epoch = command(project, "git", "show", "-s", "--format=%ct", "HEAD")
        env = {**os.environ, "SOURCE_DATE_EPOCH": epoch, "UV_LINK_MODE": "copy"}
        build = [
            "uv",
            "tool",
            "run",
            "--from",
            "uv>=0.13.6",
            "uv",
            "build",
            "--wheel",
            "--out-dir",
            str(output),
        ]
        subprocess.run(build, cwd=project, env=env, check=True)
        wheels = list(output.glob("*.whl"))
        if len(wheels) != 1 or source_identity(project, args.tag) != revision:
            raise ValueError("Wheel count or source identity changed during build")
        lock = project / "requirements.lock"
        shutil.copy2(lock, output / lock.name)
        remote = subprocess.run(
            ["git", "remote", "get-url", "origin"], cwd=project, capture_output=True, text=True
        )
        manifest = {
            "schema_version": 1,
            "tag": args.tag,
            "commit": revision,
            "dirty": False,
            "distribution": config["name"],
            "distribution_version": config["version"],
            "source_repository": remote.stdout.strip() or str(project),
            "source_baseline": "cf264a7",
            "build_python": sys.version,
            "build_command": build,
            "source_date_epoch": int(epoch),
            "wheel": metadata(wheels[0]),
            "requirements": metadata(output / lock.name),
        }
        if config["name"] == "jevduo":
            manifest.update(upstream_fork_point="7069e43", nexau_expected_revision=NEXAU_REVISION)
        path = output / "manifest.json"
        with path.open("x") as file:
            json.dump(manifest, file, indent=2)
            file.write("\n")
        print(path)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f"package-python-release: {error}\n")


if __name__ == "__main__":
    main()
