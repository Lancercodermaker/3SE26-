import sys
from pathlib import Path


SRC_PATH = (Path(__file__).resolve().parents[1] / "src").resolve()


def _resolved_path(entry: object) -> Path | None:
    if not isinstance(entry, str):
        return None
    try:
        return Path(entry).resolve()
    except (OSError, RuntimeError):
        return None


def _ensure_src_first() -> None:
    sys.path[:] = [entry for entry in sys.path if _resolved_path(entry) != SRC_PATH]
    sys.path.insert(0, str(SRC_PATH))


_ensure_src_first()


def pytest_runtest_setup(item: object) -> None:
    _ensure_src_first()
