import pathlib
import sys

import pytest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sanad.pipeline import QAService  # noqa: E402
from sanad.store import Store  # noqa: E402

CORPUS = ROOT / "data" / "corpus"


@pytest.fixture(scope="session")
def demo_service():
    """The nine demo documents, indexed once for the whole test run (read-only use)."""
    svc = QAService(Store(":memory:"))
    svc.load_folder(CORPUS)
    return svc


@pytest.fixture
def service():
    """An empty service a test can change freely."""
    return QAService(Store(":memory:"))
