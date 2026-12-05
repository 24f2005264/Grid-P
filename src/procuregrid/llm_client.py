"""
Replaceable LLM client abstraction.
Version 1: deterministic rules do the heavy lifting; LLM is used ONLY for
unstructured text extraction where regex/heuristics fall short.

Design:
  - LLMClient.extract() calls the model with a strict JSON schema prompt.
  - If OPENAI_API_KEY is not set, falls back to regex-only extraction.
  - Every call records the model, tokens, and latency for audit.
"""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

try:
    from openai import OpenAI
    _openai_available = True
except ImportError:
    _openai_available = False

MODEL = os.getenv("PROCUREGRID_MODEL", "gpt-4o-mini")
_client: "OpenAI | None" = None


def _get_client() -> "OpenAI | None":
    global _client
    if not _openai_available:
        return None
    api_key = os.getenv("OPENAI_API_KEY", "")
    if not api_key:
        return None
    if _client is None:
        _client = OpenAI(api_key=api_key)
    return _client


def extract_json(
    system_prompt: str,
    user_content: str,
    expected_keys: list[str] | None = None,
) -> tuple[dict[str, Any], dict]:
    """
    Call the LLM and return (parsed_dict, metadata).
    metadata: {"model": str, "tokens": int, "latency_ms": int, "mode": str}

    Falls back to empty dict if LLM unavailable; callers must handle gracefully.
    """
    client = _get_client()
    start = time.time()

    if client is None:
        # Deterministic-only mode
        return {}, {"model": "deterministic", "tokens": 0,
                    "latency_ms": 0, "mode": "deterministic"}

    try:
        resp = client.chat.completions.create(
            model=MODEL,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_content[:12000]},  # guard token limit
            ],
            temperature=0.0,
            max_tokens=2000,
        )
        latency_ms = int((time.time() - start) * 1000)
        raw = resp.choices[0].message.content or "{}"
        parsed = json.loads(raw)
        tokens = resp.usage.total_tokens if resp.usage else 0
        return parsed, {"model": MODEL, "tokens": tokens,
                        "latency_ms": latency_ms, "mode": "llm"}
    except Exception as exc:  # noqa: BLE001
        latency_ms = int((time.time() - start) * 1000)
        return {}, {"model": MODEL, "tokens": 0,
                    "latency_ms": latency_ms, "mode": "llm_error",
                    "error": str(exc)}


# ---------------------------------------------------------------------------
# Lightweight deterministic extractors (regex + heuristics)
# Used when LLM unavailable or for fields that don't need LLM.
# ---------------------------------------------------------------------------

def find_price(text: str) -> float | None:
    """Extract first dollar amount from text."""
    m = re.search(r"\$\s*([\d,]+(?:\.\d+)?)", text)
    if m:
        return float(m.group(1).replace(",", ""))
    m = re.search(r"([\d,]+(?:\.\d+)?)\s*USD", text, re.IGNORECASE)
    if m:
        return float(m.group(1).replace(",", ""))
    return None


def find_weeks(text: str) -> int | None:
    """Extract week count from text like '32 weeks', '20-24 weeks'."""
    m = re.search(r"(\d+)(?:\s*[-–]\s*\d+)?\s*weeks?", text, re.IGNORECASE)
    if m:
        return int(m.group(1))
    return None


def find_currency(text: str) -> str | None:
    for cur in ("USD", "EUR", "GBP", "INR", "CAD", "AUD"):
        if cur in text.upper():
            return cur
    if "$" in text:
        return "USD"
    return None


def keyword_in(text: str, keywords: list[str]) -> bool:
    tl = text.lower()
    return any(k.lower() in tl for k in keywords)


def extract_between(text: str, start_kw: str, end_kw: str) -> str:
    """Extract block between two keywords."""
    pattern = re.compile(
        re.escape(start_kw) + r"(.*?)" + re.escape(end_kw),
        re.DOTALL | re.IGNORECASE,
    )
    m = pattern.search(text)
    return m.group(1).strip() if m else ""
