"""Minimal smoke tests for the Meow Meow project scaffold."""

from pathlib import Path
import importlib


def test_app_file_exists():
    """Verify app.py exists at the repository root."""
    assert Path("app.py").is_file()


def test_core_and_ai_modules_importable():
    """Verify all core and ai scaffold modules can be imported cleanly."""
    modules = [
        "core.db",
        "core.projects",
        "core.investigations",
        "core.ingestion",
        "core.entities",
        "core.resolution",
        "core.relationships",
        "core.graph",
        "core.anomalies",
        "core.provenance",
        "core.audit",
        "core.reports",
        "ai.providers",
        "ai.compat_test",
        "ai.agent",
        "ai.tools",
    ]
    for mod in modules:
        assert importlib.import_module(mod) is not None
