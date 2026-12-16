"""Small deterministic metric helpers; no model fitting or external services."""

import math


def precision_recall_f1(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    return {
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(2 * precision * recall / (precision + recall), 6)
        if precision + recall
        else 0.0,
    }


def retrieval_metrics(
    ranked_ids: list[str], grades: dict[str, int], k: int = 5
) -> dict[str, float | None]:
    ranked = ranked_ids[:k]
    relevant = {item for item, grade in grades.items() if grade > 0}
    hits = [i for i, item in enumerate(ranked, 1) if item in relevant]
    dcg = sum(
        (2 ** grades.get(item, 0) - 1) / math.log2(i + 1)
        for i, item in enumerate(ranked, 1)
    )
    ideal = sorted(grades.values(), reverse=True)[:k]
    idcg = sum((2**grade - 1) / math.log2(i + 1) for i, grade in enumerate(ideal, 1))
    return {
        "recall_at_k": round(len(hits) / len(relevant), 6) if relevant else None,
        "mrr": round(1 / hits[0], 6) if hits else 0.0,
        "ndcg_at_k": round(dcg / idcg, 6) if idcg else 0.0,
    }
