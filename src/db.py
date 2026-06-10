from __future__ import annotations

import json
import sqlite3
from pathlib import Path
from typing import Any

from .utils import clean_domain, now_iso

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
DATA_DIR.mkdir(exist_ok=True)
DB_PATH = DATA_DIR / "local_seo_heatmap.sqlite3"


def connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def init_db() -> None:
    with connect() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_name TEXT NOT NULL,
                entity_type TEXT NOT NULL DEFAULT 'Clinic / Location',
                target_business TEXT NOT NULL,
                target_domain TEXT,
                notes TEXT,
                created_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS scans (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                project_id INTEGER NOT NULL,
                keyword TEXT NOT NULL,
                location_query TEXT NOT NULL,
                location_label TEXT,
                center_lat REAL NOT NULL,
                center_lon REAL NOT NULL,
                radius_miles REAL NOT NULL,
                grid_size INTEGER NOT NULL,
                local_depth INTEGER NOT NULL,
                organic_depth INTEGER NOT NULL,
                scan_local INTEGER NOT NULL,
                scan_organic INTEGER NOT NULL,
                created_at TEXT NOT NULL,
                FOREIGN KEY(project_id) REFERENCES projects(id)
            );

            CREATE TABLE IF NOT EXISTS results (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                scan_id INTEGER NOT NULL,
                point_id TEXT NOT NULL,
                row INTEGER NOT NULL,
                col INTEGER NOT NULL,
                lat REAL NOT NULL,
                lon REAL NOT NULL,
                miles_from_center REAL,
                local_rank INTEGER,
                local_rank_label TEXT,
                in_pack INTEGER,
                local_match_name TEXT,
                organic_rank INTEGER,
                organic_url TEXT,
                local_top_json TEXT,
                organic_top_json TEXT,
                error TEXT,
                confidence_note TEXT,
                created_at TEXT NOT NULL,
                FOREIGN KEY(scan_id) REFERENCES scans(id)
            );
            """
        )
        conn.commit()


def upsert_project(project_name: str, entity_type: str, target_business: str, target_domain: str, notes: str = "") -> int:
    init_db()
    project_name = project_name.strip() or target_business.strip() or "Untitled Project"
    target_business = target_business.strip()
    target_domain = clean_domain(target_domain)

    with connect() as conn:
        existing = conn.execute(
            """
            SELECT id FROM projects
            WHERE lower(project_name) = lower(?)
              AND lower(target_business) = lower(?)
              AND lower(COALESCE(target_domain, '')) = lower(?)
            ORDER BY id DESC LIMIT 1
            """,
            (project_name, target_business, target_domain),
        ).fetchone()
        if existing:
            project_id = int(existing["id"])
            conn.execute(
                """
                UPDATE projects
                SET entity_type = ?, notes = ?
                WHERE id = ?
                """,
                (entity_type, notes, project_id),
            )
            conn.commit()
            return project_id

        cur = conn.execute(
            """
            INSERT INTO projects(project_name, entity_type, target_business, target_domain, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (project_name, entity_type, target_business, target_domain, notes, now_iso()),
        )
        conn.commit()
        return int(cur.lastrowid)


def create_scan(
    project_id: int,
    keyword: str,
    location_query: str,
    location_label: str,
    center_lat: float,
    center_lon: float,
    radius_miles: float,
    grid_size: int,
    local_depth: int,
    organic_depth: int,
    scan_local: bool,
    scan_organic: bool,
) -> int:
    init_db()
    with connect() as conn:
        cur = conn.execute(
            """
            INSERT INTO scans(
                project_id, keyword, location_query, location_label, center_lat, center_lon,
                radius_miles, grid_size, local_depth, organic_depth, scan_local, scan_organic, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                project_id,
                keyword.strip(),
                location_query.strip(),
                location_label,
                center_lat,
                center_lon,
                radius_miles,
                grid_size,
                local_depth,
                organic_depth,
                1 if scan_local else 0,
                1 if scan_organic else 0,
                now_iso(),
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def insert_result(scan_id: int, result: dict[str, Any]) -> None:
    init_db()
    with connect() as conn:
        conn.execute(
            """
            INSERT INTO results(
                scan_id, point_id, row, col, lat, lon, miles_from_center,
                local_rank, local_rank_label, in_pack, local_match_name,
                organic_rank, organic_url, local_top_json, organic_top_json,
                error, confidence_note, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                scan_id,
                result.get("point_id"),
                result.get("row"),
                result.get("col"),
                result.get("lat"),
                result.get("lon"),
                result.get("miles_from_center"),
                result.get("local_rank"),
                result.get("local_rank_label"),
                1 if result.get("in_pack") else 0,
                result.get("local_match_name"),
                result.get("organic_rank"),
                result.get("organic_url"),
                json.dumps(result.get("local_top", []), ensure_ascii=False),
                json.dumps(result.get("organic_top", []), ensure_ascii=False),
                result.get("error"),
                result.get("confidence_note"),
                now_iso(),
            ),
        )
        conn.commit()


def get_scan_results(scan_id: int) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            "SELECT * FROM results WHERE scan_id = ? ORDER BY row, col", (scan_id,)
        ).fetchall()
    return [dict(row) for row in rows]


def list_recent_scans(limit: int = 25) -> list[dict[str, Any]]:
    init_db()
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT
                scans.*,
                projects.project_name,
                projects.target_business,
                projects.target_domain,
                COUNT(results.id) AS point_count,
                AVG(CASE WHEN results.local_rank IS NOT NULL THEN results.local_rank END) AS avg_local_rank,
                AVG(CASE WHEN results.organic_rank IS NOT NULL THEN results.organic_rank END) AS avg_organic_rank,
                AVG(CASE WHEN results.in_pack = 1 THEN 1.0 ELSE 0.0 END) AS pack_coverage
            FROM scans
            JOIN projects ON projects.id = scans.project_id
            LEFT JOIN results ON results.scan_id = scans.id
            GROUP BY scans.id
            ORDER BY scans.id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [dict(row) for row in rows]


def get_project(project_id: int) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
    return dict(row) if row else None


def get_scan(scan_id: int) -> dict[str, Any] | None:
    init_db()
    with connect() as conn:
        row = conn.execute(
            """
            SELECT scans.*, projects.project_name, projects.target_business, projects.target_domain
            FROM scans
            JOIN projects ON projects.id = scans.project_id
            WHERE scans.id = ?
            """,
            (scan_id,),
        ).fetchone()
    return dict(row) if row else None
