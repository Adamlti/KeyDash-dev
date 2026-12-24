"""Inspect the frozen file table, standard library ZIP and embedded modules."""

import re
from hashlib import sha256
from importlib import import_module
from io import BytesIO
from pathlib import Path, PureWindowsPath
from zipfile import ZipFile

EXE = Path("dist/Keydash.exe")
BUNDLE = "certifi/cacert.pem"
# Public CA roots in the hash-locked certifi 2026.11.20 wheel.
BUNDLE_SHA256 = "bb92c6ac31c92f4f553bffd6bf093db02c858c23e111b0b4df9bafa3fdbe00d1"
PRIVATE = re.compile(
    r"(?:^|/)(?:screenshots|logs)(?:/|$)|\.env(?:$|\.)"
    r"|\.(?:db|sqlite3?|log)(?:[.-]|$)|\.(?:key|pem|pfx)$",
    re.I,
)


def main() -> None:
    reader = import_module("PyInstaller.archive.readers").CArchiveReader
    package = reader(str(EXE))
    files = {PureWindowsPath(item).as_posix(): item for item in package.toc}
    with ZipFile(BytesIO(package.extract("base_library.zip"))) as library:
        nested = library.namelist()
    modules = sorted(package.open_embedded_archive("PYZ.pyz").toc)
    listing = Path("build/evidence/archive.txt")
    listing.parent.mkdir(exist_ok=True, parents=True)
    lines = [
        *sorted(files),
        *(f"base_library.zip/{item}" for item in sorted(nested)),
        *(f"module {name}" for name in modules),
    ]
    listing.write_text("\n".join(lines) + "\n", encoding="utf-8")
    if sha256(package.extract(files[BUNDLE])).hexdigest() != BUNDLE_SHA256:
        message = "The bundled CA file differs from the pinned public trust roots."
        raise SystemExit(message)
    paths = [*(name for name in files if name != BUNDLE), *nested]
    if any(PRIVATE.search(name) for name in paths):
        message = "Private data found in the application archive."
        raise SystemExit(message)
    required = {
        "PySide6/plugins/platforms/qwindows.dll",
        "tzdata/zoneinfo/America/Los_Angeles",
        "keydash.presentation.window",
        "keydash.infrastructure.key_store",
        "keyring.backends.Windows",
    }
    if missing := required.difference(files, modules):
        message = f"Missing runtime components {sorted(missing)}"
        raise SystemExit(message)
    print(f"{len(files)} entries, {len(nested)} ZIP members, {len(modules)} modules")
    print("Verified Qt, Windows Vault, Pacific timezone and pinned public CA roots.")
    print("No private environment, database, log, key or screenshot files found.")
    print(f"SHA256 {sha256(EXE.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
