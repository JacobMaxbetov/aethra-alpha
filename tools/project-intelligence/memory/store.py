"""Архитектурная память: факты, гипотезы, markdown-разделы.

Хранится на диске в `project_memory/` и дублируется в SQLite таблицах
`project_memory_facts` / `project_memory_hypotheses`.
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Optional

from indexer.store import Store


@dataclass
class Fact:
    key: str
    value: str
    source_file: str
    source_lines: Optional[str] = None
    confirmed_by: str = "code"
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


@dataclass
class Hypothesis:
    key: str
    value: str
    rationale: Optional[str] = None
    verification_plan: Optional[str] = None
    status: str = "unverified"
    created_at: Optional[str] = None
    updated_at: Optional[str] = None


class MemoryStore:
    def __init__(self, store: Store, memory_dir: str = "project_memory") -> None:
        self.store = store
        self.memory_dir = memory_dir
        os.makedirs(self.memory_dir, exist_ok=True)
        os.makedirs(os.path.join(self.memory_dir, "decisions"), exist_ok=True)

    # ---------------- факты ----------------

    def add_fact(self, key: str, value: str, source_file: str,
                 source_lines: Optional[str] = None,
                 confirmed_by: str = "code") -> Fact:
        fact = Fact(key=key, value=value, source_file=source_file,
                    source_lines=source_lines, confirmed_by=confirmed_by)
        self._write_facts_file()
        self.store.upsert_fact(key, value, source_file, source_lines,
                               confirmed_by)
        return fact

    def get_facts(self) -> list[Fact]:
        rows = self.store.get_facts()
        return [Fact(**{k: r[k] for k in ("key", "value", "source_file",
                                            "source_lines", "confirmed_by",
                                            "created_at", "updated_at")})
                for r in rows]

    def _write_facts_file(self) -> None:
        path = os.path.join(self.memory_dir, "facts.json")
        facts = self.store.get_facts()
        data = {"version": 1, "facts": [
            {"key": r["key"], "value": r["value"],
             "source_file": r["source_file"],
             "source_lines": r["source_lines"],
             "confirmed_by": r["confirmed_by"],
             "created_at": r["created_at"], "updated_at": r["updated_at"]}
            for r in facts
        ]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ---------------- гипотезы ----------------

    def add_hypothesis(self, key: str, value: str,
                       rationale: Optional[str] = None,
                       verification_plan: Optional[str] = None,
                       status: str = "unverified") -> Hypothesis:
        hyp = Hypothesis(key=key, value=value, rationale=rationale,
                         verification_plan=verification_plan, status=status)
        self._write_hypotheses_file()
        self.store.upsert_hypothesis(key, value, rationale, verification_plan,
                                     status)
        return hyp

    def get_hypotheses(self) -> list[Hypothesis]:
        rows = self.store.get_hypotheses()
        return [Hypothesis(**{k: r[k] for k in ("key", "value", "rationale",
                                                "verification_plan", "status",
                                                "created_at", "updated_at")})
                for r in rows]

    def _write_hypotheses_file(self) -> None:
        path = os.path.join(self.memory_dir, "hypotheses.json")
        hyps = self.store.get_hypotheses()
        data = {"version": 1, "hypotheses": [
            {"key": r["key"], "value": r["value"],
             "rationale": r["rationale"],
             "verification_plan": r["verification_plan"],
             "status": r["status"],
             "created_at": r["created_at"], "updated_at": r["updated_at"]}
            for r in hyps
        ]}
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)

    # ---------------- markdown разделы памяти ----------------

    def read_section(self, section: str) -> Optional[str]:
        path = os.path.join(self.memory_dir, f"{section}.md")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        return None

    def write_section(self, section: str, content: str) -> None:
        path = os.path.join(self.memory_dir, f"{section}.md")
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)

    def read_decision(self, decision_id: str) -> Optional[str]:
        path = os.path.join(self.memory_dir, "decisions", f"{decision_id}.md")
        if os.path.exists(path):
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        return None

    def list_sections(self) -> list[str]:
        sections = []
        for name in ("architecture", "rules", "components", "known_issues",
                     "status", "changelog"):
            if os.path.exists(os.path.join(self.memory_dir, f"{name}.md")):
                sections.append(name)
        dec_dir = os.path.join(self.memory_dir, "decisions")
        if os.path.isdir(dec_dir):
            for fn in os.listdir(dec_dir):
                if fn.endswith(".md"):
                    sections.append(f"decisions/{fn[:-3]}")
        return sections
