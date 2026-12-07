"""Skill Registry managing versioned skill metadata and gap tracking."""

from __future__ import annotations

from ..database.repositories import DatabaseManager
from ..database.schemas import SkillGap, SkillRecord


class SkillRegistry:
    """High-level facade over skills_registry and skill_gaps tables."""

    def __init__(self, db: DatabaseManager) -> None:
        self.db = db

    def register(self, record: SkillRecord) -> None:
        self.db.upsert_skill(record)

    def get(self, skill_id: str) -> SkillRecord | None:
        return self.db.get_skill(skill_id)

    def list_all(self) -> list[SkillRecord]:
        return self.db.list_skills(approved_only=False)

    def list_approved(self) -> list[SkillRecord]:
        return self.db.list_skills(approved_only=True)

    def record_gap(self, gap: SkillGap) -> int:
        return self.db.upsert_skill_gap(gap)

    def list_gaps(self, status: str | None = None) -> list[SkillGap]:
        return self.db.list_skill_gaps(status=status)

    def mark_gap_status(self, skill_name: str, status: str) -> None:
        self.db.update_skill_gap_status(skill_name, status)
