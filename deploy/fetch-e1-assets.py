#!/usr/bin/env python3
"""Provision the E1 model, reference dance, and walking policy from pinned Noetix releases."""
import argparse
import hashlib
import json
import os
import tempfile
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

REPOSITORY = "Noetix-Robotics/noetix_e1_lab"
REVISION = "5a1d62d57d26499f10fc840df7b9f9d0331f5c72"
SDK = "Noetix-Robotics/noetix_sdk_e1"
SDK_REV = "3055bdc644f61caf948d935ee274c5c48703c24f"
ASSETS = "source/NoetixE1/NoetixE1/assets/"


def destination(path):
    if path == "LICENSE":
        return "LICENSE"
    if path in {ASSETS + "datasets/mimic/dance1.csv", ASSETS + "datasets/mimic/dance1.npz"}:
        return Path(path).name
    robot = ASSETS + "robots/e1/"
    if path == robot + "mjcf/e1_24dof.xml" or (path.startswith(robot + "meshes/") and path.endswith(".STL")):
        return path.removeprefix(robot)
    return None


def blob_hash(path):
    digest = hashlib.sha1(f"blob {path.stat().st_size}\0".encode())
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def install(repo, revision, path, expected, target):
    if target.is_file() and blob_hash(target) == expected:
        return
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://raw.githubusercontent.com/{repo}/{revision}/{path}"
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
        tmp = Path(out.name)
    try:
        with urllib.request.urlopen(url, timeout=120) as source, tmp.open("wb") as out:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                out.write(chunk)
        if blob_hash(tmp) != expected:
            raise ValueError(f"Git blob checksum mismatch for {path}")
        tmp.chmod(0o644)
        os.replace(tmp, target)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path("/research/ICOSP/data/robotics/e1"))
    directory = parser.parse_args().directory
    api = f"https://api.github.com/repos/{REPOSITORY}/git/trees/{REVISION}?recursive=1"
    with urllib.request.urlopen(api, timeout=60) as source:
        tree = json.load(source)
    if tree.get("truncated"):
        raise ValueError("GitHub returned an incomplete source tree")
    entries = [e for e in tree["tree"] if e["type"] == "blob" and destination(e["path"])]
    if len(entries) != 29:  # license, two motion files, one model, 25 meshes
        raise ValueError(f"Unexpected E1 asset count: {len(entries)}")
    files = [(REPOSITORY, REVISION, e["path"], e["sha"], directory / destination(e["path"])) for e in entries]
    files += [
        (SDK, SDK_REV, "policy/policy_walk.onnx", "457389268a2ee21626e97bde276d8f1e34341ac8", directory / "policy_walk.onnx"),
        (SDK, SDK_REV, "LICENSE", "bf65ebdc2e6bb56171b18d2a9178c1b895cc71a7", directory / "SDK-LICENSE"),
    ]
    with ThreadPoolExecutor(max_workers=5) as pool:
        list(pool.map(lambda args: install(*args), files))
    print(f"Verified {len(files)} E1 files in {directory} (Lab {REVISION}, SDK {SDK_REV})")


if __name__ == "__main__":
    main()
