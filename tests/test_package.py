import sys
from pathlib import Path


def test_package_exposes_initial_version() -> None:
    src_path = str(Path(__file__).resolve().parents[1] / "src")
    resolved_src_path = Path(src_path).resolve()

    import rf_transmitter

    assert Path(sys.path[0]).resolve() == resolved_src_path
    equivalent_src_entries = [
        Path(entry).resolve()
        for entry in sys.path
        if isinstance(entry, str) and entry and Path(entry).resolve() == resolved_src_path
    ]
    assert len(equivalent_src_entries) == 1
    assert resolved_src_path in Path(rf_transmitter.__file__).resolve().parents

    assert rf_transmitter.__version__ == "0.1.0"
