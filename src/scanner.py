from __future__ import annotations

import os
import time
from dataclasses import dataclass
from urllib.parse import urlencode

from playwright.sync_api import Browser, Page, sync_playwright

from .parser import find_local_rank, find_organic_rank, parse_local_items, parse_organic_items
from .utils import likely_google_block

GOOGLE_BASE = "https://www.google.com/search"

ORGANIC_JS = """
() => Array.from(document.querySelectorAll('a')).map(a => {
  const h3 = a.querySelector('h3');
  return {
    href: a.href || '',
    title: h3 ? h3.innerText : '',
    text: a.innerText || ''
  };
}).filter(x => x.href && (x.title || x.text));
"""

LOCAL_JS = """
() => {
  const selectors = [
    'div.VkpGBb',
    'div[data-cid]',
    'div[jscontroller][data-cid]',
    'div.rllt__details',
    'div[role="article"]',
    'div[jsaction*="mouseover"]'
  ];
  const cards = [];
  const pushed = new Set();
  for (const sel of selectors) {
    document.querySelectorAll(sel).forEach((el, idx) => {
      const text = (el.innerText || '').trim();
      if (!text || text.length < 2) return;
      const key = sel + '|' + text.slice(0, 160);
      if (pushed.has(key)) return;
      pushed.add(key);
      const links = Array.from(el.querySelectorAll('a[href]'));
      const mapsLink = links.find(a => (a.href || '').includes('/maps/place/') || (a.href || '').includes('google.com/maps'));
      const webLink = links.find(a => {
        const href = a.href || '';
        return href.startsWith('http') && !href.includes('google.') && !href.includes('gstatic.') && !href.includes('googleusercontent.');
      });
      cards.push({
        selector: sel,
        index: idx,
        text: text,
        href: mapsLink ? mapsLink.href : (links[0] ? links[0].href : ''),
        website: webLink ? webLink.href : ''
      });
    });
  }

  // Fallback for Local Finder pages where cards are mostly anchors.
  Array.from(document.querySelectorAll('a[href*="/maps/place/"]')).forEach((a, idx) => {
    const text = (a.innerText || '').trim();
    const href = a.href || '';
    const key = 'maps-link|' + href;
    if (!href || pushed.has(key)) return;
    pushed.add(key);
    cards.push({selector: 'a[href*="/maps/place/"]', index: idx, text, href, website: ''});
  });

  return cards;
}
"""


@dataclass
class ScanSettings:
    headless: bool = False
    timeout_ms: int = 30000
    pause_seconds: float = 1.0
    locale: str = "en-US"
    timezone_id: str = "America/New_York"
    user_agent: str = (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )


class GoogleRankScanner:
    """Low-volume, no-paid-API scanner for an internal proof of concept.

    This does not bypass CAPTCHAs, rotate proxies, or evade access controls. If Google
    blocks the request, the scanner returns an error for that point.
    """

    def __init__(self, settings: ScanSettings | None = None) -> None:
        self.settings = settings or ScanSettings()
        self._playwright = None
        self.browser: Browser | None = None

    def __enter__(self) -> "GoogleRankScanner":
        self._playwright = sync_playwright().start()
        self.browser = self._playwright.chromium.launch(headless=self.settings.headless)
        return self

    def __exit__(self, exc_type, exc, tb) -> None:  # type: ignore[no-untyped-def]
        if self.browser:
            self.browser.close()
        if self._playwright:
            self._playwright.stop()

    def _new_page(self, lat: float, lon: float) -> Page:
        if not self.browser:
            raise RuntimeError("Scanner browser is not running. Use as a context manager.")
        context = self.browser.new_context(
            geolocation={"latitude": lat, "longitude": lon},
            permissions=["geolocation"],
            locale=self.settings.locale,
            timezone_id=self.settings.timezone_id,
            user_agent=self.settings.user_agent,
            viewport={"width": 1366, "height": 900},
        )
        context.grant_permissions(["geolocation"], origin="https://www.google.com")
        page = context.new_page()
        page.set_default_timeout(self.settings.timeout_ms)
        return page

    def _google_url(self, keyword: str, num: int, local: bool = False) -> str:
        params = {
            "q": keyword,
            "hl": "en",
            "gl": "us",
            "pws": "0",
            "num": str(max(10, min(num, 100))),
        }
        if local:
            params["tbm"] = "lcl"
        return f"{GOOGLE_BASE}?{urlencode(params)}"

    def _accept_google_consent_if_present(self, page: Page) -> None:
        # Consent screens vary by region. Only click standard consent buttons if visible.
        labels = ["Accept all", "I agree", "Reject all"]
        for label in labels:
            try:
                button = page.get_by_role("button", name=label)
                if button.count() > 0 and button.first.is_visible(timeout=1200):
                    button.first.click(timeout=3000)
                    page.wait_for_load_state("domcontentloaded", timeout=8000)
                    break
            except Exception:
                continue

    def _page_block_error(self, page: Page) -> str | None:
        try:
            text = page.locator("body").inner_text(timeout=5000)
        except Exception:
            return None
        if likely_google_block(text):
            return "Google returned a block/CAPTCHA/unusual-traffic page. Stop or slow scans; do not bypass."
        return None

    def scan_point(
        self,
        keyword: str,
        lat: float,
        lon: float,
        target_business: str,
        target_domain: str,
        local_depth: int = 20,
        organic_depth: int = 20,
        scan_local: bool = True,
        scan_organic: bool = True,
    ) -> dict:
        errors: list[str] = []
        confidence_notes: list[str] = []
        local_top: list[dict] = []
        organic_top: list[dict] = []
        local_rank = None
        local_rank_label = f">{local_depth}"
        in_pack = False
        local_match_name = None
        organic_rank = None
        organic_url = None

        if scan_organic:
            page = self._new_page(lat, lon)
            try:
                page.goto(self._google_url(keyword, organic_depth, local=False), wait_until="domcontentloaded")
                self._accept_google_consent_if_present(page)
                page.wait_for_load_state("networkidle", timeout=10000)
                block = self._page_block_error(page)
                if block:
                    errors.append(f"Organic: {block}")
                else:
                    raw_links = page.evaluate(ORGANIC_JS)
                    organic_top = parse_organic_items(raw_links, max_depth=organic_depth)
                    organic_rank, organic_url = find_organic_rank(organic_top, target_domain)
                    if organic_rank is None:
                        confidence_notes.append(f"Target domain not found in top {organic_depth} organic results.")
                time.sleep(self.settings.pause_seconds)
            except Exception as exc:
                errors.append(f"Organic scan error: {type(exc).__name__}: {exc}")
            finally:
                page.context.close()

        if scan_local:
            page = self._new_page(lat, lon)
            try:
                page.goto(self._google_url(keyword, local_depth, local=True), wait_until="domcontentloaded")
                self._accept_google_consent_if_present(page)
                page.wait_for_load_state("networkidle", timeout=10000)
                block = self._page_block_error(page)
                if block:
                    errors.append(f"Local: {block}")
                else:
                    raw_cards = page.evaluate(LOCAL_JS)
                    local_top = parse_local_items(raw_cards, target_business=target_business, max_depth=local_depth)
                    local_rank, local_match_name, match_score = find_local_rank(
                        local_top, target_business=target_business, target_domain=target_domain
                    )
                    if local_rank is not None:
                        local_rank_label = str(local_rank)
                        in_pack = local_rank <= 3
                    else:
                        local_rank_label = f">{local_depth}"
                        confidence_notes.append(
                            f"Target business not found in parsed local results. Best fuzzy match score: {match_score:.2f}."
                        )
                    if not local_top:
                        confidence_notes.append("No local result cards were parsed. Google's local DOM may have changed or local results may not have appeared.")
                time.sleep(self.settings.pause_seconds)
            except Exception as exc:
                errors.append(f"Local scan error: {type(exc).__name__}: {exc}")
            finally:
                page.context.close()

        confidence_notes.append(
            "POC location method: clean browser context + browser geolocation + pws=0. IP and Google's internal location handling can still affect results."
        )

        return {
            "local_rank": local_rank,
            "local_rank_label": local_rank_label,
            "in_pack": in_pack,
            "local_match_name": local_match_name,
            "organic_rank": organic_rank,
            "organic_url": organic_url,
            "local_top": local_top,
            "organic_top": organic_top,
            "error": "; ".join(errors) if errors else None,
            "confidence_note": " ".join(confidence_notes),
        }


def env_headless_default() -> bool:
    return os.getenv("HEADLESS", "0").strip().lower() in {"1", "true", "yes"}
