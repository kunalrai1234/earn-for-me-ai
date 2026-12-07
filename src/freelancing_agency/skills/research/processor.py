"""Structured web research engine with source verification and Excel compilation."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pandas as pd
import requests


def fetch_page_summary(url: str, timeout_seconds: int = 12) -> dict[str, Any]:
    """Fetch a public URL safely and extract title, HTTP status, and text excerpt."""
    resp = requests.get(
        url,
        timeout=timeout_seconds,
        headers={"User-Agent": "AutonomousFreelancingAgency-ResearchBot/1.0"},
    )
    resp.raise_for_status()
    html = resp.text
    title_match = re.search(r"<title[^>]*>(.*?)</title>", html, flags=re.IGNORECASE | re.DOTALL)
    title = re.sub(r"\s+", " ", title_match.group(1)).strip() if title_match else ""
    text_only = re.sub(r"<script.*?</script>|<style.*?</style>|<[^>]+>", " ", html, flags=re.IGNORECASE | re.DOTALL)
    excerpt = re.sub(r"\s+", " ", text_only).strip()[:300]
    emails = sorted(set(re.findall(r"[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+", html)))[:3]
    return {
        "source_url": url,
        "http_status": resp.status_code,
        "page_title": title,
        "public_emails": ", ".join(emails),
        "excerpt": excerpt,
    }


def compile_research_to_dataframe(input_sources: list[str | Path]) -> pd.DataFrame:
    """Process structured research JSON/CSV briefs or live HTTPS URLs into a verified DataFrame."""
    rows: list[dict[str, Any]] = []

    for item in input_sources:
        item_str = str(item).strip()
        if item_str.startswith(("https://", "http://")):
            try:
                rows.append(fetch_page_summary(item_str))
            except Exception as exc:
                rows.append(
                    {
                        "source_url": item_str,
                        "http_status": "error",
                        "page_title": "",
                        "public_emails": "",
                        "excerpt": f"Fetch failed: {exc}",
                    }
                )
        else:
            path = Path(item_str)
            if not path.exists():
                raise FileNotFoundError(f"Research input file not found: {path}")
            if path.suffix.lower() == ".json":
                loaded = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    for rec in loaded:
                        if isinstance(rec, dict):
                            rows.append(rec)
                        elif isinstance(rec, str) and rec.startswith(("https://", "http://")):
                            rows.append(fetch_page_summary(rec))
                elif isinstance(loaded, dict):
                    rows.append(loaded)
            elif path.suffix.lower() == ".csv":
                rows.extend(pd.read_csv(path).to_dict(orient="records"))
            else:
                lines = [ln.strip() for ln in path.read_text(encoding="utf-8").splitlines() if ln.strip()]
                for ln in lines:
                    if ln.startswith(("https://", "http://")):
                        rows.append(fetch_page_summary(ln))
                    else:
                        rows.append({"research_topic": ln, "source": path.name})

    return pd.DataFrame(rows)
