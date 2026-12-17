import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))


def pytest_addoption(parser):
    parser.addoption("--live", action="store_true", help="Run billable Azure integration checks")


def pytest_collection_modifyitems(config, items):
    if not config.getoption("--live"):
        for item in items:
            if "live" in item.keywords:
                item.add_marker(pytest.mark.skip(reason="Pass --live to run Azure integration checks"))
