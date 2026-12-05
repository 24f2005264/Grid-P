"""Test fixtures — loads synthetic Project Alpha data before each test."""
import pytest
from procuregrid.state_store import init_db
from procuregrid.source_registry import load_project_alpha_sources


@pytest.fixture(autouse=True)
def setup_db_and_sources():
    """Initialize DB and load all synthetic sources before every test."""
    init_db()
    load_project_alpha_sources("test_job")
    yield
