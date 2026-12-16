# UET Transport Management

DWBI course project (UET Lahore): live bus tracking website + data warehouse + BI dashboards.

## Files
| File | Purpose |
|------|---------|
| `driver.html` | Driver page: login with bus + PIN, sends phone GPS every 5 s |
| `step6_driver_functions.sql` | Secure database functions used by the driver page |
| `index.html` | Student live map (Leaflet + Supabase REST, publishable key only) |
| `uet_routes.csv`, `uet_route_stops*.csv` | Route and stop data from the UET website |
| `geocode_stops.py` | Finds stop coordinates (OpenStreetMap Nominatim + interpolation) |
| `stop_picker.html` | Tool to fix stop positions by hand |
| `make_seed.py`, `seed.sql` | Database seed data |
| `simulator.py` | GPS simulator (sends fake bus positions every 3 s) |

## Setup
1. Create `.env` (not committed) with `SUPABASE_URL` and `SUPABASE_KEY`.
2. Run the simulator: `python simulator.py`
3. Open `index.html` or the Vercel deployment.

Database: Supabase (PostgreSQL) with Row Level Security; the website can only read public tables.


## Step 7 - history
- `step7_history_tables.sql` : stop_events table + trips.passenger_count / is_simulated
- `generate_history.py` : one semester of simulated trips (needs `pip install psycopg2-binary` and DATABASE_URL in .env)

## Step 8 - data warehouse
- `step8_dw_schema.sql` : Kimball star schema in schema `dw` (6 dimensions + 2 fact tables + read-only `powerbi_reader` role)

## Step 9 - ETL pipeline
- `etl.py` : Extract (Postgres OLTP + `uet_routes.csv`), Transform (cleaning, deduplication, SCD2, missing times), Load (incremental watermark via `dw.etl_log`) + Data Quality report
- `run_etl.bat` : Windows Task Scheduler wrapper for nightly ETL runs

## Step 10 & 11 - Power BI & Final Report
- `etl.py --export-csv` : exports `dw` star-schema CSVs to `dw_export/` for Power BI
- `PROJECT_REPORT.md` : full DWBI report, 10-slide presentation outline, and 3-minute live demo script
