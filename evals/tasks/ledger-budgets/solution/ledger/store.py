"""Expenses in a JSON file: {"next_id": 4, "expenses": [{...}, ...]}."""
from __future__ import annotations

import datetime as dt
import json
import os
from pathlib import Path

from .dates import month_bounds
from .models import Expense, check_category


class Store:
    def __init__(self, path: str | Path):
        self.path = Path(path)

    def _load(self) -> dict:
        if not self.path.exists():
            return {"next_id": 1, "expenses": []}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        data.setdefault("next_id", 1)
        data.setdefault("expenses", [])
        return data

    def _save(self, data: dict) -> None:
        tmp = self.path.with_name(self.path.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.path)

    def add(self, day: dt.date, amount: int, category: str, note: str = "") -> Expense:
        if amount <= 0:
            raise ValueError("amounts must be more than zero")
        data = self._load()
        expense = Expense(data["next_id"], day, amount, check_category(category), note.strip())
        data["expenses"].append(expense.to_dict())
        data["next_id"] += 1
        self._save(data)
        return expense

    def add_many(self, rows: list[tuple[dt.date, int, str, str]]) -> list[Expense]:
        data = self._load()
        added = []
        for day, amount, category, note in rows:
            expense = Expense(data["next_id"], day, amount, check_category(category), note.strip())
            data["expenses"].append(expense.to_dict())
            data["next_id"] += 1
            added.append(expense)
        self._save(data)
        return added

    def all(self) -> list[Expense]:
        return sorted((Expense.from_dict(d) for d in self._load()["expenses"]), key=lambda e: (e.date, e.id))

    def set_budget(self, category: str, cents: int) -> None:
        if cents <= 0:
            raise ValueError("budgets must be more than zero")
        data = self._load()
        data.setdefault("budgets", {})[check_category(category)] = cents
        self._save(data)

    def budgets(self) -> dict[str, int]:
        return dict(self._load().get("budgets", {}))

    def get(self, expense_id: int) -> Expense | None:
        return next((e for e in self.all() if e.id == expense_id), None)

    def in_month(self, month: str) -> list[Expense]:
        start, end = month_bounds(month)
        return [e for e in self.all() if start <= e.date < end]
