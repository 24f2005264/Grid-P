"""
Source registry: register, hash, and retrieve source documents.
Content is stored as extracted text keyed by stable source_id.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from .schemas import SourceRecord, SourceType
from .state_store import get_source, list_sources_for_job, log_event, register_source

# In-memory cache: source_id -> text content
_content_cache: dict[str, str] = {}

DATA_DIR = Path(__file__).parent.parent.parent / "data" / "project_alpha"


def _hash_text(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def register_text_source(
    job_id: str,
    source_id: str,
    filename: str,
    source_type: SourceType,
    content: str,
    provenance: str = "synthetic",
) -> SourceRecord:
    """Register a text source; store content for later retrieval."""
    file_hash = _hash_text(content)
    register_source(
        job_id=job_id,
        source_id=source_id,
        filename=filename,
        file_hash=file_hash,
        source_type=source_type.value,
        content_text=content,
        page_count=None,
    )
    _content_cache[source_id] = content
    log_event(job_id, "source_registered",
              {"source_id": source_id, "type": source_type.value, "hash": file_hash})
    return SourceRecord(
        source_id=source_id,
        filename=filename,
        file_hash=file_hash,
        source_type=source_type,
        extraction_status="extracted",
        provenance=provenance,
    )


def get_content(source_id: str) -> str | None:
    """Return raw text content for a source (cache-first)."""
    if source_id in _content_cache:
        return _content_cache[source_id]
    row = get_source(source_id)
    if row:
        text = row.get("content_text", "")
        _content_cache[source_id] = text
        return text
    return None


def source_exists(source_id: str) -> bool:
    return get_source(source_id) is not None or source_id in _content_cache


def load_project_alpha_sources(job_id: str) -> list[SourceRecord]:
    """Load all synthetic Project Alpha files into the registry."""
    from .data_loader import SYNTHETIC_SOURCES
    records = []
    for s in SYNTHETIC_SOURCES:
        rec = register_text_source(
            job_id=job_id,
            source_id=s["source_id"],
            filename=s["filename"],
            source_type=SourceType(s["source_type"]),
            content=s["content"],
            provenance="synthetic",
        )
        records.append(rec)
    return records
