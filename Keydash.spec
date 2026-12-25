"""Windows one-file build. Qt, Windows Vault and tzdata use their package hooks."""

from pathlib import Path

source = Path(SPECPATH) / "src"
analysis = Analysis(
    [str(source / "keydash" / "main.py")],
    pathex=[str(source)],
    binaries=[],
    datas=[],
    hiddenimports=["certifi"],
    excludes=[
        "pytest", "hypothesis", "unittest.mock", "tkinter",
        "httpx", "httpcore", "keydash.adapters", "keydash.infrastructure.http",
        "keydash.application.simulation", "keydash.application.services",
        "keydash.presentation.simulator", "keydash.presentation.billing",
        "keydash.presentation.dialog",
    ],
)
modules = PYZ(analysis.pure)
exe = EXE(
    modules,
    analysis.scripts,
    analysis.binaries,
    analysis.datas,
    [],
    name="Keydash",
    console=False,
    upx=False,
)
