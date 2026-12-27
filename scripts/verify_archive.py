"""Inspect the frozen file table, standard library ZIP and embedded modules."""

import re
from functools import cache
from hashlib import sha256
from importlib import import_module
from importlib.metadata import distribution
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
METADATA = re.compile(
    r"(?:click-[\d.]+|keyring-[\d.]+|setuptools/_vendor/importlib_metadata-[\d.]+)"
    r"\.dist-info/(?:INSTALLER|METADATA|RECORD|REQUESTED|WHEEL|entry_points\.txt"
    r"|top_level\.txt|licenses/LICENSE(?:\.txt)?)",
)


@cache
def runtime_assets() -> frozenset[str]:
    allowed = {
        "base_library.zip",
        "certifi/py.typed",
        "setuptools/_vendor/jaraco/text/Lorem ipsum.txt",
    }
    for package, folder in (
        ("tzdata", "tzdata/"),
        ("PySide6-Essentials", "PySide6/translations/"),
    ):
        for asset in distribution(package).files or ():
            name = asset.as_posix()
            if name.startswith(folder) and not name.endswith((".py", ".pyc")):
                allowed.add(name)
    return frozenset(allowed)


def validate_assets(assets: list[str], nested: list[str]) -> None:
    if any(PRIVATE.search(name) for name in [*assets, *nested]):
        message = "Private data found in the application archive."
        raise SystemExit(message)
    for name in assets:
        if name not in runtime_assets() and not METADATA.fullmatch(name):
            message = "Unexpected data file outside the runtime asset list."
            raise SystemExit(message)
    if any(not name.endswith(".pyc") for name in nested):
        message = "Unexpected non-bytecode file in the standard library ZIP."
        raise SystemExit(message)


def validate_offline(modules: list[str]) -> None:
    blocked = (
        "httpx",
        "httpcore",
        "keydash.infrastructure.http",
        "keydash.application.connections",
        "keydash.presentation.reports",
        "keydash.adapters",
        "keydash.application.simulation",
        "keydash.application.services",
        "keydash.presentation.simulator",
        "keydash.presentation.billing",
        "keydash.presentation.dialog",
    )
    for module in modules:
        if any(module == name or module.startswith(name + ".") for name in blocked):
            message = f"Unexpected online or simulator component: {module}"
            raise SystemExit(message)


def inspect_archive(exe: Path, listing: Path) -> list[str]:
    reader = import_module("PyInstaller.archive.readers").CArchiveReader
    package = reader(str(exe))
    files = {PureWindowsPath(item).as_posix(): item for item in package.toc}
    with ZipFile(BytesIO(package.extract("base_library.zip"))) as library:
        nested = library.namelist()
    modules = sorted(package.open_embedded_archive("PYZ.pyz").toc)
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
    data = []
    for name, original in files.items():
        if name != BUNDLE and PRIVATE.search(name):
            message = "Private file path in executable."
            raise SystemExit(message)
        if name == BUNDLE or package.toc[original][-1] in {"s", "m", "M", "z"}:
            continue
        if name.lower().endswith((".dll", ".pyd")):
            if not package.extract(original).startswith(b"MZ"):
                message = "Unexpected file masquerading as a Windows library."
                raise SystemExit(message)
        else:
            data.append(name)
    validate_assets(data, nested)
    required = {
        "PySide6/plugins/platforms/qwindows.dll",
        "tzdata/zoneinfo/America/Los_Angeles",
        "keydash.presentation.window",
        "keydash.presentation.charts",
        "keydash.application.tracking",
        "keydash.application.collection",
        "keydash.application.exports",
        "keydash.presentation.apps",
        "keydash.infrastructure.key_store",
        "keyring.backends.Windows",
    }
    if missing := required.difference(files, modules):
        message = f"Missing runtime components {sorted(missing)}"
        raise SystemExit(message)
    print(f"{len(files)} entries, {len(nested)} ZIP members, {len(modules)} modules")
    print("Verified Qt, Windows Vault, Pacific timezone and pinned public CA roots.")
    print("No private environment, database, log, key or screenshot files found.")
    return modules


def main() -> None:
    modules = inspect_archive(EXE, Path("build/evidence/archive.txt"))
    validate_offline(modules)
    print("Offline tracker present. Provider clients, HTTPX and simulator absent.")
    print(f"SHA256 {sha256(EXE.read_bytes()).hexdigest()}")


if __name__ == "__main__":
    main()
