"""Check the release folder before anything is attested or uploaded. Stdlib only.

    python3 scripts/ci/release_files.py <dist-dir>

A release carries only the files below. The check fails when the folder holds
any other file or a subfolder, holds no installer, or SHA256SUMS does not
list exactly the other files with their SHA-256, so nothing else (README
images, logs, build leftovers) can reach a release.
"""

from __future__ import annotations

import hashlib
import os
import sys
from pathlib import Path

# Packaging inputs: product name and asset names (ALBERUNI_* or legacy
# FREEFALL_* environment overrides keep the Alberuni defaults).
PRODUCT_NAME = os.environ.get("ALBERUNI_PRODUCT_NAME") or os.environ.get("FREEFALL_PRODUCT_NAME") or "Alberuni"
DMG_NAME = (
    os.environ.get("ALBERUNI_DMG_NAME") or os.environ.get("FREEFALL_DMG_NAME") or f"{PRODUCT_NAME}-macOS.dmg"
)
APPIMAGE_NAME = (
    os.environ.get("ALBERUNI_APPIMAGE_NAME")
    or os.environ.get("FREEFALL_APPIMAGE_NAME")
    or f"{PRODUCT_NAME}-linux-x86_64.AppImage"
)
MSI_NAME = (
    os.environ.get("ALBERUNI_MSI_NAME") or os.environ.get("FREEFALL_MSI_NAME") or f"{PRODUCT_NAME}-windows-x64.msi"
)
CASK_NAME = os.environ.get("ALBERUNI_CASK_NAME") or os.environ.get("FREEFALL_CASK_NAME") or "alberuni.rb"
SBOM_NAME = (
    os.environ.get("ALBERUNI_SBOM_NAME") or os.environ.get("FREEFALL_SBOM_NAME") or "alberuni-sbom.spdx.json"
)
INSTALLERS = (DMG_NAME, APPIMAGE_NAME, MSI_NAME)
ALLOWED = frozenset(INSTALLERS + (CASK_NAME, SBOM_NAME, "SHA256SUMS"))


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


def problems(dist: Path) -> list[str]:
    if not dist.is_dir():
        return [f"{dist} is not a folder"]
    found = sorted(dist.iterdir())
    out = [f"not a release file: {p.name}" for p in found if p.name not in ALLOWED or not p.is_file()]
    names = {p.name for p in found if p.is_file()}
    if not names & set(INSTALLERS):
        out.append("no installer in the release")
    if "SHA256SUMS" not in names:
        return out + ["SHA256SUMS is missing"]
    listed: dict[str, str] = {}
    for line in (dist / "SHA256SUMS").read_text().splitlines():
        digest, _, name = line.strip().partition(" ")
        listed[name.strip().lstrip("*")] = digest
    for name in sorted((names - {"SHA256SUMS"}) | set(listed)):
        if name not in listed:
            out.append(f"SHA256SUMS does not list {name}")
        elif name not in names:
            out.append(f"SHA256SUMS lists {name}, which is not in the release")
        elif listed[name] != sha256(dist / name):
            out.append(f"SHA256SUMS has the wrong SHA-256 for {name}")
    return out


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[2].strip(), file=sys.stderr)
        return 2
    found = problems(Path(argv[1]))
    for p in found:
        print(f"::error::{p}")
    if found:
        print(f"release files: only {', '.join(sorted(ALLOWED))} may be released", file=sys.stderr)
        return 1
    print("release files: ok")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
