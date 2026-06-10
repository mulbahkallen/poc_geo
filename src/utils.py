from __future__ import annotations

import re
from difflib import SequenceMatcher
from urllib.parse import parse_qs, unquote, urlparse


def now_iso() -> str:
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def clean_domain(domain_or_url: str | None) -> str:
    if not domain_or_url:
        return ""
    value = domain_or_url.strip().lower()
    if not value:
        return ""
    if not value.startswith(("http://", "https://")):
        value = "https://" + value
    parsed = urlparse(value)
    host = parsed.netloc or parsed.path
    host = host.split("@")[-1].split(":")[0]
    if host.startswith("www."):
        host = host[4:]
    return host.strip("/")


def domain_matches(candidate_url: str | None, target_domain: str | None) -> bool:
    target = clean_domain(target_domain)
    candidate = clean_domain(candidate_url)
    if not target or not candidate:
        return False
    return candidate == target or candidate.endswith("." + target) or target.endswith("." + candidate)


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    value = name.lower()
    value = re.sub(r"\b(dr|doctor|md|m\.d|do|d\.o|dds|dmd|phd)\b\.?", " ", value)
    value = re.sub(r"&", " and ", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def fuzzy_name_score(candidate: str | None, target: str | None) -> float:
    c = normalize_name(candidate)
    t = normalize_name(target)
    if not c or not t:
        return 0.0
    if c == t:
        return 1.0
    if t in c or c in t:
        return 0.95
    return SequenceMatcher(None, c, t).ratio()


def name_matches(candidate: str | None, target: str | None, threshold: float = 0.82) -> bool:
    return fuzzy_name_score(candidate, target) >= threshold


def unwrap_google_url(href: str | None) -> str:
    if not href:
        return ""
    href = href.strip()
    if href.startswith("/url?"):
        parsed = urlparse(href)
        qs = parse_qs(parsed.query)
        if "q" in qs:
            return qs["q"][0]
    if "google.com/url" in href:
        parsed = urlparse(href)
        qs = parse_qs(parsed.query)
        if "q" in qs:
            return qs["q"][0]
    return href


def google_maps_place_name_from_url(url: str | None) -> str:
    if not url:
        return ""
    parsed = urlparse(url)
    path = unquote(parsed.path or "")
    marker = "/maps/place/"
    if marker not in path:
        return ""
    after = path.split(marker, 1)[1]
    raw_name = after.split("/", 1)[0]
    return raw_name.replace("+", " ").strip()


def likely_google_block(text: str) -> bool:
    text_l = (text or "").lower()
    block_phrases = [
        "unusual traffic",
        "our systems have detected",
        "sorry, but your computer or network",
        "captcha",
        "to continue, please type",
        "about this page",
    ]
    return any(phrase in text_l for phrase in block_phrases)


def extract_candidate_name(text: str | None, fallback_url: str | None = None) -> str:
    """Best-effort name extraction from a Google local result card.

    Google's DOM changes often. This deliberately uses conservative heuristics.
    """
    if not text:
        return google_maps_place_name_from_url(fallback_url)

    reject_exact = {
        "website",
        "directions",
        "call",
        "save",
        "share",
        "open",
        "hours",
        "reviews",
        "route",
        "menu",
        "book",
        "appointment",
    }
    reject_contains = [
        "sponsored",
        "ad ",
        "stars",
        "rating",
        "open now",
        "closed",
        "km",
        " mi",
        "·",
        "google review",
    ]
    for raw_line in text.splitlines():
        line = raw_line.strip()
        line_l = line.lower()
        if not line or len(line) < 2 or len(line) > 100:
            continue
        if line_l in reject_exact:
            continue
        if any(piece in line_l for piece in reject_contains):
            continue
        if re.fullmatch(r"[\d\s\-().+]+", line):
            continue
        if re.search(r"\b\d{5}\b", line):
            continue
        if re.search(r"\(\d{3}\)|\d{3}[-.]\d{3}[-.]\d{4}", line):
            continue
        # Local result names commonly appear as the first reasonable text line.
        return line

    return google_maps_place_name_from_url(fallback_url)
