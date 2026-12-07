"""Context Builder — сборка компактного контекста под задачу с бюджетом токенов.

8-шаговый алгоритм (ARCHITECTURE.md §3.5):
1. определение подсистем
2. поиск символов
3. получение исходных фрагментов
4. зависимости
5. интерфейсы и контракты
6. связанные тесты
7. архитектурные решения
8. формирование контекста с обрезкой под бюджет
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Optional

from indexer.store import Store
from graph.model import DependencyGraph
from graph.queries import dependencies, impact_analysis
from memory.store import MemoryStore
from search.hybrid import HybridSearch


def _estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


@dataclass
class ContextEntry:
    title: str
    source: str  # "файл:строки" или раздел памяти
    snippet: str
    relevance: float = 1.0
    type: str = "source"  # source | dependency | test | architecture


@dataclass
class ContextResult:
    task: str
    budget_tokens: int
    used_tokens: int
    sections: list[dict] = field(default_factory=list)
    entries: list[ContextEntry] = field(default_factory=list)
    truncated: bool = False
    sources: list[str] = field(default_factory=list)


class ContextBuilder:
    def __init__(self, store: Store, search: HybridSearch,
                 graph: DependencyGraph, memory: MemoryStore,
                 default_budget: int = 8000) -> None:
        self.store = store
        self.search = search
        self.graph = graph
        self.memory = memory
        self.default_budget = default_budget

    # ---------------- публичный вход ----------------

    def build(self, task: str, *, budget_tokens: Optional[int] = None,
              include_tests: bool = True,
              include_architecture: bool = True,
              max_depth_dependencies: int = 2) -> ContextResult:
        budget = budget_tokens or self.default_budget
        result = ContextResult(task=task, budget_tokens=budget,
                               used_tokens=0)

        # Шаг 1: подсистемы
        subsystems = self._detect_subsystems(task)
        result.sections.append({
            "title": "Затронутые подсистемы",
            "content": subsystems or "не определены явно",
        })

        # Шаг 2: поиск символов (гибридный)
        symbol_results = self.search.search(task, mode="hybrid", top_k=8)

        # Шаг 3: исходные фрагменты
        source_entries: list[ContextEntry] = []
        seen_files = set()
        for r in symbol_results:
            if r.file and r.file not in seen_files:
                seen_files.add(r.file)
                snippet = r.snippet or self._read_file_lines(r.file,
                                                              r.start_line,
                                                              r.end_line)
                source_entries.append(ContextEntry(
                    title=r.symbol or r.file,
                    source=f"{r.file}:{r.start_line}-{r.end_line}"
                           if r.start_line else r.file,
                    snippet=snippet,
                    relevance=r.score,
                    type="source",
                ))

        # Шаг 4: зависимости (прямые, глубина max_depth_dependencies)
        dep_entries: list[ContextEntry] = []
        dep_nodes = []
        for r in symbol_results:
            node = f"func:{r.file}#{r.symbol}" if (r.file and r.symbol) else None
            if node:
                deps = dependencies(self.graph, node,
                                    direction="out",
                                    max_depth=max_depth_dependencies)
                dep_nodes.extend(deps.get("nodes", []))
        # ограничим и обогатим
        for d in dep_nodes[:12]:
            dep_entries.append(ContextEntry(
                title=d["id"],
                source=d["id"],
                snippet=f"тип={d.get('type')}, через={d.get('via')}, "
                        f"глубина={d.get('depth')}, подтверждено={d.get('confirmed')}",
                relevance=0.7,
                type="dependency",
            ))

        # Шаг 5: интерфейсы/контракты — уже частью symbol_results (эндпоинты)
        # Шаг 6: тесты
        test_entries: list[ContextEntry] = []
        if include_tests:
            test_results = self.search.search(task, mode="hybrid", top_k=5)
            for r in test_results:
                if r.file and ("test" in r.file or "conftest" in r.file or
                               "helpers" in r.file):
                    test_entries.append(ContextEntry(
                        title=r.file,
                        source=f"{r.file}:{r.start_line}-{r.end_line}"
                               if r.start_line else r.file,
                        snippet=r.snippet or "",
                        relevance=r.score,
                        type="test",
                    ))

        # Шаг 7: архитектурные решения
        arch_entries: list[ContextEntry] = []
        if include_architecture:
            for section_name in ("decisions", "known_issues", "status"):
                content = self.memory.read_section(section_name)
                if content:
                    arch_entries.append(ContextEntry(
                        title=section_name,
                        source=f"project_memory/{section_name}.md",
                        snippet=content[:300],
                        relevance=0.8,
                        type="architecture",
                    ))
            # также факты
            for fact in self.memory.get_facts()[:5]:
                arch_entries.append(ContextEntry(
                    title=fact.key,
                    source=fact.source_file,
                    snippet=fact.value,
                    relevance=0.9,
                    type="architecture",
                ))

        # Шаг 8: формирование с обрезкой под бюджет
        all_entries = source_entries + dep_entries + test_entries + arch_entries
        result.entries = self._trim_to_budget(all_entries, budget)
        result.used_tokens = sum(_estimate_tokens(e.snippet) +
                                 _estimate_tokens(e.source) for e in result.entries)
        result.truncated = len(result.entries) < len(all_entries)
        result.sources = sorted({e.source.split(":")[0] for e in result.entries
                                 if e.source})

        # сгруппируем по секциям для вывода
        result.sections.append({
            "title": "Исходные фрагменты",
            "entries": [{"source": e.source, "snippet": e.snippet,
                         "relevance": e.relevance} for e in source_entries],
        })
        if dep_entries:
            result.sections.append({
                "title": "Связанные зависимости",
                "entries": [{"source": e.source, "description": e.snippet}
                            for e in dep_entries],
            })
        if test_entries:
            result.sections.append({
                "title": "Тесты",
                "entries": [{"source": e.source, "description": e.snippet}
                            for e in test_entries],
            })
        if arch_entries:
            result.sections.append({
                "title": "Архитектурные решения",
                "entries": [{"source": e.source, "summary": e.snippet}
                            for e in arch_entries],
            })

        return result

    # ---------------- шаги ----------------

    def _detect_subsystems(self, task: str) -> str:
        """Эвристическое определение подсистем по ключевым словам."""
        task_l = task.lower()
        keywords = {
            "auth": ["auth", "登陆", "вой", "логин", "jwt", "refresh", "сесси", "парол"],
            "chats": ["чат", "chat", "групп", "group", "участник", "participant"],
            "messages": ["сообщен", "message", "история", "реакц", "реакции", "просроч"],
            "media": ["медиа", "media", "аватар", "avatar", "offload", "хранени"],
            "mls": ["mls", "шифрован", "e2ee", "keypackage", "welcome", "ротац"],
            "qr": ["qr", "код", "вход", "ecdsa", "pop"],
            "recovery": ["recovery", "восстановлен", "фраз", "bip39", "бэкап"],
            "websocket": ["ws", "websocket", "рейт", "presence", "онлайн"],
            "push": ["push", "уведомл", "vapid", "web push"],
            "ops": ["ops", "мониторинг", "диск", "очередь", "transfer"],
            "channels": ["канал", "channel", "подписчик", "envelope"],
        }
        found = []
        for sub, kws in keywords.items():
            for kw in kws:
                if kw in task_l:
                    found.append(sub)
                    break
        return ", ".join(found) if found else "общее"

    def _read_file_lines(self, file_path: str, start_line: Optional[int],
                         end_line: Optional[int]) -> str:
        abs_path = self.store.connect().execute(
            "SELECT abs_path FROM files WHERE rel_path = ?", (file_path,)
        ).fetchone()
        if not abs_path:
            return ""
        path = abs_path["abs_path"]
        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
            s = (start_line or 1) - 1
            e = (end_line or len(lines))
            return "".join(lines[s:e])
        except OSError:
            return ""

    def _trim_to_budget(self, entries: list[ContextEntry],
                        budget: int) -> list[ContextEntry]:
        """Обрезка под бюджет токенов.

        Стратегия: сначала наименее релевантные, потом комментарии (в snippet),
        потом тела функций (оставляем сигнатуры).
        """
        # сортируем по релевантности (убывание)
        ordered = sorted(entries, key=lambda e: e.relevance, reverse=True)
        kept: list[ContextEntry] = []
        used = 0
        for e in ordered:
            cost = _estimate_tokens(e.source) + _estimate_tokens(e.snippet)
            if used + cost <= budget:
                kept.append(e)
                used += cost
            else:
                # попробуем урезать snippet
                remaining = budget - used
                if remaining > 60:  # минимум на что-то meaningful
                    cut = e.snippet[: remaining * 4]
                    kept.append(ContextEntry(
                        title=e.title, source=e.source,
                        snippet=cut + "\n... (обрезано под бюджет)",
                        relevance=e.relevance, type=e.type,
                    ))
                    used += remaining
                break
        return kept
