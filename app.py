from __future__ import annotations

import json
import time
from pathlib import Path

import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from src.db import (
    create_scan,
    get_scan,
    get_scan_results,
    init_db,
    insert_result,
    list_recent_scans,
    upsert_project,
)
from src.geo import generate_square_grid, geocode_location
from src.scanner import GoogleRankScanner, ScanSettings, env_headless_default
from src.scoring import competitor_frequency, result_dataframe, summarize_results
from src.viz import build_rank_map

st.set_page_config(
    page_title="Local SEO Heatmap POC",
    page_icon="📍",
    layout="wide",
)

init_db()

APP_DIR = Path(__file__).resolve().parent


def _init_session() -> None:
    defaults = {
        "last_scan_id": None,
        "last_results": [],
        "last_scan_meta": None,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


_init_session()


def run_scan(
    project_name: str,
    entity_type: str,
    target_business: str,
    target_domain: str,
    keyword: str,
    location_query: str,
    radius_miles: float,
    grid_size: int,
    local_depth: int,
    organic_depth: int,
    scan_local: bool,
    scan_organic: bool,
    headless: bool,
    timeout_ms: int,
    pause_seconds: float,
) -> tuple[int, dict, list[dict]]:
    project_id = upsert_project(project_name, entity_type, target_business, target_domain)
    location_label, center_lat, center_lon = geocode_location(location_query)
    points = generate_square_grid(center_lat, center_lon, radius_miles, grid_size)
    scan_id = create_scan(
        project_id=project_id,
        keyword=keyword,
        location_query=location_query,
        location_label=location_label,
        center_lat=center_lat,
        center_lon=center_lon,
        radius_miles=radius_miles,
        grid_size=grid_size,
        local_depth=local_depth,
        organic_depth=organic_depth,
        scan_local=scan_local,
        scan_organic=scan_organic,
    )

    progress = st.progress(0, text="Starting scan...")
    status_box = st.empty()
    results: list[dict] = []
    settings = ScanSettings(headless=headless, timeout_ms=timeout_ms, pause_seconds=pause_seconds)

    with GoogleRankScanner(settings=settings) as scanner:
        total = len(points)
        for idx, point in enumerate(points, start=1):
            status_box.info(
                f"Scanning point {idx}/{total}: {point.point_id} "
                f"({point.lat:.5f}, {point.lon:.5f})"
            )
            try:
                scan_data = scanner.scan_point(
                    keyword=keyword,
                    lat=point.lat,
                    lon=point.lon,
                    target_business=target_business,
                    target_domain=target_domain,
                    local_depth=local_depth,
                    organic_depth=organic_depth,
                    scan_local=scan_local,
                    scan_organic=scan_organic,
                )
            except Exception as exc:
                scan_data = {
                    "local_rank": None,
                    "local_rank_label": f">{local_depth}",
                    "in_pack": False,
                    "local_match_name": None,
                    "organic_rank": None,
                    "organic_url": None,
                    "local_top": [],
                    "organic_top": [],
                    "error": f"Point scan failed: {type(exc).__name__}: {exc}",
                    "confidence_note": "The scan failed before results could be parsed.",
                }

            result = {
                "point_id": point.point_id,
                "row": point.row,
                "col": point.col,
                "lat": point.lat,
                "lon": point.lon,
                "miles_from_center": point.miles_from_center,
                **scan_data,
            }
            insert_result(scan_id, result)
            results.append(result)
            progress.progress(idx / total, text=f"Completed {idx}/{total} points")
            time.sleep(0.2)

    status_box.success("Scan complete.")
    meta = {
        "scan_id": scan_id,
        "project_id": project_id,
        "keyword": keyword,
        "location_query": location_query,
        "location_label": location_label,
        "center_lat": center_lat,
        "center_lon": center_lon,
        "radius_miles": radius_miles,
        "grid_size": grid_size,
        "local_depth": local_depth,
        "organic_depth": organic_depth,
    }
    return scan_id, meta, results


def display_scan(scan_meta: dict, results: list[dict]) -> None:
    if not results:
        st.warning("No scan results to display yet.")
        return

    summary = summarize_results(results)
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("Grid Points", summary["points"])
    c2.metric("Avg Local Rank", summary["avg_local_rank"] if summary["avg_local_rank"] is not None else "Not found")
    c3.metric("Top 3 Coverage", f"{summary['top_3_coverage']}%")
    c4.metric("Avg Organic Rank", summary["avg_organic_rank"] if summary["avg_organic_rank"] is not None else "Not found")
    c5.metric("Point Errors", summary["error_points"])

    tab_local, tab_organic, tab_table, tab_competitors = st.tabs(
        ["Local Heatmap", "Organic Heatmap", "Raw Data", "Competitors"]
    )

    with tab_local:
        st.caption("Green = top 3, yellow = 4-10, orange = 11-20, gray = not found within depth.")
        fmap = build_rank_map(
            results,
            center_lat=float(scan_meta["center_lat"]),
            center_lon=float(scan_meta["center_lon"]),
            target_label=scan_meta.get("location_label") or scan_meta.get("location_query") or "Target center",
            metric="local",
        )
        st_folium(fmap, use_container_width=True, height=650)

    with tab_organic:
        fmap = build_rank_map(
            results,
            center_lat=float(scan_meta["center_lat"]),
            center_lon=float(scan_meta["center_lon"]),
            target_label=scan_meta.get("location_label") or scan_meta.get("location_query") or "Target center",
            metric="organic",
        )
        st_folium(fmap, use_container_width=True, height=650, key="organic_map")

    with tab_table:
        df = result_dataframe(results)
        st.dataframe(df, use_container_width=True, hide_index=True)
        csv = df.to_csv(index=False).encode("utf-8")
        st.download_button(
            "Download point data CSV",
            data=csv,
            file_name=f"local_seo_heatmap_scan_{scan_meta.get('scan_id', 'latest')}.csv",
            mime="text/csv",
        )

        with st.expander("Parsed result detail for QA"):
            point_ids = [r["point_id"] for r in results]
            selected_point = st.selectbox("Select point", point_ids)
            record = next((r for r in results if r["point_id"] == selected_point), None)
            if record:
                st.write("Local top results")
                local_top = record.get("local_top") or []
                if isinstance(local_top, str):
                    try:
                        local_top = json.loads(local_top)
                    except Exception:
                        local_top = []
                st.dataframe(pd.DataFrame(local_top), use_container_width=True)
                st.write("Organic top results")
                organic_top = record.get("organic_top") or []
                if isinstance(organic_top, str):
                    try:
                        organic_top = json.loads(organic_top)
                    except Exception:
                        organic_top = []
                st.dataframe(pd.DataFrame(organic_top), use_container_width=True)

    with tab_competitors:
        competitors = competitor_frequency(results)
        if competitors:
            st.dataframe(pd.DataFrame(competitors), use_container_width=True, hide_index=True)
        else:
            st.info("No local competitor data was parsed for this scan.")


def main() -> None:
    st.title("Local SEO Ranking Heatmap POC")
    st.caption(
        "Free first iteration: Streamlit + Playwright + Nominatim + OpenStreetMap. "
        "No paid APIs, no paid proxy network, no Google Maps API."
    )

    with st.expander("Important accuracy and compliance notes", expanded=False):
        st.markdown(
            """
            - This is a low-volume internal proof of concept, not a production rank-tracking platform.
            - It uses a fresh browser context, browser geolocation, and `pws=0`, but Google may still use IP, cookies, device signals, and its own location logic.
            - It does not bypass CAPTCHAs, rotate proxies, or evade access controls. If Google blocks a point, the app records the error.
            - Public Nominatim geocoding is cached and should only be used for low-volume, user-triggered lookups.
            - Reports use an OpenStreetMap basemap and derived ranking data only.
            """
        )

    scan_tab, history_tab = st.tabs(["Run Scan", "History"])

    with scan_tab:
        st.subheader("1. Target Entity")
        c1, c2 = st.columns(2)
        with c1:
            project_name = st.text_input("Project / Client Name", value="Demo Medical Practice")
            entity_type = st.selectbox(
                "Entity Type",
                ["Clinic / Location", "Practitioner", "Multi-location Brand"],
                index=0,
            )
        with c2:
            target_business = st.text_input(
                "Target Business / Practitioner Name",
                value="",
                placeholder="Example: Hyatt Health or Dr. Jane Smith",
            )
            target_domain = st.text_input(
                "Target Website Domain",
                value="",
                placeholder="example.com",
            )

        st.subheader("2. Scan Setup")
        c1, c2, c3 = st.columns(3)
        with c1:
            keyword = st.text_input("Keyword", placeholder="urgent care near me")
        with c2:
            location_query = st.text_input("Target Location", placeholder="Wayne, NJ or 123 Main St, Wayne, NJ")
        with c3:
            radius_miles = st.number_input("Radius in Miles", min_value=0.5, max_value=25.0, value=3.0, step=0.5)

        with st.expander("Advanced settings", expanded=False):
            a1, a2, a3, a4 = st.columns(4)
            with a1:
                grid_size = st.selectbox("Grid Size", [3, 5, 7], index=1)
            with a2:
                local_depth = st.selectbox("Local Depth", [10, 20], index=1)
            with a3:
                organic_depth = st.selectbox("Organic Depth", [10, 20, 50], index=1)
            with a4:
                headless = st.checkbox("Headless browser", value=env_headless_default())

            b1, b2, b3 = st.columns(3)
            with b1:
                scan_local = st.checkbox("Scan local results", value=True)
            with b2:
                scan_organic = st.checkbox("Scan organic results", value=True)
            with b3:
                pause_seconds = st.number_input("Delay between page loads", min_value=0.5, max_value=10.0, value=1.5, step=0.5)
            timeout_ms = st.slider("Page timeout seconds", min_value=10, max_value=90, value=30) * 1000

        point_count = grid_size * grid_size
        st.info(
            f"This will run {point_count} grid points. Each point can load up to "
            f"{int(scan_local) + int(scan_organic)} Google result pages. Keep POC scans small."
        )

        run = st.button("Run Live Scan", type="primary")
        if run:
            if not target_business.strip() and not target_domain.strip():
                st.error("Enter at least a target business name or target domain. Local rank matching needs a target entity.")
                st.stop()
            if not keyword.strip():
                st.error("Enter a keyword.")
                st.stop()
            if not location_query.strip():
                st.error("Enter a target location.")
                st.stop()
            if point_count > 49:
                st.error("For the free POC, keep scans at 7x7 or smaller.")
                st.stop()

            try:
                scan_id, scan_meta, results = run_scan(
                    project_name=project_name,
                    entity_type=entity_type,
                    target_business=target_business,
                    target_domain=target_domain,
                    keyword=keyword,
                    location_query=location_query,
                    radius_miles=radius_miles,
                    grid_size=grid_size,
                    local_depth=local_depth,
                    organic_depth=organic_depth,
                    scan_local=scan_local,
                    scan_organic=scan_organic,
                    headless=headless,
                    timeout_ms=timeout_ms,
                    pause_seconds=pause_seconds,
                )
                st.session_state.last_scan_id = scan_id
                st.session_state.last_results = results
                st.session_state.last_scan_meta = scan_meta
            except Exception as exc:
                st.error(f"Scan failed: {type(exc).__name__}: {exc}")
                st.stop()

        if st.session_state.last_results and st.session_state.last_scan_meta:
            st.divider()
            st.subheader("Latest Scan Results")
            display_scan(st.session_state.last_scan_meta, st.session_state.last_results)

    with history_tab:
        st.subheader("Recent Scans")
        scans = list_recent_scans(limit=50)
        if not scans:
            st.info("No scans saved yet.")
            return
        hist_df = pd.DataFrame(scans)
        st.dataframe(
            hist_df[
                [
                    "id",
                    "created_at",
                    "project_name",
                    "target_business",
                    "keyword",
                    "location_query",
                    "radius_miles",
                    "grid_size",
                    "point_count",
                    "avg_local_rank",
                    "pack_coverage",
                    "avg_organic_rank",
                ]
            ],
            use_container_width=True,
            hide_index=True,
        )
        selected_id = st.selectbox("Open saved scan", [int(s["id"]) for s in scans])
        if st.button("Load Scan"):
            scan = get_scan(selected_id)
            results = get_scan_results(selected_id)
            if scan:
                meta = {
                    "scan_id": selected_id,
                    "keyword": scan["keyword"],
                    "location_query": scan["location_query"],
                    "location_label": scan["location_label"],
                    "center_lat": scan["center_lat"],
                    "center_lon": scan["center_lon"],
                    "radius_miles": scan["radius_miles"],
                    "grid_size": scan["grid_size"],
                    "local_depth": scan["local_depth"],
                    "organic_depth": scan["organic_depth"],
                }
                st.session_state.last_scan_id = selected_id
                st.session_state.last_scan_meta = meta
                st.session_state.last_results = results
                display_scan(meta, results)


if __name__ == "__main__":
    main()
