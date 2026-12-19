"""The expense record."""
from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field

CATEGORIES = ("food", "transport", "housing", "fun", "health", "other")


def check_category(category: str) -> str:
    c = category.strip().lower()
    if c not in CATEGORIES:
        raise ValueError(f"unknown category {category!r}; use one of: {', '.join(CATEGORIES)}")
    return c


def clean_tags(tags) -> list[str]:
    """Lowercased, without duplicates or blanks, sorted."""
    return sorted({t.strip().lower() for t in tags if t.strip()})


@dataclass
class Expense:
    id: int
    date: dt.date
    amount: int          # cents
    category: str
    note: str = ""
    tags: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return {"id": self.id, "date": self.date.isoformat(), "amount": self.amount,
                "category": self.category, "note": self.note, "tags": list(self.tags)}

    @classmethod
    def from_dict(cls, d: dict) -> Expense:
        return cls(int(d["id"]), dt.date.fromisoformat(d["date"]), int(d["amount"]), d["category"],
                   d.get("note", ""), list(d.get("tags", [])))
