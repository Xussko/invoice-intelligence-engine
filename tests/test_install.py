from importlib.metadata import version


def test_package_installed():
    assert version("invoice-intelligence-engine") == "0.1.0"
