"""Модель графа зависимостей на NetworkX.

Загружается из таблицы `edges` SQLite при старте. Поддерживает подтверждённые
(confirmed=1) и heuristic (confirmed=0) рёбра.
"""

from __future__ import annotations

from typing import Optional

import networkx as nx


class DependencyGraph:
    """Направленный граф зависимостей (DiGraph) с атрибутами узлов и рёбер."""

    def __init__(self) -> None:
        self.graph: nx.DiGraph = nx.DiGraph()
        self._loaded = False

    def load_from_edges(self, edges: list[dict], confirmed_only: bool = True) -> None:
        """Построить граф из списка рёбер (словари из таблицы edges)."""
        self.graph = nx.DiGraph()
        for e in edges:
            if confirmed_only and not e.get("confirmed"):
                continue
            src = f"{e['source_type']}:{e['source_id']}"
            dst = f"{e['target_type']}:{e['target_id']}"
            self.graph.add_node(src, type=e["source_type"])
            self.graph.add_node(dst, type=e["target_type"])
            self.graph.add_edge(
                src, dst,
                edge_type=e["edge_type"],
                confidence=float(e.get("confidence", 1.0)),
                confirmed=bool(e.get("confirmed")),
                line_number=e.get("line_number"),
            )
        self._loaded = True

    def add_node_attr(self, node_id: str, **attrs) -> None:
        if node_id in self.graph:
            for k, v in attrs.items():
                self.graph.nodes[node_id][k] = v
        else:
            self.graph.add_node(node_id, **attrs)

    def neighbors(self, node_id: str, direction: str = "out",
                  depth: int = 1, edge_types: Optional[list[str]] = None,
                  include_heuristic: bool = False) -> list[dict]:
        """Соседи узла в заданном направлении и глубине."""
        if not self._loaded:
            return []
        if node_id not in self.graph:
            return []
        visited: dict[str, dict] = {}
        frontier = [(node_id, 0)]
        while frontier:
            current, d = frontier.pop(0)
            if d >= depth:
                continue
            nbrs = self.graph.successors(current) if direction in ("out", "both") else []
            if direction in ("in", "both"):
                nbrs = list(nbrs) + list(self.graph.predecessors(current))
            for nbr in nbrs:
                if nbr == node_id:
                    continue
                edge_data = self.graph.get_edge_data(current, nbr)
                if edge_data is None:
                    edge_data = self.graph.get_edge_data(nbr, current) or {}
                etype = edge_data.get("edge_type")
                if edge_types and etype not in edge_types:
                    continue
                if not include_heuristic and not edge_data.get("confirmed", True):
                    continue
                if nbr not in visited:
                    visited[nbr] = {
                        "id": nbr,
                        "type": self.graph.nodes[nbr].get("type"),
                        "via": etype,
                        "depth": d + 1,
                        "confidence": edge_data.get("confidence", 1.0),
                        "confirmed": edge_data.get("confirmed", True),
                    }
                    frontier.append((nbr, d + 1))
        return list(visited.values())

    def outgoing(self, node_id: str, **kwargs) -> list[dict]:
        return self.neighbors(node_id, direction="out", **kwargs)

    def incoming(self, node_id: str, **kwargs) -> list[dict]:
        return self.neighbors(node_id, direction="in", **kwargs)

    def both(self, node_id: str, **kwargs) -> list[dict]:
        return self.neighbors(node_id, direction="both", **kwargs)

    def shortest_path(self, source: str, target: str) -> Optional[list[dict]]:
        if not self._loaded:
            return None
        try:
            path = nx.shortest_path(self.graph, source, target)
        except (nx.NetworkXNoPath, nx.NodeNotFound):
            return None
        steps = []
        for i in range(len(path) - 1):
            a, b = path[i], path[i + 1]
            ed = self.graph.get_edge_data(a, b) or {}
            steps.append({
                "from": a, "to": b,
                "edge_type": ed.get("edge_type"),
                "confirmed": ed.get("confirmed", True),
            })
        return steps

    def cycles(self) -> list[list[str]]:
        """Найти циклические зависимости (циклы в графе импортов)."""
        if not self._loaded:
            return []
        try:
            return list(nx.simple_cycles(self.graph))
        except Exception:
            return []

    def node_count(self) -> int:
        return self.graph.number_of_nodes()

    def edge_count(self) -> int:
        return self.graph.number_of_edges()
