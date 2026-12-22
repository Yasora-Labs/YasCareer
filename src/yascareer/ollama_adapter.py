"""Optional local Ollama adapter (strictly opt-in, off by default, never invents claims)."""

from __future__ import annotations

import os
from typing import Any

import httpx


def is_ollama_enabled() -> bool:
    """Return True only when explicitly enabled by the user via env var."""
    return os.environ.get("YASCAREER_OLLAMA_ENABLED", "0").strip() in ("1", "true", "yes")


def get_ollama_url() -> str:
    return os.environ.get("YASCAREER_OLLAMA_URL", "http://127.0.0.1:11434").rstrip("/")


async def generate_factual_draft_with_ollama(
    *,
    profile: dict[str, Any],
    job: dict[str, Any],
    model: str = "llama3.2",
    client: httpx.AsyncClient | None = None,
) -> str | None:
    """Generate a factual cover letter draft via local Ollama if explicitly enabled."""
    if not is_ollama_enabled():
        return None

    prompt = (
        "Draft a concise, factual cover letter using ONLY the candidate skills and "
        "job details provided below. Do NOT invent any employer, degree, metric, or skill.\n\n"
        f"Candidate: {profile.get('display_name')}, Headline: {profile.get('headline')}\n"
        f"Skills: {', '.join(profile.get('skills') or [])}\n"
        f"Languages: {', '.join(profile.get('languages') or [])}\n\n"
        f"Target role: {job.get('title')} at {job.get('company')} ({job.get('location')})\n"
    )

    owns_client = client is None
    if client is None:
        client = httpx.AsyncClient(timeout=20.0)
    try:
        resp = await client.post(
            f"{get_ollama_url()}/api/generate",
            json={"model": model, "prompt": prompt, "stream": False},
        )
        resp.raise_for_status()
        data = resp.json()
        text = str(data.get("response") or "").strip()
        return text or None
    except (httpx.HTTPError, ValueError):
        return None
    finally:
        if owns_client:
            await client.aclose()
