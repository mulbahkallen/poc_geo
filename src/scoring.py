from __future__ import annotations

import json
from collections import Counter
from typing import Any

import pandas as pd


def rank_bucket(rank: int | None, depth: int = 20) -> str:
    if rank is None:
        return f">{depth}"
    if rank <= 3:
        return "Top 3"
    if rank <= 10:
        return "4-10"
    if rank <= depth:
        return f"11-{depth}"
    return f">{depth}"


def rank_color(rank: int | None, depth: int = 20) -> str:
    if rank is None:
        return "#9ca3af"  # gray
    if rank <= 3:
        return "#6bd35f"  # green
    if rank <= 10:
        return "#facc15"  # yellow
    if rank <= depth:
        return "#f97316"  # orange
    return "#dc2626"  # red


def result_dataframe(results: list[dict[str, Any]]) -> pd.DataFrame:
    rows = []
    for r in results:
        rows.append(
            {
                "point_id": r.get("point_id"),
                "row": r.get("row"),
                "col": r.get("col"),
                "lat": r.get("lat"),
                "lon": r.get("lon"),
                "miles_from_center": r.get("miles_from_center"),
                "local_rank": r.get("local_rank"),
                "local_rank_label": r.get("local_rank_label"),
                "in_pack": bool(r.get("in_pack")),
                "local_match_name": r.get("local_match_name"),
                "organic_rank": r.get("organic_rank"),
                "organic_url": r.get("organic_url"),
                "error": r.get("error"),
                "confidence_note": r.get("confidence_note"),
            }
        )
    return pd.DataFrame(rows)


def summarize_results(results: list[dict[str, Any]]) -> dict[str, Any]:
    df = result_dataframe(results)
    if df.empty:
        return {
            "points": 0,
            "avg_local_rank": None,
            "top_3_coverage": 0.0,
            "avg_organic_rank": None,
            "organic_found_coverage": 0.0,
            "error_points": 0,
        }
    local_found = df["local_rank"].dropna()
    organic_found = df["organic_rank"].dropna()
    return {
        "points": len(df),
        "avg_local_rank": round(float(local_found.mean()), 2) if not local_found.empty else None,
        "top_3_coverage": round(float(df["in_pack"].mean() * 100), 1) if "in_pack" in df else 0.0,
        "avg_organic_rank": round(float(organic_found.mean()), 2) if not organic_found.empty else None,
        "organic_found_coverage": round(float((df["organic_rank"].notna()).mean() * 100), 1) if "organic_rank" in df else 0.0,
        "error_points": int(df["error"].notna().sum()) if "error" in df else 0,
    }


def competitor_frequency(results: list[dict[str, Any]], limit: int = 15) -> list[dict[str, Any]]:
    counter: Counter[str] = Counter()
    rank_sum: Counter[str] = Counter()
    for r in results:
        raw = r.get("local_top_json") or r.get("local_top") or []
        if isinstance(raw, str):
            try:
                items = json.loads(raw)
            except Exception:
                items = []
        else:
            items = raw
        for item in items[:10]:
            name = (item.get("name") or "").strip()
            rank = item.get("rank")
            if not name:
                continue
            counter[name] += 1
            if rank:
                rank_sum[name] += float(rank)
    rows = []
    for name, count in counter.most_common(limit):
        rows.append(
            {
                "business": name,
                "appearances_top_10": count,
                "avg_rank_when_seen": round(rank_sum[name] / count, 2) if count else None,
            }
        )
    return rows
