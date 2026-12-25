"""Check the installed-wheel harness against Typer's GitHub Actions output."""

import runpy
from pathlib import Path


def test_help_text_survives_terminal_styles(monkeypatch):
    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    monkeypatch.setenv("TERM", "xterm-256color")
    monkeypatch.delenv("NO_COLOR", raising=False)
    monkeypatch.setenv("TERMINAL_WIDTH", "100")
    harness = runpy.run_path(str(Path(__file__).parents[1] / "e2e" / "installed.py"))
    help_text = harness["cli"]("demo", "--help")
    assert "--help" in help_text and "--port" in help_text
    assert "\x1b[" not in help_text
