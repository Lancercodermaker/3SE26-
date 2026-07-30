import sys
from pathlib import Path


def test_package_exposes_initial_version() -> None:
    src_path = str(Path(__file__).resolve().parents[1] / "src")
    assert src_path in sys.path

    from rf_transmitter import __version__

    assert __version__ == "0.1.0"
