"""Facts about one SAP system that rarely change: field lists, kinds of tables, and how a user sees dates and amounts.

They are read from SAP once and kept in a file, which saves time on every later read.
"""
from __future__ import annotations

import json
from pathlib import Path


class Memory:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else None
        data = {}
        if self.path and self.path.exists():
            try:
                data = json.loads(self.path.read_text(encoding="utf-8"))
            except ValueError:
                data = {}                              # a damaged file only costs time: everything is read again
        self.fields: dict[str, list[dict]] = data.get("fields", {})          # table -> fields as SAP describes them
        self.tables: dict[str, dict] = data.get("tables", {})                # table -> client, delivery class
        self.users: dict[str, dict] = data.get("users", {})                  # user -> date format, decimal sign

    def save(self) -> None:
        if not self.path:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        new = self.path.with_suffix(".new")
        new.write_text(json.dumps({"fields": self.fields, "tables": self.tables, "users": self.users},
                                  ensure_ascii=False), encoding="utf-8")
        new.replace(self.path)
