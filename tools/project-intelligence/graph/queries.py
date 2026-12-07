"""Запросы к графу зависимостей: прямые/обратные зависимости, влияние."""

from __future__ import annotations

from typing import Optional

from .model import DependencyGraph


def node_id(type_: str, id_: str) -> str:
    return f"{type_}:{id_}"


def dependencies(graph: DependencyGraph, node: str, *,
                 direction: str = "out", max_depth: int = 3,
                 edge_types: Optional[list[str]] = None,
                 include_heuristic: bool = False) -> dict:
    """Вернуть зависимости узла со статистикой."""
    result = graph.neighbors(node, direction=direction, depth=max_depth,
                             edge_types=edge_types,
                             include_heuristic=include_heuristic)
    confirmed = [r for r in result if r.get("confirmed")]
    heuristic = [r for r in result if not r.get("confirmed")]
    return {
        "node": node,
        "direction": direction,
        "max_depth": max_depth,
        "total": len(result),
        "confirmed": len(confirmed),
        "heuristic": len(heuristic),
        "nodes": result,
        "cycles": graph.cycles() if direction == "out" else [],
    }


def impact_analysis(graph: DependencyGraph, node: str, *,
                    edge_types: Optional[list[str]] = None,
                    max_depth: int = 3,
                    include_heuristic: bool = False) -> dict:
    """Кто затронут при изменении узла (обратные зависимости).

    Ходит по рёбрам в направлении 'in' (кто ссылается на узел).
    Для моделей пробует также короткое имя (Message → models.message.Message).
    """
    nodes_to_try = [node]
    if node.startswith("model:"):
        short = "model:" + node.split(":")[-1].split(".")[-1]
        if short != node:
            nodes_to_try.append(short)
    all_impacted: list[dict] = []
    seen = set()
    for n in nodes_to_try:
        result = graph.neighbors(n, direction="in", depth=max_depth,
                                 edge_types=edge_types,
                                 include_heuristic=include_heuristic)
        for r in result:
            key = r["id"]
            if key not in seen:
                seen.add(key)
                all_impacted.append(r)
    confirmed = [r for r in all_impacted if r.get("confirmed")]
    heuristic = [r for r in all_impacted if not r.get("confirmed")]
    recommendation = None
    for r in confirmed:
        if r.get("type") == "function":
            recommendation = f"Проверить тесты, покрывающие {r['id']}"
            break
    return {
        "node": node,
        "impacted_nodes": all_impacted,
        "total": len(all_impacted),
        "confirmed": len(confirmed),
        "heuristic": len(heuristic),
        "summary": f"Изменение узла затрагивает {len(all_impacted)} узлов "
                   f"({len(confirmed)} подтверждённых, {len(heuristic)} heuristic)",
        "recommendation": recommendation,
    }
