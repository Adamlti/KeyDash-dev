"""Offline regression checks for the repository policy itself."""

from pathlib import Path

import pytest

from scripts.check import HTTP, PACKAGE, content_risks, tracked_risk


@pytest.mark.parametrize(
    "content",
    [
        b"sk" + b"-synthetic",
        b"AI" + b"za" + b"synthetic",
        b"Bearer" + b" synthetic",
        b"secret." + b"reveal()",
        b"secret . " + b"reveal ()",
        b"read = secret.reveal",
        b"amount = float('1')",
        b"amount = 0.25",
        b"eval(data)",
        b"exec(data)",
    ],
)
def test_guard_rejects_forbidden_content(content: bytes) -> None:
    path = PACKAGE / "application/pricing.py"
    assert any("invalid Python" not in risk for risk in content_risks(path, content))


@pytest.mark.parametrize(
    "name",
    ["screenshots/card.png", "other/Screenshots/ui.png", "sub/a.DB", ".env", "a/.env"],
)
def test_guard_rejects_tracked_artifacts(name: str) -> None:
    assert tracked_risk(Path(name))


def test_only_auth_injection_can_unwrap() -> None:
    source = b"def _inject_auth(value):\n    return value." + b"reveal()"
    assert not list(content_risks(HTTP, source))
    assert list(content_risks(HTTP, source.replace(b"_inject_auth", b"other")))
    assert list(content_risks(PACKAGE / "presentation/view.py", source))


def test_guard_accepts_safe_fixture() -> None:
    assert not list(content_risks(PACKAGE / "domain.py", b"cost = 125"))
    assert not tracked_risk(Path("docs/architecture.md"))
