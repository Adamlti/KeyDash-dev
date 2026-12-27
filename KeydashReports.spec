"""Windows one-file build. Qt, Windows Vault and tzdata use their package hooks."""

from pathlib import Path

source = Path(SPECPATH) / "src"
analysis = Analysis(
    [str(Path(SPECPATH) / "scripts" / "start_reports.py")],
    pathex=[str(source)],
    binaries=[],
    datas=[],
    hiddenimports=["certifi"],
    excludes=[
        "pytest", "hypothesis", "unittest.mock", "tkinter",
        "keydash.adapters",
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
    name="KeydashReports",
    console=False,
    upx=False,
)
