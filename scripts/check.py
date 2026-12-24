"""Run every check, even after a failure. Never echo matched secret text."""

import ast
import re
import sys
import sysconfig
import tomllib
from collections.abc import Iterator
from copy import deepcopy
from fnmatch import fnmatchcase
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import TypeGuard

import anyio
import tomli_w

ROOT = Path(__file__).resolve().parents[1]
CONFIG = ROOT / "pyproject.toml"
TOOLS = Path(sysconfig.get_path("scripts"))
PACKAGE = Path("src/keydash")
HTTP = PACKAGE / "infrastructure/http.py"
REDACTION = PACKAGE / "infrastructure/redaction.py"
KEY_PATTERN = re.compile(rb"sk\x2d|AI\x7aa|(?i:Bearer)\s")
REVEAL = re.compile(rb"\.\s*reveal\s*\(")
BANNED = "flake8-tidy-imports"
LOCAL_ARTIFACTS = (
    "*.env", ".env.*", "*.db", "*.db-*", "*.sqlite", "*.sqlite-*",
    "*.sqlite3", "*.sqlite3-*", "*.log", "*.log.*", "*.key", "*.pem",
    "*.p12", "*.pfx", "credentials.json", "secrets.toml",
)


def tracked_risk(path: Path) -> bool:
    parts = [part.casefold() for part in path.parts]
    return bool({"screenshots", "logs"}.intersection(parts)) or any(
        fnmatchcase(parts[-1], pattern) for pattern in LOCAL_ARTIFACTS
    )


def python_risks(path: Path, content: bytes) -> Iterator[str]:
    try:
        tree = ast.parse(content)
    except SyntaxError as error:
        yield f"{error.lineno} invalid Python prevents credential inspection"
        return
    money = path == PACKAGE / "domain.py" or PACKAGE / "application" in path.parents
    allowed: set[ast.AST] = set()
    if path == HTTP:
        for item in tree.body:
            if isinstance(item, ast.FunctionDef) and item.name == "_inject_auth":
                allowed.update(ast.walk(item))
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.Attribute)
            and node.attr == "reveal"
            and node not in allowed
        ):
            yield f"{node.lineno} only HTTP auth injection may unwrap a Secret"
        if isinstance(node, ast.Name) and node.id in {"eval", "exec"}:
            yield f"{node.lineno} dynamic code execution can run untrusted input"
        if money and is_float(node):
            yield f"{node.lineno} use Decimal or integer micro-dollars (invariant 4)"


def is_float(node: ast.AST) -> TypeGuard[ast.Name | ast.Constant]:
    return (isinstance(node, ast.Name) and node.id == "float") or (
        isinstance(node, ast.Constant) and isinstance(node.value, float)
    )


def content_risks(path: Path, content: bytes) -> Iterator[str]:
    if path != REDACTION and KEY_PATTERN.search(content):
        yield "possible credential outside redaction code (invariant 2)"
    if path != HTTP and REVEAL.search(content):
        yield "only HTTP auth injection may unwrap a Secret (invariant 1)"
    if path.suffix in {".py", ".pyi", ".pyw", ".spec"}:
        yield from python_risks(path, content)


async def git_files(*options: str) -> set[Path]:
    result = await anyio.run_process(["git", "ls-files", "-z", *options], cwd=ROOT)
    return {Path(name.decode()) for name in result.stdout.split(b"\0") if name}


async def audit() -> bool:
    tracked = await git_files("--cached")
    paths = tracked | await git_files("--others", "--exclude-standard")
    problems = [
        f"{path} must stay local to protect credentials and history"
        for path in sorted(tracked)
        if tracked_risk(path)
    ]
    for path in sorted(paths):
        target = ROOT / path
        if target.is_file() and not target.is_symlink():
            risks = content_risks(path, target.read_bytes())
            problems.extend(f"{path} {risk}" for risk in risks)
    for problem in problems:
        print(problem)
    print(f"Repository audit checked {len(paths)} paths, {len(problems)} violations.")
    return not problems


async def run(*args: str, cwd: Path = ROOT) -> bool:
    print("+", *args, flush=True)
    result = await anyio.run_process(
        args, cwd=cwd, stdout=None, stderr=None, check=False,
    )
    return result.returncode == 0


async def ruff(temp: Path) -> bool:
    tools = tomllib.loads(CONFIG.read_text(encoding="utf-8"))["tool"]
    owners = tools["keydash"]["api-owners"]
    command = (sys.executable, "-m", "ruff", "check", "--output-format=concise")
    exclusions = [
        f"--extend-exclude={path}" for paths in owners.values() for path in paths
    ]
    passed = await run(*command, *exclusions, ".")
    for api, paths in owners.items():
        existing = [path for path in paths if (ROOT / path).exists()]
        if existing:
            rules = deepcopy(tools["ruff"])
            del rules["lint"][BANNED]["banned-api"][api]
            config = temp / f"{api}.toml"
            config.write_bytes(tomli_w.dumps(rules).encode())
            passed &= await run(*command, "--config", str(config), *existing)
    return passed


def contract_fixture(temp: Path) -> Path:
    """Exercise the installed contracts before the first production package."""
    print("Phase 1 import check uses a temporary package graph.", flush=True)
    modules = {
        "__init__": "",
        "main": "import keydash.presentation",
        "presentation/__init__": "import keydash.application",
        "application/__init__": "import keydash.adapters.fake",
        "adapters/__init__": "",
        "adapters/base": "import keydash.domain",
        "adapters/fake": "import keydash.adapters.base\nimport httpx",
        "infrastructure/__init__": "",
        "infrastructure/key_store": "import keyring",
        "infrastructure/ledger": "import sqlite3",
        "infrastructure/http": "import httpx",
        "domain": "",
    }
    for module, source in modules.items():
        path = temp / "keydash" / f"{module}.py"
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(source, encoding="utf-8")
    return temp


async def main() -> int:
    src = ROOT / "src"
    with TemporaryDirectory() as directory:
        temp = Path(directory)
        passed = await ruff(temp)
        targets = ["scripts", "tests"]
        if src.exists():
            targets.append("src")
        passed &= await run(sys.executable, "-m", "mypy", *targets)
        imports = src if src.exists() else contract_fixture(temp)
        executable = "lint-imports.exe" if sys.platform == "win32" else "lint-imports"
        passed &= await run(
            str(TOOLS / executable),
            "--no-logo",
            "--no-cache",
            str(CONFIG),
            cwd=imports,
        )
        passed &= await run(sys.executable, "-m", "pytest", "-q")
        passed &= await audit()
    return int(not passed)


if __name__ == "__main__":
    sys.exit(anyio.run(main))
