"""Test fixtures — loads synthetic Project Alpha data before each test."""
import pytest
from procuregrid.data_loader import SYNTHETIC_SOURCES
from procuregrid.state_store import init_db, upsert_job
from procuregrid.source_registry import load_project_alpha_sources


@pytest.fixture(autouse=True)
def setup_db_and_sources():
    """Initialize DB and load all synthetic sources before every test."""
    init_db()
    # Jobs table must exist before sources (FK constraint)
    upsert_job(
        job_id="test_job",
        goal="Automated test — Project Alpha 480V Switchgear",
        project={"name": "Project Alpha", "package": "480V Switchgear", "currency": "USD"},
        status="pending",
        source_ids=[s["source_id"] for s in SYNTHETIC_SOURCES],
    )
    load_project_alpha_sources("test_job")
    yield
