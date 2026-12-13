"""Re-export deterministic fingerprints and idempotency helpers for orchestrator callers."""

from ..database.dedup import (
    EXTERNAL_MUTATING_ACTION_PREFIXES,
    compute_action_idempotency_key,
    compute_discovery_schedule_key,
    compute_job_fingerprint,
    is_external_mutating_action,
)

__all__ = [
    "EXTERNAL_MUTATING_ACTION_PREFIXES",
    "compute_action_idempotency_key",
    "compute_discovery_schedule_key",
    "compute_job_fingerprint",
    "is_external_mutating_action",
]
