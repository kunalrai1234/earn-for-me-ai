"""Deterministic fingerprints, idempotency keys, scheduling slot keys, and external mutation guards."""

from __future__ import annotations

import hashlib
import re
from datetime import datetime, timezone
from urllib.parse import urlparse


EXTERNAL_MUTATING_ACTION_PREFIXES: tuple[str, ...] = (
    "submit_proposal",
    "submit_bid",
    "send_message",
    "submit_profile_update",
    "publish_profile",
    "upload_portfolio",
    "finalize_delivery",
    "submit_application",
    "record_payment",
    "withdraw_funds",
)


def _normalize_text(value: str) -> str:
    return re.sub(r"\s+", " ", (value or "").strip().lower())


def compute_job_fingerprint(
    *,
    platform_name: str,
    title: str,
    client_name: str = "",
    url: str = "",
    external_job_id: str = "",
) -> str:
    """Produce a deterministic job fingerprint independent of tracking query params."""
    plat = _normalize_text(platform_name)
    norm_title = _normalize_text(title)
    norm_client = _normalize_text(client_name)
    canonical_path = ""
    if url:
        parsed = urlparse(url.strip())
        if parsed.netloc or parsed.path:
            canonical_path = f"{parsed.netloc.lower()}{parsed.path.rstrip('/').lower()}"
    basis = f"{plat}|{norm_title}|{norm_client}|{canonical_path}"
    if not norm_title and external_job_id:
        basis = f"{plat}|ext:{_normalize_text(external_job_id)}"
    digest = hashlib.sha256(basis.encode("utf-8")).hexdigest()[:24]
    return f"jobfp_{digest}"


def compute_action_idempotency_key(
    entity_type: str,
    entity_id: str | int,
    action: str,
    content_hash: str = "",
) -> str:
    """Create a deterministic idempotency key preventing duplicate mutations."""
    raw = f"{_normalize_text(entity_type)}:{str(entity_id).strip()}:{_normalize_text(action)}:{content_hash.strip()}"
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()[:20]
    return f"idem_{_normalize_text(entity_type)}_{digest}"


def compute_discovery_schedule_key(
    interval_seconds: float = 1800.0,
    when: datetime | None = None,
) -> str:
    """Bucket timestamps to uniform intervals so local and cloud schedulers share one slot key."""
    interval = max(60, int(interval_seconds))
    now = when.astimezone(timezone.utc) if when else datetime.now(timezone.utc)
    bucket_epoch = (int(now.timestamp()) // interval) * interval
    slot_dt = datetime.fromtimestamp(bucket_epoch, tz=timezone.utc)
    return f"discovery_slot:{slot_dt.strftime('%Y-%m-%dT%H:%MZ')}:{interval}s"


def is_external_mutating_action(action_or_task_type: str) -> bool:
    """Identify actions whose uncertain outcome requires reconciliation before retry."""
    lowered = _normalize_text(action_or_task_type)
    return any(prefix in lowered for prefix in EXTERNAL_MUTATING_ACTION_PREFIXES)
