# SafeGuard — Contextual Safety Score & Night Navigation Engine

**SafeGuard** is a contextual safety navigation system and web companion built to help **college students and night travelers** compare route trade-offs clearly. The engine ingests environmental, historical, and verified community safety data, normalizes it, and produces both a transparent **Safety Score (0–100)** and plain-English street observations (walking time, verified lighting/road conditions, and nearest help centers).

> **Disclaimer:** SafeGuard does **not** predict crime. Safety Scores are contextual analytical signals derived from identifiable data sources — lighting quality, historical crime counts, emergency service proximity, infrastructure conditions, and verified community observations.

---

## Table of Contents

1. [Architecture & Pipeline](#architecture--pipeline)
2. [Folder Structure](#folder-structure)
3. [Data Sources](#data-sources)
4. [Safety Factors & Weighting](#safety-factors--weighting)
5. [Scoring Methodology](#scoring-methodology)
6. [Installation & Setup](#installation--setup)
7. [Running the App & Server](#running-the-app--server)
   - [Deploy on Vercel and Render](#deploy-on-vercel-and-render)
8. [Frontend (Walker Map & Moderator Portal)](#frontend-walker-map--moderator-portal)
9. [API Reference](#api-reference)
10. [Running Tests](#running-tests)
11. [Example Input & Output](#example-input--output)
12. [Integration Guide](#integration-guide)

---

## Architecture & Pipeline

```text
Raw Safety Data (CSV / JSON / PostGIS) & Route Request
                      │
                      ▼
       [ Data Validation & Cleaning ]
                      │
                      ▼
   [ Route Fetch (OSRM Driving / Walking / Mock) ]
                      │
                      ▼
       [ Spatial Buffer Filter (1 km) ]
                      │
                      ▼
         [ Individual Factor Scorers ]
  ┌──────────┬───────────┼──────────────┬────────────┐
  │          │           │              │            │
Lighting   Crime     Emergency    Infrastructure  Community
(0-100)   (0-100)     Access        (0-100)        Reports
                      (0-100)                      (0-100)
  │          │           │              │            │
  └──────────┴───────────┼──────────────┴────────────┘
                         │
                         ▼
   [ Weighted Safety Aggregator (Day / Night) ]
            (src/config/weights.py)
                         │
                         ▼
   [ Ranking, Street Observations & Help Spots ]
                         │
                         ▼
      Structured JSON API & React + Vite UI
```

**Core Capabilities:**
- **Data Validation & Cleaning** — Enforces dataset schemas, bounds-checks coordinates, and deduplicates entries.
- **Data Normalization** — Scales disparate metrics (crime counts, lighting quality, distances) to a uniform `0–100` scale.
- **Day & Night Weighting** — Supports `night_mode: true` (`NIGHT_FACTOR_WEIGHTS`), shifting higher weight toward street lighting and emergency access after dark.
- **Plain-English Route Trade-Offs** — Enriches each route with `street_observation` (label, walking duration, nearby verified street condition, verification timestamp, and nearest police/hospital help spot).
- **Live Verification Events** — Moderator status transitions return privacy-safe `verification_event` summaries (e.g., `"New verified lighting issue near bus stand"`) without exposing reporter PII.
- **Place Search & Night-Walk Presets** — Place autocomplete via OpenStreetMap Nominatim.
- **Storage Backends** — Thread-safe in-memory / JSON persistence (`ReportStore`) or PostgreSQL + PostGIS (`PostgresReportStore`).
- **HTTP API & React Frontend** — Serves both the REST API and compiled React + Vite web UI (`/` and `/admin`) from `src/api/server.py`, with constant-time `X-Admin-Key` validation.

---

## Folder Structure

```text
safeguard-safety-engine/
│
├── README.md
├── requirements.txt
├── .env.example                      # Sample environment configuration
│
├── data/
│   ├── raw/                          # Input datasets
│   │   ├── crime.csv
│   │   ├── lighting.csv
│   │   ├── emergency_services.csv
│   │   ├── infrastructure.csv
│   │   └── community_reports.json
│   └── processed/
│
├── frontend/                         # React 19 + Vite 6 + Leaflet web app
│   ├── package.json
│   ├── vite.config.js                # Proxies /api -> :8000, builds into ../web
│   ├── index.html
│   └── src/
│       ├── main.jsx
│       ├── App.jsx                   # Walker companion & /admin router
│       ├── api.js                    # API client + offline compare fallback
│       ├── styles.css                # Calm twilight/daylight CSS tokens
│       ├── useDialogLightDismiss.js  # Native <dialog> modal + backdrop helper
│       └── components/
│           ├── RouteMap.jsx          # Interactive Leaflet route & pin map
│           ├── RouteCard.jsx         # Trade-off card + help spot + share walk
│           ├── ReportModal.jsx       # 1-tap privacy-safe report dialog
│           └── AdminPortal.jsx       # Dedicated /admin moderator queue & map
│
├── web/                              # Compiled Vite production bundle (served at /)
│
├── src/
│   ├── main.py
│   ├── api/
│   │   └── server.py                 # ThreadingHTTPServer, CORS, admin auth, SPA serving
│   ├── config/
│   │   └── weights.py                # FACTOR_WEIGHTS & NIGHT_FACTOR_WEIGHTS
│   ├── models/
│   │   ├── route.py                  # Route model
│   │   ├── route_request.py          # Coordinate, RouteRequest, EvaluatedRoute
│   │   └── community_report.py       # CommunityReport, ReviewStatus, IncidentCategory
│   ├── processing/
│   │   ├── validation.py             # Schema & coordinate checks
│   │   ├── cleaning.py               # Missing values & deduplication
│   │   ├── normalization.py          # Min-Max 0–100 scaling
│   │   ├── route_processing.py       # Haversine distance & 1 km route buffer filter
│   │   └── report_validation.py      # Community report validation & sanitization
│   ├── providers/
│   │   ├── routing_provider.py       # OSRMProvider & MockRoutingProvider
│   │   └── mock_routing_provider.py  # Offline deterministic route alternatives
│   ├── scoring/
│   │   ├── crime_score.py
│   │   ├── lighting_score.py
│   │   ├── emergency_score.py
│   │   ├── infrastructure_score.py
│   │   ├── community_score.py
│   │   └── final_score.py            # Weighted final safety score calculator
│   ├── services/
│   │   ├── safety_engine.py          # Core safety scoring pipeline
│   │   ├── safety_engine_adapter.py  # Routing ↔ SafetyEngine integration bridge
│   │   ├── routing_service.py        # Route fetch (driving/walking), score, rank & annotate
│   │   ├── route_ranking.py          # Fastest, Safest & Balanced ranking
│   │   ├── route_annotations.py      # Street observations, walking time & help spots
│   │   ├── places_service.py         # Landmark search & night-walk presets
│   │   ├── community_service.py      # Submit, classify, review & export reports
│   │   ├── incident_classifier.py    # Lexical NLP classifier (6 categories)
│   │   ├── report_analysis.py        # Duplicate detection & area aggregation
│   │   └── verification_events.py    # Human-readable moderator review event summaries
│   └── storage/
│       ├── report_store.py           # Thread-safe in-memory + JSON persistence store
│       └── postgres_store.py         # PostgreSQL + PostGIS persistence backend
│
├── tests/                            # 20 unit & integration test modules
└── examples/
    ├── sample_route.json
    └── run_member2_demo.py
```

---

## Data Sources

See the [Bengaluru handover](docs/bengaluru-navigation.md) for trip results, the data inventory and startup commands.

The engine expects the following input datasets in `data/raw/`:

| File | Required Fields |
|:---|:---|
| `crime.csv` | `area`, `latitude`, `longitude`, `crime_type`, `crime_count` |
| `lighting.csv` | `area`, `latitude`, `longitude`, `lighting_quality` (0–100 scale) |
| `emergency_services.csv` | `name`, `type` (`police` or `hospital`), `latitude`, `longitude` |
| `infrastructure.csv` | `area`, `latitude`, `longitude`, `road_condition`, `pedestrian_access` |
| `community_reports.json` | Seed community reports — used when no live provider is injected |

---

## Safety Factors & Weighting

The final score is a weighted average of five contextual safety factors configured in `src/config/weights.py`:

| Safety Factor | Default Weight | Night Mode Weight (`night_mode: true`) | Scoring Direction |
|:---|:---:|:---:|:---|
| **Lighting Quality** | **25%** | **35%** | Better lighting → Higher score |
| **Historical Crime** | **25%** | **20%** | Higher crime → Lower score |
| **Emergency Access** | **15%** | **20%** | Closer services → Higher score |
| **Infrastructure** | **15%** | **10%** | Better road & pedestrian quality → Higher score |
| **Community Reports** | **20%** | **15%** | Higher severity & count → Lower score |

Both weight profiles sum to **100%**.

---

## Scoring Methodology

All raw inputs are normalized to a **0–100 factor score**, where **100 = Safest** and **0 = Least Safe**.

### Min-Max Scaling

$$\text{Score} = \text{clamp}\left( \frac{\text{Value} - \text{Min}}{\text{Max} - \text{Min}} \times 100,\; 0,\; 100 \right)$$

Crime and community reports use a neutral baseline of 50. Each factor is
`50 * (1 - min(1, incident density / benchmark))`. Empty inputs score 50.
One severity-1 report on a 2 km route yields a community score of 45.

### Route Length Bias Elimination

Crime and Community metrics are normalized per kilometre to prevent shorter routes from being artificially favoured:

$$\text{route\_km} = \max(\text{route\_length\_km}(\text{coordinates}),\; 0.5)$$

$$\text{crime\_per\_km} = \frac{\text{total\_crime\_count}}{\text{route\_km}}$$

Benchmarks used for normalization:
- **Max Crime Benchmark**: `10.0 crimes/km`
- **Max Community Severity Benchmark**: `5.0 severity/km`

### Missing Data Policy

The route API omits missing factor scores. Where observations exist, it redistributes weight among the observed factors. An unsupported route returns a null safety score.

### Frontend Route Recommendations & Coverage Policy

Both route endpoints return `data_coverage` on each route. A route is eligible when at least half its length lies within 150 m of records from two of lighting, incident history and infrastructure. A safety comparison between alternatives requires at least two eligible walks.

For a sparse route, display its travel time, distance, and `message`. Its `rankings.safest`, `rankings.balanced`, and `rankings.balanced_score` are `null`. If every candidate is sparse, `recommendations.safest_route_id` and `recommendations.balanced_route_id` are also `null`. Render badges from `tags`. The `fastest` recommendation is available for every successful comparison. `street_observation.observation_verified_at` is nullable, including for older verified reports whose review time was never recorded.

### Final Aggregation

$$\text{Final Safety Score} = \sum_{i=1}^{5} \left( \text{Factor Score}_i \times \text{Weight}_i \right)$$

---

## Installation & Setup

### Step 1: Create a Virtual Environment

**Windows (PowerShell):**
```powershell
python -m venv .venv
.venv\Scripts\activate
```

**macOS / Linux:**
```bash
python3 -m venv .venv
source .venv/bin/activate
```

### Step 2: Install Python Dependencies

```bash
pip install -r requirements.txt
```

To use PostgreSQL, enable the PostGIS extension in your application database, set `SAFEGUARD_REPORT_STORE=postgres`, and provide `SAFEGUARD_DB_DSN`. The store creates its table and indexes at startup. Its database role needs schema creation and table alteration privileges for setup and upgrades.

### Step 3: Configure Environment Variables

Copy the example environment file:
```powershell
Copy-Item .env.example .env
```

Generate a secure key and set it in `.env`:
```powershell
.venv\Scripts\python.exe -c "import secrets; print(secrets.token_hex(32))"
```

Key environment variables:

| Variable | Default | Purpose |
|:---|:---|:---|
| `SAFEGUARD_ADMIN_KEY` | *(unset)* | Required `X-Admin-Key` for `/api/admin/check` and `/api/reports/{id}/review` |
| `SAFEGUARD_ALLOW_INSECURE_ADMIN` | `0` | Set `1` for local dev without an admin key (never use in production) |
| `SAFEGUARD_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowlisted CORS origins |
| `SAFEGUARD_REPORT_STORE` | `memory` | `memory` for `ReportStore` or `postgres` for `PostgresReportStore` |
| `SAFEGUARD_DB_DSN` | *(unset)* | PostgreSQL DSN when `SAFEGUARD_REPORT_STORE=postgres` |
| `SAFEGUARD_MOCK_ROUTING` | `0` | Set `1` to use offline `MockRoutingProvider` instead of OSRM |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | OSRM driving endpoint |
| `OSRM_WALKING_BASE_URL` | `https://routing.openstreetmap.de/routed-foot` | OSRM walking/foot endpoint |

> ⚠️ **Never commit `.env` to git.** Only `.env.example` (with a blank key) is tracked.

---

## Running the App & Server

### Option A: Single-Command Production Run (Backend + Built Frontend)

The compiled React + Vite app is in `web/` and served automatically by the Python server:

```powershell
.venv\Scripts\python.exe src/api/server.py
```

- **Walker Night Companion**: `http://127.0.0.1:8000/`
- **Moderator Admin Portal**: `http://127.0.0.1:8000/admin`

*(Use `.venv\Scripts\python.exe` so `python-dotenv` automatically loads `.env`.)*

### Option B: Frontend Development Mode (Hot Reload)

In terminal 1, start the API server:
```powershell
.venv\Scripts\python.exe src/api/server.py
```

In terminal 2, install frontend packages (first time) and launch Vite:
```powershell
cd frontend
npm install
npm run dev
```

- **Vite Dev Server**: `http://localhost:5173/` (proxies `/api/*` to `http://127.0.0.1:8000`)
- **Rebuild `web/` bundle**: `npm --prefix frontend run build`

---

### Deploy on Vercel and Render

The [SafeGuard frontend](https://safe-guard-safety-engine.vercel.app/) runs on Vercel. The browser calls the Python API on Render directly.

| Setting | Render web service | Vercel frontend |
| --- | --- | --- |
| Root directory | Leave blank (repository root) | `frontend` |
| Runtime or framework | Python | Vite |
| Build command | `pip install -r requirements.txt` | `npm run build` |
| Start command | `python -m src.api.server` | — |
| Health check path or output directory | `/api/health` | `dist` |

1. On Render, add `https://safe-guard-safety-engine.vercel.app` to `SAFEGUARD_CORS_ORIGINS`. Preserve any existing origins in the comma-separated list. Deploy the service and open `/api/health` on its public URL to confirm it returns JSON.
2. In Vercel's **Production** environment, set `VITE_API_BASE` to the public HTTPS URL copied from your Render service. Redeploy the frontend after changing this variable because Vite embeds it during the build.
3. Open the frontend with the browser's Network panel open and reload. Select the request ending in `/api/places/presets`. Its hostname should match the Render service and its response should contain JSON.

If the presets request goes to Vercel and returns HTML with status 200, the frontend is receiving its own homepage. Check the production value of `VITE_API_BASE` and rebuild. If the request goes to Render but the browser reports a CORS error, check that the Render allowlist contains the exact frontend origin, including `https://` and without a trailing slash.

## Frontend (Walker Map & Moderator Portal)

- **Walker View (`/`)**:
  - **Night Priority** & **Safer for Night / Fastest** route controls
  - **Place Autocomplete & 1-Tap Demo Walks** (no raw coordinates required)
  - **Trade-off Route Cards** showing walking time, street condition, verification timestamp, nearest police/hospital help spot, expandable `"Why this path?"` factor bars, and 1-tap **"Share walk"**
  - **1-Tap Spot Reporting** (`+ Report Spot`) with visual category tiles, map pin picker or GPS, and strict privacy
- **Moderator Portal (`/admin`)**:
  - Protected by `X-Admin-Key` (or dev bypass when `SAFEGUARD_ALLOW_INSECURE_ADMIN=1`)
  - Summary counters (`Pending`, `Verified`, `Duplicates / Dismissed`, `Past 24 Hours`)
  - Status tabs, category/text filters, interactive Leaflet preview, and 1-click **Verify / Duplicate / Dismiss / Re-open** actions that trigger `verification_event` highlights back on the walker cards

---

## API Reference

### Web & Health Endpoints

| Method | Endpoint | Description |
|:---:|:---|:---|
| `GET` | `/` | Walker Night Companion UI (`web/index.html`) |
| `GET` | `/admin` | Moderator Portal UI (`web/index.html`) |
| `GET` | `/api/health` | System health & provider status (alias: `/health`) |

### Routing & Places Endpoints

| Method | Endpoint | Description |
|:---:|:---|:---|
| `POST` | `/api/routes/calculate` | Fetch OSRM routes (supports `profile`: `driving`/`walking`/`foot`, `night_mode: true/false`), score, rank & annotate |
| `POST` | `/api/routes/compare` | Compare and rank pre-computed or custom routes (supports `night_mode: true/false`) |
| `GET` | `/api/places/search?q=...` | Search curated campus/city landmarks (plus optional Nominatim lookup) |
| `GET` | `/api/places/presets` | Available night-walk presets |

### Community Report & Moderation Endpoints

| Method | Endpoint | Description |
|:---:|:---|:---|
| `POST` | `/api/reports` | Submit a community incident report with AI classification |
| `GET` | `/api/reports` | List public reports with spatial/status/category/time filters |
| `GET` | `/api/reports/summary` | Aggregate stats, category counts, verified breakdown |
| `GET` | `/api/reports/{id}` | Individual public report details |
| `GET` | `/api/admin/check` | Verify `X-Admin-Key` access for `/admin` portal |
| `POST / PATCH` | `/api/reports/{id}/review` | Moderator review workflow — returns `report` + `verification_event` (`X-Admin-Key` required) |

### Admin Review Example

```bash
curl -X PATCH http://127.0.0.1:8000/api/reports/{id}/review \
  -H "Content-Type: application/json" \
  -H "X-Admin-Key: your-key-here" \
  -d '{"status": "verified"}'
```

---

## Running Tests

```powershell
.venv\Scripts\python.exe -m pytest -v
```

Latest verified run: **171 passed, 1 skipped** across the 20 test modules in `tests/`.

The skipped PostgreSQL lifecycle test (`tests/test_postgres_store.py`) runs when `SAFEGUARD_TEST_POSTGIS_DSN` points to a test database with PostGIS enabled and permission to create a temporary schema.

---

## Example Input & Output

### Input (`examples/sample_route.json`)

```json
{
  "route_id": "route_101",
  "distance_km": 4.2,
  "duration_minutes": 18,
  "coordinates": [
    { "latitude": 12.9716, "longitude": 77.5946 },
    { "latitude": 12.9730, "longitude": 77.5960 },
    { "latitude": 12.9750, "longitude": 77.5980 },
    { "latitude": 12.9780, "longitude": 77.6010 },
    { "latitude": 12.9820, "longitude": 77.6050 },
    { "latitude": 12.9850, "longitude": 77.6100 }
  ]
}
```

### Engine Output (`SafetyEngine.analyze_route`)

```json
{
  "route_id": "route_101",
  "safety_score": 46.57,
  "breakdown": {
    "lighting": 73.33,
    "crime": 0.0,
    "emergency_access": 100.0,
    "infrastructure": 80.83,
    "community": 5.57
  },
  "weights": {
    "lighting": 0.25,
    "crime": 0.25,
    "emergency_access": 0.15,
    "infrastructure": 0.15,
    "community": 0.2
  },
  "night_mode": false,
  "data_availability": {
    "lighting": true,
    "crime": true,
    "emergency_access": true,
    "infrastructure": true,
    "community": true
  },
  "data_quality": "sufficient_data",
  "status": "success",
  "message": "Safety score calculated contextually based on available route safety parameters."
}
```

---

## Integration Guide

### Using the Safety Engine Programmatically

```python
from src.services.safety_engine import SafetyEngine
from src.models.route import Route

engine = SafetyEngine()
engine.load_data()

route_data = Route(
    route_id="route_001",
    distance_km=3.5,
    duration_minutes=14,
    coordinates=[
        {"latitude": 12.9716, "longitude": 77.5946},
        {"latitude": 12.9750, "longitude": 77.5980}
    ]
)

result = engine.analyze_route(route_data, night_mode=True)
print(result["safety_score"])
```

### Submitting & Verifying Community Reports

Verified community reports are picked up automatically on the next `analyze_route()` call — no server restart required.

```python
from src.services.community_service import CommunityReportService

report_svc = CommunityReportService()

# Submit a report
report, meta = report_svc.submit_report({
    "description": "Broken streetlight near junction",
    "category": "poor_lighting",
    "latitude": 12.9716,
    "longitude": 77.5946,
    "severity": 3
})

# Verify the report — returns (public_report_dict, VerificationEvent)
updated_report, event = report_svc.update_review_status(report.report_id, "verified")
print(event.summary)  # e.g., "New verified lighting issue near junction"
```

### AI Incident Classification

The engine includes a lightweight NLP classifier (`src/services/incident_classifier.py`) that auto-categorizes submitted reports into 6 safety categories:

| Category | Description |
|:---|:---|
| `poor_lighting` | Broken lamps, dark alleys, unlit zones |
| `road_hazard` | Potholes, road damage, debris, oil spills |
| `harassment` | Verbal abuse, stalking, intimidation |
| `suspicious_activity` | Loitering, prowling, casing properties |
| `infrastructure_problem` | Open manholes, waterlogging, broken sidewalks |
| `other` | Ambiguous reports flagged for human review |

### Duplicate Detection

Incoming reports are automatically screened for duplicates using:
- **Spatial proximity**: Haversine distance < 200 m
- **Time window**: Submission within 12 hours of an existing report
- **Text similarity**: Jaccard overlap ≥ 0.35

---

*SafeGuard is designed to complement human judgement, not replace it. All safety scores are contextual signals and should be interpreted alongside local knowledge and common sense.*
