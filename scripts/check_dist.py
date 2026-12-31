"""Verify the two files that will be passed to PyPI, without uploading them."""

import argparse
import tarfile
import tomllib
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NAME = "gzctf-mcp-nax"
LICENSES = {"LICENSE", "THIRD_PARTY_NOTICES.md", "licenses/WebSocketReflectorX-MIT.txt"}


def check_files(files, required, metadata):
    missing = required - files
    extra = {file for file in files - required if not file.startswith(metadata)}
    if missing or extra:
        raise SystemExit(f"Missing files: {sorted(missing)}. Unexpected files: {sorted(extra)}")


def check_dist(directory, tag):
    project = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]
    version = project["version"]
    if project["name"] != NAME or tag != f"v{version}":
        raise SystemExit(f"Expected {NAME} release v{version}, got {project['name']} {tag}")

    stem = f"{NAME.replace('-', '_')}-{version}"
    wheel = directory / f"{stem}-py3-none-any.whl"
    sdist = directory / f"{stem}.tar.gz"
    if {p for p in directory.iterdir() if not p.name.startswith(".")} != {wheel, sdist}:
        raise SystemExit(f"Expected only {wheel.name} and {sdist.name} in {directory}")

    package = {f"gzctf_mcp/{p.name}" for p in (ROOT / "src/gzctf_mcp").glob("*.py")}
    package |= {
        "gzctf_mcp/_licenses/THIRD_PARTY_NOTICES.md",
        "gzctf_mcp/_licenses/WebSocketReflectorX-MIT.txt",
    }
    metadata = f"{stem}.dist-info/"
    with zipfile.ZipFile(wheel) as archive:
        required = package | {f"{metadata}licenses/{file}" for file in LICENSES}
        check_files(set(archive.namelist()), required, metadata)

    with tarfile.open(sdist) as archive:
        files = {item.name.removeprefix(f"{stem}/") for item in archive if not item.isdir()}
        required = LICENSES | {
            "MANIFEST.in",
            "PKG-INFO",
            "README.md",
            "pyproject.toml",
            "setup.cfg",
        }
        required |= {f"src/{file}" for file in package}
        check_files(files, required, f"src/{NAME.replace('-', '_')}.egg-info/")
    print(f"Verified {wheel.name} and {sdist.name} for {tag}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("--tag", required=True)
    args = parser.parse_args()
    check_dist(args.directory, args.tag)
