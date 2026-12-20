# Vessel Tracking & Anomaly Detection

A runnable starter project: FastAPI REST API + WebSockets, SQLite persistence, simulated vessel telemetry, a Leaflet map dashboard, and deterministic anomaly rules.

## Status / scope honesty

**Implemented in this repository**
- REST health, telemetry ingest, latest vessel positions, and telemetry history endpoints.
- WebSocket push for newly stored telemetry.
- SQLite persistence with basic constraints and indexes.
- Simulator for three demonstration vessels.
- Deterministic speed and heading-change checks.
- Basic Leaflet dashboard and automated tests.
- AIS-ready normalization boundary (`app/ais.py`, `normalize_provider_position`) accepting already-decoded provider fields, including AIS "not available" sentinels (lat 91, lon 181, SOG 102.3, COG 360, heading 511).
- Live AIS adapter for [aisstream.io](https://aisstream.io) (`app/aisstream.py`): server-side WebSocket with permessage-deflate, subscription sent immediately on connect, binary UTF-8 JSON frames, `PositionReport` / `StandardClassBPositionReport` / `ShipStaticData` mapping, exponential backoff with full jitter on reconnect. Default bounding box covers Morgan City / Berwick Bay / Atchafalaya River, Louisiana.

**Not implemented / not verified**
- The aisstream adapter has been tested against sample JSON messages and its handshake/subscription/reconnect loop was exercised against the real endpoint with a dummy key (connection is dropped by the provider, as expected). It has **not** been verified end-to-end with a real API key; provider rate limits, coverage gaps (terrestrial AIS around Morgan City may be sparse), and licensing terms are the operator's responsibility.
- An AIS/NMEA sentence decoder (aisstream delivers decoded JSON, so none is needed for it).
- USGS integration (USGS is not itself a general live vessel AIS source).
- Actual SpatiaLite spatial columns/indexes. The app optionally attempts to load a SpatiaLite extension but remains plain SQLite if it is unavailable. Spatial querying is not currently used.
- AI advisory integration. The configuration flag is reserved; no AI request is made and no AI result can alter rule decisions.
- Production authentication, authorization, TLS termination, rate limiting, audit retention policy, multi-worker WebSocket fanout, and production tile-service configuration.
- End-to-end production operation has not been verified. Run the tests in your environment.

## Requirements

Python 3.11+ recommended (3.12 used in Docker). Internet access is only needed to install dependencies and load Leaflet/OpenStreetMap assets in the browser.

## Run locally

```bash
python -m venv .venv
# macOS/Linux:
source .venv/bin/activate
# Windows PowerShell:
# .venv\Scripts\Activate.ps1

pip install -r requirements.txt
cp .env.example .env  # optional; settings are read from environment variables
uvicorn app.main:app --reload
```

Open:
- Dashboard: http://127.0.0.1:8000/
- API docs: http://127.0.0.1:8000/docs
- Health: http://127.0.0.1:8000/health

The simulator writes three vessels around Morgan City every two seconds by default (motion is time-accelerated 20x so it is visible on the map):
- `SIM-BERWICK` — 8 kn gentle loop, normally `OK`.
- `SIM-CREWBOAT` — 38 kn, intentionally `ALERT` (speed) on every point.
- `SIM-BARGE` — 6 kn, makes a 90° turn every 10 ticks, producing a periodic heading-change `ALERT`.

The dashboard centers on Morgan City, LA (29.6993, -91.2068) at zoom 11, labels every vessel with its name, colors `ALERT` vessels red, and lists recent alerts. It receives updates over `/ws`.

## Data sources

Selected with `DATA_SOURCE`:

| Value | Behavior |
|---|---|
| `simulator` (default) | Three demo vessels. |
| `aisstream` | Live aisstream.io feed. Only starts if `AISSTREAM_API_KEY` is also set; otherwise a warning is logged and no feed runs (no fake data is substituted). |
| `none` | No background feed; only `POST /api/telemetry`. |

### Live mode (aisstream.io)

```bash
export AISSTREAM_API_KEY='<your key from aisstream.io>'   # never commit it
DATA_SOURCE=aisstream uvicorn app.main:app --host 127.0.0.1 --port 8000
```

Docker:
```bash
docker build -t vessel-tracker .
docker run --rm -p 8000:8000 -e DATA_SOURCE=aisstream -e AISSTREAM_API_KEY vessel-tracker
```

Adapter details:
- URL `wss://stream.aisstream.io/v0/stream`, `compression="deflate"` (python `websockets` >= 13).
- Subscription (sent within the provider's 3-second window): `{"APIKey": <env>, "BoundingBoxes": <AIS_BBOX>, "FilterMessageTypes": ["PositionReport","StandardClassBPositionReport","ShipStaticData"]}`.
- `AIS_BBOX` accepts `lat1,lon1,lat2,lon2` (opposite corners; `;` separates several boxes) or aisstream JSON (`[[[29.80,-91.35],[29.60,-91.05]]]`). Default is the Morgan City box.
- Mapping: `MetaData.MMSI` -> `vessel_id = "AIS-<mmsi>"`, `MetaData.ShipName` -> `name`, `Latitude`/`Longitude`, `Sog` -> `speed_knots`, `TrueHeading` -> `heading_deg` (511 = unavailable, falls back to `Cog`; COG 360 = unavailable), `MetaData.time_utc` -> `timestamp`, `source = "ais"`. Messages with `Valid: false` or unavailable positions are skipped. `ShipStaticData` updates the stored ship name only.
- Ingestion uses the same `TelemetryService` as `POST /api/telemetry`, so the same rules, storage, and WebSocket push apply.
- Reconnect: exponential backoff with full jitter (1 s base, 60 s cap), reset once a connection delivers data.
- Outbound proxy: `AISSTREAM_PROXY=auto` (honors `HTTPS_PROXY`), `none`, or an explicit URL.
- The key is never logged, never included in `/health` (only `aisstream_key_configured: true/false`), and is redacted from any error text. `/health` shows adapter status (connected, messages received, positions ingested, last error).
- Note: real AIS COG can jitter at very low speeds; the heading rule is applied as specified (> 45° vs the previous point) and may flag slow/stationary vessels.

## Run tests

```bash
pytest -q
```

Tests use a fresh temporary SQLite database per test (pytest `tmp_path`) and never contact the network. `tests/test_aisstream.py` covers aisstream message mapping using sample `PositionReport`, `StandardClassBPositionReport`, and `ShipStaticData` JSON.

## Project layout

```
app/
  main.py        FastAPI app (REST, /ws, dashboard, feed lifecycle)
  config.py      Environment settings, AIS_BBOX parsing
  db.py          SQLite schema, constraints, indexes, queries
  models.py      Pydantic request/response models
  rules.py       Deterministic speed / heading rules
  service.py     Single ingestion path (rules -> store -> push)
  ws.py          In-process WebSocket fanout
  simulator.py   Three demo vessels
  ais.py         normalize_provider_position
  aisstream.py   aisstream.io live adapter
  static/index.html  Leaflet dashboard
tests/           pytest suite
```

## Configuration

See `.env.example`. The app reads environment variables only; it does not auto-load `.env` (use `set -a; . ./.env; set +a`).

## Example API calls

Health:
```bash
curl http://127.0.0.1:8000/health
```

Submit a telemetry point:
```bash
curl -X POST http://127.0.0.1:8000/api/telemetry \
  -H 'Content-Type: application/json' \
  -d '{
    "vessel_id":"AIS-123456789",
    "latitude":29.6993,
    "longitude":-91.2068,
    "speed_knots":12.4,
    "heading_deg":87.0,
    "source":"ais"
  }'
```

Response includes `status` (`OK`/`ALERT`) and `reasons`. `heading_deg` and `speed_knots` are optional; an optional `name` may be supplied.

Latest vessel positions:
```bash
curl http://127.0.0.1:8000/api/vessels
```

Recent telemetry:
```bash
curl 'http://127.0.0.1:8000/api/telemetry?limit=100'            # 1..1000, newest first
curl 'http://127.0.0.1:8000/api/telemetry?limit=50&vessel_id=SIM-BARGE'
```

WebSocket: connect to `ws://127.0.0.1:8000/ws`; each stored point is pushed as `{"type":"telemetry","data":{...}}`, and ship-name updates as `{"type":"vessel","data":{"vessel_id":...,"name":...}}`.

## Rule semantics

- `speed_knots > 35.0` yields `ALERT`; exactly 35.0 does not.
- If a previous heading exists, shortest circular angular difference `> 45.0°` yields `ALERT`; exactly 45° does not.
- The first point for a vessel has no prior heading to compare. If either the current or the previous point has no heading, the heading rule is skipped.
- Thresholds are configurable via `SPEED_ALERT_KNOTS` and `HEADING_CHANGE_ALERT_DEG` (defaults 35.0 / 45.0).
- Rule engine is authoritative. Any future AI layer must be advisory only; timeout, malformed output, or unavailable AI must result in `REVIEW` without suppressing a rule-generated alert. This starter does not call AI at all.

## AIS integration boundary

A provider adapter should:
1. Decode the provider's supported payload format.
2. Validate source timestamps and position quality.
3. Normalize decoded fields through `normalize_provider_position` in `app/ais.py`.
4. POST the resulting data to `/api/telemetry` or call the same ingestion service internally (`app/aisstream.py` does the latter).

Do not hardcode API keys. Add credentials through environment variables or a secret manager and comply with provider licensing and redistribution terms.

## Database / SpatiaLite

This version uses SQLite and indexes vessel ID and timestamp. The code makes a best-effort attempt to load a SpatiaLite extension if installed, but it does **not** create geometry columns or spatial indexes. For actual spatial querying, install a compatible SpatiaLite extension and add a migration using `AddGeometryColumn` / `CreateSpatialIndex`, or upgrade to PostgreSQL/PostGIS when requirements justify it.

## Operational notes

- Do not expose this demo publicly without authentication, HTTPS, and request throttling.
- In production, validate out-of-order/stale telemetry and consider using a monotonic ingestion sequence rather than arrival order for heading comparisons.
- SQLite is suitable for a small single-process deployment. For multiple workers, WebSocket fanout and concurrent write volume, introduce a shared broker/database.
- The default map uses the public OpenStreetMap tile endpoint; follow its usage policy and configure an appropriate provider for production.
