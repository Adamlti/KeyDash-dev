"""Windows one-file build. Qt, Windows Vault and tzdata use their package hooks."""

from pathlib import Path

source = Path(SPECPATH) / "src"
analysis = Analysis(
    [str(source / "keydash" / "main.py")],
    pathex=[str(source)],
    binaries=[],
    datas=[],
    hiddenimports=[],
    excludes=["pytest", "hypothesis", "unittest.mock", "tkinter"],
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
