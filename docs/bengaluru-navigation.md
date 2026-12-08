# Safora Bengaluru navigation handover

## Run locally

From the repository root in PowerShell, the existing virtual environment and built frontend can serve the app together.

```powershell
$env:SAFEGUARD_MOCK_ROUTING = '0'
$env:SAFEGUARD_REPORT_STORE = 'memory'
.\.venv\Scripts\python.exe -m src.api.server 8000
```

Open http://127.0.0.1:8000 and choose Directions. To rebuild from a clean checkout, run the following first.

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
```

For frontend development, keep the backend running and use `npm.cmd --prefix frontend run dev` in a second terminal. The Vite server on port 5173 proxies API requests to port 8000.

## What failed

The deployed JavaScript bundle contained a loopback backend URL. Requesting `/api/places/search?q=Majestic` directly on Vercel returned the HTML application. The local landmark list was empty, search errors cleared the menu silently, and typeahead could use results from an earlier query. The original backend treated a single nearby record as coverage across a whole walk, counted emergency facilities anywhere as available, and presented fallback factor numbers to the frontend. The baseline suite had one failure because a test depended on the contents of the real crime dataset.

Search now returns local Bengaluru places as you type. An explicit OpenStreetMap button runs a bounded search. Choose a particular station, entrance or stop using its description and coordinates. The calculation endpoint checks walking endpoints against the service rectangle (12.80–13.15 N, 77.40–77.80 E). This rectangle approximates the service area. It is not an administrative boundary.

The React form sends latitude and longitude to `/api/routes/calculate`. The pedestrian OSRM provider requests full geometry in longitude-latitude order. The backend converts coordinates back into named fields, evaluates each candidate and ranks walking times from the provider's duration. Leaflet draws those coordinates in latitude-longitude order. Selecting a path shows its nearby mapped evidence and a help facility within 1 km when available. Purple dots mark historical incident or mapped infrastructure/lighting locations.

## Data inventory on 8 December 2026

| Input and coverage | Provenance and licence | What the records support |
|---|---|---|
| 45 distinct place nodes around central Bengaluru, Majestic, Indiranagar and Domlur | OSM contributors, ODbL. Snapshot 8 December 2026, feature edits March 2019–November 2026. [Per-node links and edit dates](../data/reference/bengaluru_places.json) | Transit stops, stations and one Cubbon Park gate for choosing endpoints. Similar names can refer to different nodes. |
| 6 central Bengaluru road/footway points | OSM contributors, ODbL. Source way edits March 2025–September 2026. [Ways and field mapping](../data/reference/bengaluru_seed_sources.md) | Surface and footway tags converted to project indicators. Current pavement and obstructions are unknown. |
| 3 hospitals and 1 police station | Wikidata structured coordinates, CC0, and OSM, ODbL. Inventory dated 8 December 2026, field survey dates unknown. [Facility list and station](../data/reference/bengaluru_seed_sources.md) · [Wikidata licensing](https://www.wikidata.org/wiki/Wikidata:Licensing) | Locations and facility types. Proximity is straight-line distance from the path. Opening hours, access routes and response times are unknown. |
| 2 station incident reports | Bangalore Mirror, April 2025, and Times of India, May 2026. Publisher copyright, open reuse licence unverified. Only incident facts and representative station locations are stored. [Articles and coordinate sources](../data/reference/bengaluru_seed_sources.md) | Two reported events with no common collection window. The evidence cannot establish neighbourhood crime rates. |
| 0 lighting rows and 0 community reports in the seed | Optional lighting refresh reads OSM lighting tags, ODbL. [Tag definition](https://wiki.openstreetmap.org/wiki/Key:lit) · [OSM licence](https://www.openstreetmap.org/copyright) | A bare streetlamp node cannot establish illumination. Even a tagged road has unknown present-day lighting. |
| BBMP ward complaints and NCRB city totals | Historical training archive and reference data. [BBMP source and licence notes](../data/training/README.md) | Ward grievances and city totals lack street-level incident locations. Routing does not read these files. |

The four active CSVs contained zero exact duplicate rows, blank cells or out-of-area coordinates. The small number of observations and unknown survey dates matter more than completeness of individual cells. Distinct mapped nodes can still refer to the same named transit facility. No independent 10,000-row runtime input was found.

## Reading the score

Coverage estimates the fraction of walking distance within 150 m of records, sampled at midpoints spaced at most 75 m apart. A route needs at least two of lighting, incident history and infrastructure together along at least half its length to qualify. These are engineering thresholds for evidence coverage. They have no calibration against personal risk. Parallel streets and separated crossings can be close geographically. Station and way points are approximate. Remaining observed factors share the day or night weights. Separate site counts and percentages appear under **Why this path?**. Sparse routes return a null score and retain their times and geometry.

## Verification

| Case | Expected | Observed |
|---|---|---|
| Majestic metro to Cubbon Park Gate 4 | Walking alternatives, mapped route, sparse evidence | Two routes, 3.405 km / 45.4 min and 3.583 km / 47.6 min. The first had incident history near 2.5% and infrastructure near 5.1% of the path. Combined coverage was 0%. |
| Indiranagar Metro Station to Domlur bus stop | Route available even with no matching observations | Two routes, 2.462 km / 32.8 min and 2.647 km / 35.3 min. All five factors had zero matches. Both cards withheld scores. |
| Mumbai search and out-of-area route POST | No local search result, no stale path, clear rejection | Search showed no Bengaluru matches. The backend returned HTTP 400 for Mumbai coordinates. |
| Routing service disconnected | Explain failure and clear route cards | A refused provider connection produced HTTP 503 and the browser displayed the service-unavailable message. A separate live repeat also encountered an upstream timeout. |
| No walkable connection | Explain that no route exists between these endpoints | Injected a no-route provider response. The backend returned HTTP 404 and Chrome showed the specific no-route message. |

The production frontend build succeeded. The Python suite passed 185 tests and seven subtests. One PostGIS test was skipped. Chrome passed the independent failure-only run on the final bundle.

The successful live Chrome run loaded 24 map tiles on each trip. Distances and durations are estimates from that run. Tests use the in-memory report store. The PostgreSQL integration test requires a PostGIS test database.

```powershell
.\.venv\Scripts\python.exe -m pytest -q -rs
.\.venv\Scripts\python.exe -m pip install playwright
.\.venv\Scripts\python.exe -m tests.browser_bengaluru
.\.venv\Scripts\python.exe -m tests.browser_bengaluru --failures-only
```

The browser checks use installed Chrome and the built `web/` bundle. The full smoke test requires the public pedestrian router and tile server. Typeahead from the local snapshot works during a geocoder outage. Live search uses the public Nominatim policy and a per-process request limit. Multi-instance deployment needs a shared limiter or another geocoder configured with `NOMINATIM_BASE_URL`. [Nominatim policy](https://operations.osmfoundation.org/policies/nominatim/)

## Deployment

Render keeps the existing `python -m src.api.server` entry point. Vercel builds from `frontend/` into `dist/`. Set Vercel's `VITE_API_BASE` to the Render service's real public HTTPS address and include the frontend origin in Render's `SAFEGUARD_CORS_ORIGINS`. The Vercel build rejects a missing or loopback API address. Local backend builds continue to serve from `web/`. The production URL, Render CORS response, optional authenticated features and persistence need deployment-owner access to verify. [Deployment settings](../README.md)
