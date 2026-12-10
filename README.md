# Fuel route planner

A Django REST Framework API for planning road trips within the United States. It returns a driving route, cost-effective refueling stops, estimated purchases in USD, and a link to the saved map.

[Challenge brief](HOMEWORK.md) · [Quick start](#quick-start) · [Contributing](#contributing)

## Quick start

Use Docker with Compose to run the API with PostgreSQL and Redis.

1. Copy [`.env.example`](.env.example) to `.env`, or edit your existing `.env`, and set `ORS_API_KEY` to a free [HeiGIT API key](https://api.heigit.org/).
2. Put the assessment CSV at `data/fuel-prices-for-be-assessment.csv`, or set `FUEL_PRICE_CSV` in `.env` to its location. The coordinate and boundary files are included.
3. Start the stack from the repository root:

   ```sh
   docker compose up --build -d
   ```

Compose runs migrations and imports the station catalog before starting the API. Verify that it responds:

```sh
curl -fsS http://localhost:8000/healthz
```

Expect `{"status":"ok"}`. If startup fails, run `docker compose ps -a` and `docker compose logs bootstrap`. A successful bootstrap exits with status 0. Use `FUEL_COORDINATE_CSV` to select a different coordinate file or `API_PORT` to change the host port.

Compose reads the root `.env` and passes each service the variables it needs. Only the API receives `ORS_API_KEY`.

## Try the API

Try a request in [Swagger UI](http://localhost:8000/api/v1/docs/), use the [OpenAPI schema](http://localhost:8000/api/v1/schema/), or run the example below.

```sh
curl -fsS http://localhost:8000/api/v1/route-plans \
  -H 'Content-Type: application/json' \
  -d '{"start":{"address":"Atlanta, GA"},"finish":{"latitude":35.0844,"longitude":-106.6504}}'
```

Each trip location accepts either an address or a latitude/longitude pair. A successful request returns **201 Created**, route GeoJSON, stop details, gallons to buy, and total estimated spend. Open `map_url` in a browser to see the saved plan.

## Coverage and limits

- The vehicle starts with 50 US gallons, gets 10 mpg, and can travel up to 500 miles per tank. The total covers purchases during the trip. Arrival can be at zero reserve.
- Origin, destination, and the route must stay within the US. The bundled data locates **2,035 stations**. Another **4,591 US stations** were excluded because coordinates could not be matched. Prices are observations from the supplied CSV, and detours are estimates. If the available stops cannot cover the trip, the API returns `422 NO_FEASIBLE_FUEL_PLAN`.
- A request with a cold cache uses one routing call, plus one geocoding call per address, for a maximum of **three calls**. Cached requests may need zero.
- Planning is limited to **10 requests per minute per IP** by default. HTTP 429 includes `Retry-After`. Set `DRF_ROUTE_PLAN_RATE` to change the limit. `DRF_NUM_PROXIES` defaults to 0. Set it only for a trusted proxy chain that sanitizes forwarding headers.

## Architecture

```text
.
├── core/                  # Django settings, API docs, root URLs, and WSGI
├── fuel_stations/         # Catalog models, validation, and management commands
│   └── services/          # Price import and coordinate matching
├── trip_planning/         # Versioned REST API and saved maps
│   ├── services/          # Provider integration, planning, and optimization
│   ├── serializers.py
│   └── urls.py
├── data/                  # Import inputs and offline US boundary
├── deploy/                # Optional deployment helpers
├── tests/
├── .vscode/
├── compose.yaml
├── Dockerfile
├── manage.py
├── pyproject.toml
├── requirements.txt
├── uv.lock
└── HOMEWORK.md
```

### Data files

Git and Docker exclude the original price CSV. The bootstrap service mounts it read-only for import. The image includes the coordinate and boundary files.

| File | Purpose |
| --- | --- |
| `data/fuel-prices-for-be-assessment.csv` | Original price observations. |
| `data/station-coordinates.csv` | Coordinates matched by OPIS station ID. Contains no prices. |
| `data/us-boundary.geojson.gz` | Offline boundary used for cross-border validation. |

<details>
<summary>Import rules, optimization, and data regeneration</summary>

The importer filters to the 50 states and DC, removes exact duplicates, and keeps the lowest valid observed price for each confirmed station. The assessment import excluded 620 Canadian rows and 26 exact copies. The replacement is transactional, so a failed import preserves the previous catalog. For the Compose import summary, use `docker compose logs bootstrap`. Local import logs are written to `logs/fuel-import.log`.

The planner projects nearby stations onto the provider's route, then minimizes fuel purchase costs under tank-capacity and range constraints. It processes fuel in 0.1-gallon increments and rechecks the chosen plan against unrounded estimated distances. The default station corridor is three miles. Actual road access and current station prices can differ from the estimates.

Coordinates come from [All the Places](https://github.com/alltheplaces/alltheplaces) (CC0). Download the chain exports listed in the [coordinate matcher](fuel_stations/services/coordinates.py) using the [dataset API](https://github.com/alltheplaces/alltheplaces/blob/master/API.md). The boundary comes from the [2025 Census TIGER/Line state archive](https://www2.census.gov/geo/tiger/TIGER2025/STATE/tl_2025_us_state.zip). Regenerate either artifact from the repository root:

```sh
uv run python manage.py prepare_station_coordinates data/fuel-prices-for-be-assessment.csv data/station-coordinates.csv /path/to/exports/*.geojson
uv run python manage.py prepare_us_boundary /path/to/tl_2025_us_state.zip data/us-boundary.geojson.gz
```

</details>

## Local development

Use Python 3.12 or later and [uv](https://docs.astral.sh/uv/). Django loads the root `.env` via `python-dotenv`. Existing environment variables take precedence. SQLite and the in-memory cache are the defaults. Replace the CSV argument below if the file is stored elsewhere.

```sh
uv sync --locked
uv run python manage.py migrate
uv run python manage.py import_fuel_prices data/fuel-prices-for-be-assessment.csv
uv run python manage.py runserver
```

For breakpoints, choose **Django: Runner Integrated** in VS Code. It applies pending migrations before starting the API at `http://localhost:8001`. Import the catalog separately to test routes with fuel stops. Use **Python: pytest** to debug the test suite.

## Contributing

- For a bug report, include the endpoint, a sanitized request, and the expected and actual behavior.
- For a pull request, describe what changed and how to verify it. Add a regression test for behavior changes. When changing the API contract, update the OpenAPI annotations and relevant collection examples.
- Keep credentials, personal addresses, and original assessment files out of issues, fixtures, and commits.

Run the checks before opening a pull request. The suite runs with pytest and uses pytest-django for database and settings fixtures. You can run it without the assessment CSV or a HeiGIT key.

```sh
uv run ruff check .
uv run ruff format --check .
uv run python -m pytest --cov --cov-report=term-missing
uv run python manage.py makemigrations --check --dry-run
uv run python manage.py spectacular --api-version v1 --validate --fail-on-warn --file /tmp/spotter-openapi.yaml
docker compose config --quiet
```

Runtime libraries go in `[project].dependencies`. Local tools such as Ruff, pytest, pytest-django, pytest-cov, coverage, and python-dotenv go in `[dependency-groups].dev`. The local `uv sync` installs both groups. Docker installs only the hashed runtime export via pip.

Update `uv.lock` after changing dependencies and regenerate `requirements.txt` from the runtime group.

```sh
uv lock
uv export --locked --no-dev --no-emit-project --format requirements.txt --output-file requirements.txt --quiet
```
