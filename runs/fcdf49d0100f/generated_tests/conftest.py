"""Pytest configuration for swarm-generated tests.

Run ALL tests:
    pytest test_cases/

Run only the happy-path / passing tests:
    pytest test_cases/test_happy_paths.py

Run only bug regression tests:
    pytest test_cases/test_bugs.py

Run only high-severity bugs (sev 4 or 5):
    pytest test_cases/test_bugs.py -m "severity(4) or severity(5)"

Run only accessibility tests:
    pytest test_cases/ -m a11y

Run only security tests:
    pytest test_cases/ -m security
"""
import pytest


def pytest_configure(config):
    config.addinivalue_line(
        "markers",
        "persona(name): the swarm persona that recorded this test",
    )
    config.addinivalue_line(
        "markers",
        "severity(n): bug severity — 1 (minor) to 5 (critical)",
    )
    config.addinivalue_line(
        "markers",
        "positive(): passing scenario — verifies correct behaviour",
    )
    config.addinivalue_line("markers", "bug(): functional bug regression test")
    config.addinivalue_line("markers", "ux(): user-experience issue test")
    config.addinivalue_line("markers", "a11y(): accessibility compliance test")
    config.addinivalue_line("markers", "perf(): performance issue test")
    config.addinivalue_line("markers", "security(): security vulnerability test")


def pytest_collection_modifyitems(items):
    """Sort by severity descending so critical bugs always run first."""
    def _sev(item):
        for mark in item.iter_markers("severity"):
            return -(mark.args[0] if mark.args else 0)
        return 0

    items.sort(key=_sev)
