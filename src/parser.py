from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse

from .utils import (
    domain_matches,
    extract_candidate_name,
    fuzzy_name_score,
    google_maps_place_name_from_url,
    name_matches,
    unwrap_google_url,
)

GOOGLE_HOSTS = (
    "google.",
    "gstatic.",
    "googleusercontent.",
    "ggpht.",
)


@dataclass
class OrganicItem:
    rank: int
    title: str
    url: str
    domain: str


@dataclass
class LocalItem:
    rank: int
    name: str
    url: str = ""
    website: str = ""
    raw_text: str = ""
    match_score: float = 0.0


def _domain(url: str) -> str:
    parsed = urlparse(url)
    host = parsed.netloc.lower().split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host


def _is_google_internal(url: str) -> bool:
    host = _domain(url)
    return any(piece in host for piece in GOOGLE_HOSTS)


def parse_organic_items(raw_links: list[dict[str, Any]], max_depth: int = 20) -> list[dict[str, Any]]:
    items: list[OrganicItem] = []
    seen_urls: set[str] = set()
    seen_titles: set[str] = set()

    for link in raw_links:
        title = (link.get("title") or link.get("text") or "").strip()
        href = unwrap_google_url(link.get("href") or "")
        if not title or not href.startswith(("http://", "https://")):
            continue
        if _is_google_internal(href):
            continue
        if href in seen_urls or title.lower() in seen_titles:
            continue
        seen_urls.add(href)
        seen_titles.add(title.lower())
        items.append(OrganicItem(rank=len(items) + 1, title=title, url=href, domain=_domain(href)))
        if len(items) >= max_depth:
            break

    return [item.__dict__ for item in items]


def find_organic_rank(items: list[dict[str, Any]], target_domain: str) -> tuple[int | None, str | None]:
    for item in items:
        if domain_matches(item.get("url"), target_domain) or domain_matches(item.get("domain"), target_domain):
            return int(item["rank"]), str(item.get("url") or "")
    return None, None


def parse_local_items(raw_cards: list[dict[str, Any]], target_business: str, max_depth: int = 20) -> list[dict[str, Any]]:
    items: list[LocalItem] = []
    seen_names: set[str] = set()

    for card in raw_cards:
        text = (card.get("text") or "").strip()
        href = card.get("href") or ""
        website = card.get("website") or ""
        name = extract_candidate_name(text, href) or google_maps_place_name_from_url(href)
        name = (name or "").strip()
        if not name:
            continue
        norm = name.lower()
        # De-duplicate noisy nested result containers.
        if norm in seen_names:
            continue
        if len(name) > 120:
            continue
        seen_names.add(norm)
        items.append(
            LocalItem(
                rank=len(items) + 1,
                name=name,
                url=href,
                website=website,
                raw_text=text[:1200],
                match_score=fuzzy_name_score(name, target_business),
            )
        )
        if len(items) >= max_depth:
            break

    return [item.__dict__ for item in items]


def find_local_rank(items: list[dict[str, Any]], target_business: str, target_domain: str | None = None) -> tuple[int | None, str | None, float]:
    best_score = 0.0
    best_name: str | None = None
    best_rank: int | None = None

    for item in items:
        name = item.get("name") or ""
        score = fuzzy_name_score(name, target_business)
        if score > best_score:
            best_score = score
            best_name = name
            best_rank = int(item["rank"])
        if name_matches(name, target_business):
            return int(item["rank"]), str(name), score
        if target_domain and domain_matches(item.get("website"), target_domain):
            return int(item["rank"]), str(name), max(score, 0.9)

    # Do not return weak matches as real ranks.
    if best_score >= 0.78:
        return best_rank, best_name, best_score
    return None, None, best_score
