from __future__ import annotations

from typing import Any

import folium

from .scoring import rank_color


def build_rank_map(
    results: list[dict[str, Any]],
    center_lat: float,
    center_lon: float,
    target_label: str,
    metric: str = "local",
    zoom_start: int = 13,
) -> folium.Map:
    """Build an open-basemap rank grid.

    metric='local' uses local_rank; metric='organic' uses organic_rank.
    """
    m = folium.Map(location=[center_lat, center_lon], zoom_start=zoom_start, tiles="OpenStreetMap")
    folium.Marker(
        [center_lat, center_lon],
        tooltip="Target center",
        popup=target_label,
        icon=folium.Icon(color="red", icon="map-marker"),
    ).add_to(m)

    for r in results:
        rank = r.get("local_rank") if metric == "local" else r.get("organic_rank")
        label = r.get("local_rank_label") if metric == "local" else (str(rank) if rank else ">depth")
        color = rank_color(rank)
        tooltip = f"{r.get('point_id')} | {metric.title()} rank: {label}"
        popup_html = f"""
        <b>{r.get('point_id')}</b><br>
        Row/Col: {r.get('row')} / {r.get('col')}<br>
        Lat/Lon: {float(r.get('lat')):.5f}, {float(r.get('lon')):.5f}<br>
        Local rank: {r.get('local_rank_label')}<br>
        Local match: {r.get('local_match_name') or 'Not found'}<br>
        Organic rank: {r.get('organic_rank') or 'Not found'}<br>
        Organic URL: {r.get('organic_url') or ''}<br>
        Error: {r.get('error') or 'None'}
        """
        folium.CircleMarker(
            location=[r.get("lat"), r.get("lon")],
            radius=18,
            fill=True,
            fill_opacity=0.88,
            color=color,
            fill_color=color,
            weight=2,
            tooltip=tooltip,
            popup=folium.Popup(popup_html, max_width=350),
        ).add_to(m)
        folium.map.Marker(
            [r.get("lat"), r.get("lon")],
            icon=folium.DivIcon(
                html=f"""
                <div style="font-size: 12px; font-weight: 700; color: #111827; text-align:center; width:44px; margin-left:-22px; margin-top:-7px;">
                    {label}
                </div>
                """
            ),
        ).add_to(m)
    return m
