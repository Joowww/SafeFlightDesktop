import pytest


def pytest_collection_modifyitems(items):
    for item in items:
        if item.path.name == "test_wms_orientation_integration.py":
            item.add_marker(pytest.mark.network)
