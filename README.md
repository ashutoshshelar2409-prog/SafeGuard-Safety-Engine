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
- **Place Search & Night-Walk Presets** — Autocomplete across curated Bengaluru, Pune, and Mumbai landmarks plus optional OpenStreetMap Nominatim lookup.
- **Storage Backends** — Persistent local SQLite default (`SqliteReportStore`, `data/reports.db`), thread-safe in-memory / JSON (`ReportStore`), or optional PostgreSQL + PostGIS (`PostgresReportStore`).
- **Continuous Updates & Real-Time Events** — Periodic OpenStreetMap Overpass refresh via `APScheduler` with validation, deduplication, atomic writes, and live Server-Sent Events (`GET /api/events`).
- **Route Segmentation & Custom Weights** — ~300 m sub-segment safety scoring (`weakest_segment`), 3–5 deduplicated route alternatives, light-density weighting fused with verified darkness reports, 15-day report recency decay with "Still an issue / Fixed" voting, and optional user-configurable safety factor weights.
- **Hybrid ML NLP Triage** — Explainable lexical rules paired with a trained `FeatureUnion` TF-IDF + LogisticRegression classifier (`POST /api/reports/classify`) with human moderator review required for verification.
- **HTTP API & React Frontend** — FastAPI + Uvicorn modular monolith serving REST/SSE APIs and the compiled React 19 + Vite 6 web UI (`/` and `/admin`, Black & White light/dark theme, mobile draggable bottom sheet), with constant-time `X-Admin-Key` validation and Clerk authentication.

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
│       ├── api.js                    # API client (AbortController, resolveApiUrl, classify)
│       ├── safetyColors.js           # Shared 0–100 theme-aware safety colour scale
│       ├── styles.css                # Monochrome Black & White light/dark design tokens
│       ├── useDialogLightDismiss.js  # Native <dialog> modal + backdrop helper
│       └── components/
│           ├── RouteMap.jsx          # Interactive Leaflet route, segment & vote popups
│           ├── RouteCard.jsx         # Trade-off card, SegmentBar, help spot & share walk
│           ├── SegmentBar.jsx        # Proportional ~300 m safety timeline bar
│           ├── ReportModal.jsx       # 6-category report dialog, photo upload & AI chip
│           ├── AuthButton.jsx        # Clerk sign-in / avatar button (@clerk/react)
│           ├── UserLocation.jsx      # Live GPS detection & recenter control
│           └── AdminPortal.jsx       # Dedicated /admin moderator queue, clusters & map
│
├── web/                              # Compiled Vite production bundle (served at /)
│
├── src/
│   ├── main.py
│   ├── api/
│   │   ├── app.py                    # FastAPI factory, lifespan, CORS, GZip, SPA serving
│   │   ├── auth.py                   # ApiError & constant-time X-Admin-Key check
│   │   ├── routes_routing.py         # /health, /places/*, /routes/calculate, /routes/compare
│   │   ├── routes_reports.py         # /admin/*, /reports/*, /reports/classify, /vote, /uploads
│   │   ├── routes_events.py          # /events Server-Sent Events stream
│   │   └── server.py                 # Uvicorn entrypoint (PORT / HOST)
│   ├── config/
│   │   └── weights.py                # FACTOR_WEIGHTS & NIGHT_FACTOR_WEIGHTS
│   ├── models/
│   │   ├── route.py                  # Route model
│   │   ├── route_request.py          # Coordinate, RouteRequest, EvaluatedRoute
│   │   └── community_report.py       # CommunityReport, ReviewStatus, IncidentCategory
│   ├── processing/
│   │   ├── validation.py             # Schema & coordinate checks
│   │   ├── cleaning.py               # Missing values & deduplication
│   │   ├── dataset_updater.py        # Automated Overpass cleaning, dedup & freshness metadata
│   │   ├── normalization.py          # Min-Max 0–100 scaling
│   │   ├── route_processing.py       # Haversine, 1 km buffer & ~300 m route segmentation
│   │   └── report_validation.py      # Community report validation & sanitization
│   ├── providers/
│   │   ├── routing_provider.py       # OSRMProvider (detour alternatives) & MockRoutingProvider
│   │   ├── overpass_provider.py      # OpenStreetMap Overpass lighting/emergency/infra fetcher
│   │   └── mock_routing_provider.py  # Offline deterministic route alternatives
│   ├── scoring/
│   │   ├── crime_score.py
│   │   ├── lighting_score.py         # Mean quality + per-100 m density + darkness report fusion
│   │   ├── emergency_score.py
│   │   ├── infrastructure_score.py
│   │   ├── community_score.py        # 7.5-day half-life, 15-day expiry & Fixed-vote resolution
│   │   └── final_score.py            # Weighted final safety score calculator
│   ├── services/
│   │   ├── safety_engine.py          # Core safety scoring + segment analysis pipeline
│   │   ├── safety_engine_adapter.py  # Routing ↔ SafetyEngine integration bridge
│   │   ├── routing_service.py        # Route fetch (cached), score, rank, freshness & confidence
│   │   ├── route_ranking.py          # Fastest, Safest & Balanced ranking
│   │   ├── route_annotations.py      # Street observations, walking time & help spots
│   │   ├── places_service.py         # Curated landmarks + fast Photon / Nominatim fallback
│   │   ├── community_service.py      # Submit, classify, magic-byte photo upload, vote & review
│   │   ├── incident_classifier.py    # Lexical NLP classifier (6 categories)
│   │   ├── ml_incident_classifier.py # Hybrid TF-IDF + LogisticRegression classifier
│   │   ├── report_analysis.py        # Duplicate detection, clustering & area aggregation
│   │   ├── event_bus.py              # Thread-safe pub/sub for SSE /api/events
│   │   ├── scheduler_service.py      # APScheduler background dataset refresh
│   │   └── verification_events.py    # Human-readable moderator review event summaries
│   ├── storage/
│   │   ├── sqlite_report_store.py    # Persistent SQLite store (default data/reports.db)
│   │   ├── report_store.py           # Thread-safe in-memory + JSON persistence store
│   │   └── postgres_store.py         # Optional PostgreSQL + PostGIS persistence backend
│   └── utils/
│       └── logging_config.py         # Rotating file logger (logs/safeguard.log)
│
├── tests/                            # 25 unit & integration test modules
└── examples/
    ├── sample_route.json
    └── run_member2_demo.py
```

---

## Data Sources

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

Missing or unavailable factors default to a **neutral 50.0** (not 100.0), avoiding false implications of safety where data is absent.

### Frontend Route Recommendations & Coverage Policy

Both route endpoints return `data_coverage` on each route. Safety and balanced ranking require a record within 1 km of the route in at least two of the `lighting`, `crime`, and `infrastructure` datasets.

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
| `SAFEGUARD_ADMIN_KEY` | *(unset)* | Required `X-Admin-Key` for `/api/admin/*`, `/api/reports/{id}/review`, and `/api/uploads/{filename}` |
| `SAFEGUARD_ALLOW_INSECURE_ADMIN` | `0` | Set `1` for local dev without an admin key (never use in production) |
| `SAFEGUARD_CORS_ORIGINS` | `http://localhost:5173,http://127.0.0.1:5173` | Comma-separated allowlisted CORS origins |
| `SAFEGUARD_REPORT_STORE` | `sqlite` | `sqlite` (`SqliteReportStore`), `memory` (`ReportStore`), or `postgres` (`PostgresReportStore`) |
| `SAFEGUARD_DB_PATH` | `data/reports.db` | SQLite database file path when `SAFEGUARD_REPORT_STORE=sqlite` |
| `SAFEGUARD_DB_DSN` | *(unset)* | PostgreSQL DSN when `SAFEGUARD_REPORT_STORE=postgres` |
| `SAFEGUARD_UPLOADS_DIR` | `data/uploads` | Directory for validated report evidence photos |
| `SAFEGUARD_UPDATE_INTERVAL_MINUTES` | `60` | Background Overpass refresh interval (`APScheduler`) |
| `SAFEGUARD_DISABLE_SCHEDULER` | `0` | Set `1` to disable background scheduled refreshes |
| `SAFEGUARD_LOG_FILE` | `logs/safeguard.log` | Rotating application log path |
| `SAFEGUARD_MOCK_ROUTING` | `0` | Set `1` to use offline `MockRoutingProvider` instead of OSRM |
| `OSRM_BASE_URL` | `https://router.project-osrm.org` | OSRM driving endpoint |
| `OSRM_WALKING_BASE_URL` | `https://routing.openstreetmap.de/routed-foot` | OSRM walking/foot endpoint |
| `VITE_API_BASE` | *(frontend `.env`)* | Backend base URL embedded by Vite in production builds |
| `VITE_CLERK_PUBLISHABLE_KEY` | *(frontend `.env`)* | Clerk publishable key embedded by Vite (optional) |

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
| Start command | `uvicorn src.api.server:app --host 0.0.0.0 --port $PORT` | — |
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
| `POST` | `/api/routes/calculate` | Fetch 3–5 OSRM routes (`profile`, `night_mode`, optional `weights`), score, segment, rank & annotate |
| `POST` | `/api/routes/compare` | Compare and rank pre-computed or custom routes (`night_mode`, optional `weights`) |
| `GET` | `/api/places/search?q=...` | Search curated landmarks with Photon autocomplete and Nominatim fallback |
| `GET` | `/api/places/presets` | Curated night-walk demo journeys (Bengaluru, Pune, Mumbai) |
| `GET` | `/api/events` | Server-Sent Events stream for `dataset_updated` and `report_verified` |

### Community Report & Moderation Endpoints

| Method | Endpoint | Description |
|:---:|:---|:---|
| `POST` | `/api/reports` | Submit a community report (optional JPEG/PNG/WebP photo ≤ 1.5 MB validated by MIME & magic bytes) |
| `POST` | `/api/reports/classify` | Hybrid lexical + TF-IDF/LogisticRegression category triage preview |
| `GET` | `/api/reports` | List verified public reports with spatial/category/time filters |
| `GET` | `/api/reports/summary` | Public aggregate stats for verified reports |
| `GET` | `/api/reports/{id}` | Individual verified public report details |
| `POST` | `/api/reports/{id}/vote` | Record a `"still_issue"` or `"fixed"` community vote on a verified report |
| `GET` | `/api/admin/check` | Verify `X-Admin-Key` access for `/admin` portal |
| `GET` | `/api/admin/reports` | Moderator queue with `duplicate_clusters` (`X-Admin-Key` required) |
| `GET` | `/api/admin/reports/summary` | Moderator aggregate stats across all statuses (`X-Admin-Key` required) |
| `POST / PATCH` | `/api/reports/{id}/review` | Moderator review workflow — returns `report` + `verification_event` (`X-Admin-Key` required) |
| `GET` | `/api/uploads/{filename}` | Serve validated evidence photo (`X-Admin-Key` required) |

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

Latest verified run: **198 passed, 1 skipped** (`7 subtests passed`, `1 StarletteDeprecationWarning`) across the 25 test modules in `tests/`.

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

The engine includes both an explainable lexical classifier (`src/services/incident_classifier.py`) and a hybrid ML pipeline (`src/services/ml_incident_classifier.py`, `FeatureUnion` of word 1–2 n-grams + `char_wb` 3–5 n-grams + `LogisticRegression`) trained on `data/reference/incident_nlp_training.csv` (144 labeled examples, 24 per class). Stratified 80/20 hold-out metrics (`115` train / `29` test): **accuracy `0.759`**, **macro-F1 `0.753`**. Low-confidence or disagreeing predictions are flagged for human moderator review. Categories:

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

---

## Safe Journey Guardian (AI-Powered Journey Monitoring)

Safe Journey Guardian extends SafeGuard routes with opt-in live journey monitoring, contextual AI risk scoring, route deviation checks, scheduled check-ins, revocable trusted-contact sharing, and confirmed Emergency SOS.

### 4-Layer Hybrid AI Architecture
1. **Layer 1 (Existing SafeGuard Engine)**: Reuses route `safety_score`, ~300 m segments, emergency proximity, and verified community reports.
2. **Layer 2 (`src/services/journey_risk_service.py`)**: Deterministic `0–100` contextual risk score (`Low` 0–24, `Moderate` 25–49, `High` 50–74, `Critical` 75–100) avoiding double-counting:
   - `base_route_exposure` (`0–50`), `night_segment_delta` (`0–12`), `deviation_delta` (`0–18`), `realtime_report_delta` (`0–10` only for reports verified after journey start), `behavioral_delta` (`0–10` stationary + overdue check-in), `staleness_delta` (`0–5`).
3. **Layer 3 (Optional Gemini Explainer)**: When `GEMINI_API_KEY` is set, sends validated non-PII structured risk JSON only and validates JSON output; falls back deterministically if absent, invalid, or slow.
4. **Layer 4 (`src/services/journey_deviation_service.py`)**: Configurable deviation threshold (`20–500 m`), poor GPS accuracy suppression (`> 100 m`), stationary detection, ETA delay, and destination geofence.

### Journey Database Tables (`SqliteJourneyStore`)
Dedicated tables inside `SAFEGUARD_DB_PATH` (`data/reports.db`): `journeys`, `journey_contacts`, `journey_locations`, `journey_checkins`, `journey_alerts`, and `journey_risk_assessments` with indexes on `journey_id`, timestamps, and `sharing_token_hash`. Raw owner tokens and sharing tokens are never stored — only SHA-256 hashes.

### Journey API Endpoints (`/api/*`)
| Method | Endpoint | Auth | Purpose |
|:---:|:---|:---:|:---|
| `POST` | `/api/journeys` | Consent required | Start journey; returns `owner_token` & `share_path` once |
| `GET` | `/api/journeys/{id}` | `X-Journey-Token` | Active journey state, deviation, check-in, risk, alerts |
| `POST` | `/api/journeys/{id}/location` | `X-Journey-Token` (60/min) | Submit GPS update and evaluate deviation & risk |
| `GET` | `/api/journeys/{id}/risk` | `X-Journey-Token` | Recompute contextual risk assessment |
| `POST` | `/api/journeys/{id}/check-in` | `X-Journey-Token` | Respond `safe`, `need_assistance`, or `sos` |
| `POST` | `/api/journeys/{id}/sos` | `X-Journey-Token` (6/min) | Record confirmed SOS (`confirmed: true`) |
| `POST` | `/api/journeys/{id}/complete` | `X-Journey-Token` | Complete journey, revoke sharing links, prune old GPS fixes |
| `POST` | `/api/journeys/{id}/cancel` | `X-Journey-Token` | Cancel journey and immediately revoke sharing links |
| `POST` | `/api/journeys/{id}/contacts/{contact_id}/revoke` | `X-Journey-Token` | Revoke a specific trusted contact link |
| `POST` | `/api/journeys/{id}/simulate` | `X-Journey-Token` | Hackathon demo scenarios (`is_simulated=true`) |
| `GET` | `/api/shared/journeys/{token}` | Hashed token | Read-only trusted-contact view (checks expiry & revocation) |

### Known Limitations & Honesty Guarantees
- Browser GPS tracking runs only while the browser tab remains open and cannot guarantee background tracking when closed or suspended.
- External SMS/push delivery is not enabled by default; alerts record truthful `delivery_status` (`in_app_only`, `webhook_delivered`, `delivery_failed`, `no_contacts_configured`, or `simulated_not_sent`).
- SafeGuard never contacts police or emergency services automatically; SOS provides a regional `tel:` link (`SAFEGUARD_EMERGENCY_NUMBER`, default `112`).
- Local SQLite data is ephemeral on free hosting tiers without a persistent volume; use a mounted disk or PostgreSQL for multi-instance production.
