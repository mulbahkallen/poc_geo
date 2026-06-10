# Local SEO Heatmap POC

A free first-iteration local SEO ranking heatmap built with Python and Streamlit.

This proof of concept is designed for low-volume internal testing by a local SEO / medical marketing team. It accepts a target business/domain, keyword, target location, and radius, then generates a geo-grid and attempts to collect local and organic rankings from Google using a clean Playwright browser context.

## What this v1 includes

- Streamlit UI
- Target entity setup for clinic/location/practitioner
- Keyword + location + radius scan flow
- 3x3, 5x5, or 7x7 grid generation
- Free Nominatim geocoding with SQLite cache
- Playwright browser geolocation per grid point
- Local result parsing from Google local search pages (`tbm=lcl`)
- Organic result parsing from Google SERPs
- Local heatmap and organic heatmap on OpenStreetMap tiles
- Raw point-level CSV export
- Competitor frequency table
- SQLite scan history

## What this v1 intentionally does not include

- No paid APIs
- No Google Maps API
- No Google Places API
- No paid SERP API
- No paid proxy network
- No CAPTCHA solving
- No scraping bypass or anti-bot evasion
- No scheduled/background scans
- No PDF reports
- No patient data or PHI fields

## Accuracy notes

This tool is a POC, not a production rank tracker. It improves consistency by using:

- A fresh non-persistent browser context per point
- Browser geolocation set to the grid coordinate
- `pws=0` to reduce personalization
- Signed-out browser sessions
- A consistent locale, viewport, and timezone

However, Google may still use IP location, device/network signals, and internal location logic. Manual QA against a few points is required before using the output for client-facing decisions.

## Compliance notes

This code does not bypass Google blocks, rotate proxies, or solve CAPTCHAs. If Google returns a block/CAPTCHA/unusual-traffic page, the app records that error for the point. Keep scans small and user-triggered.

The map uses OpenStreetMap via Folium, not Google Maps. Exports contain derived ranking data, not Google map imagery.

## Local setup

```bash
cd local_seo_heatmap_poc
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
streamlit run app.py
```

On Windows PowerShell:

```powershell
cd local_seo_heatmap_poc
py -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m playwright install chromium
streamlit run app.py
```

## Recommended POC settings

Start very small:

- Grid: 3x3
- Radius: 1-3 miles
- Local depth: 20
- Organic depth: 20
- Headless: off for local desktop testing
- Delay: 1.5-3 seconds

Then validate a few points manually before trusting the output.

## File structure

```text
local_seo_heatmap_poc/
  app.py
  requirements.txt
  README.md
  .env.example
  src/
    db.py
    geo.py
    parser.py
    scanner.py
    scoring.py
    utils.py
    viz.py
  data/
    .gitkeep
```

## Next iteration ideas

- Better target entity matching using known Place ID/manual aliases
- Manual correction workflow for incorrect matches
- Scan comparison by keyword/location/date
- Multi-location project dashboard
- Category extraction for local competitors where visible
- Bulk keyword upload
- Exported client-safe summary report using only derived data
- Optional licensed SERP API integration for production use
