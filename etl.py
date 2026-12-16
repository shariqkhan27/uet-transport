"""
Step 9 - ETL Pipeline (Extract -> Transform -> Load -> Data Quality Report)
for the UET Transport Data Warehouse (schema: dw).

Tech stack: Python 3.13 + pandas + psycopg2 (reads DATABASE_URL from .env).

Data Sources Integrated:
  1. Operational PostgreSQL database (schema public):
       routes, route_stops, stops, buses, drivers, trips, stop_events
  2. External CSV file:
       uet_routes.csv (official UET timetable durations & route notes)

Graded Transformation Rules Implemented:
  Rule 1 - Clean stop names: trim whitespace, unify spellings (Markeet->Market,
           Chongi/Chungi->Chungi, Gool/Gol Chakar->Gol Chakar, Pul/Puli->Pul),
           smart Title Case preserving acronyms (UET, LESCO, H/S), and format
           unnamed stops as 'Unnamed Stop (R06-4)'.
  Rule 2 - Merge duplicate physical stops: deduplicate physical stops that appear
           multiple times on the same route (e.g. 'Defence Mor' twice on R03:
           stop_id 37 & 46) or same landmark within 1.5 km ('Abid Market':
           stop_id 116 & 188). Keeps ONE row in dw.dim_stop while preserving
           ALL arrival events in dw.fact_stop_arrival.
  Rule 3 - Compute route metrics: Haversine route_length_km across ordered stop
           coordinates, total_stops, and scheduled_duration_min (integrating
           public.routes with uet_routes.csv).
  Rule 4 - Handle missing times without dropping rows: Route R02A (17 stops +
           morning_start missing) and Route R18 (UET morning arrival missing in
           DB, duration 0:40 recovered from CSV) are linked to dim_time sentinel
           key -1 ('Unknown') and flagged in dim_route.schedule_status.
  Rule 5 - Generate dw.dim_date and dw.dim_time: full semester calendar with
           semester_week, is_holiday, is_exam_week, is_rain_day; 1,440 minutes
           plus -1 ('Unknown') classified into time slots.
  Rule 6 - SCD Type 2 on dw.dim_driver: compares (driver_name, phone) against
           active row (is_current = true); if changed, closes old row
           (valid_to = now(), is_current = false) and inserts a new current row.
  Rule 7 - Compute fact measures: actual_duration_min, delay_at_end_min,
           distance_km, passenger_count, occupancy_pct, is_cancelled,
           is_late (> 5 min), and per-stop delay_min.
  Rule 8 - Incremental fact loading via watermark table dw.etl_log
           (run_id, started_at, finished_at, rows_loaded, last_trip_id).

Usage:
  python etl.py                 # incremental ETL run (safe to re-run any time)
  python etl.py --full-refresh  # truncate dw facts & reload entire history
"""
import argparse
import math
import os
import random
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone

import pandas as pd
import psycopg2
from psycopg2.extras import execute_values

PKT = timezone(timedelta(hours=5))

# Semester calendar rules (matching generate_history.py so flags align 100%)
SEM_START, SEM_END = date(2026, 9, 1), date(2026, 12, 15)
CAL_START, CAL_END = date(2026, 8, 1), date(2026, 12, 31)
HOLIDAYS = {
    date(2026, 9, 11),
    date(2026, 10, 12),
    date(2026, 10, 13),
    date(2026, 11, 9),
}
EXAM_WEEKS = [date(2026, 10, 26), date(2026, 12, 7)]
N_RAIN_DAYS = 10
RAIN_SEED = 42

GENERIC_STOP_NAMES = {"School Stop", "Mosque", "Chungi", "Laal Pul", "Nursery"}
ACRONYMS = {"UET", "LESCO", "H/S", "GT", "DHA", "RA", "SB"}


# =====================================================================
# Helpers
# =====================================================================
def load_database_url(path=".env"):
    url = os.environ.get("DATABASE_URL")
    if not url and os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    if k.strip() == "DATABASE_URL":
                        url = v.strip().strip('"').strip("'")
    if not url:
        sys.exit("Missing DATABASE_URL in .env")
    if url.startswith("postgresql:postgresql://"):
        url = url[len("postgresql:"):]
    return url


def haversine_km(lat1, lon1, lat2, lon2):
    r_lat1, r_lon1, r_lat2, r_lon2 = map(math.radians, (lat1, lon1, lat2, lon2))
    dlat = r_lat2 - r_lat1
    dlon = r_lon2 - r_lon1
    h = math.sin(dlat / 2) ** 2 + math.cos(r_lat1) * math.cos(r_lat2) * math.sin(dlon / 2) ** 2
    return 6371.0 * 2.0 * math.asin(math.sqrt(h))


def parse_hhmm_to_min(val):
    """Parse '06:55', '0:40', or datetime.time into minutes."""
    if val is None or (isinstance(val, float) and math.isnan(val)):
        return None
    if isinstance(val, time):
        return val.hour * 60 + val.minute
    s = str(val).strip()
    if not s or s.lower() == "nan":
        return None
    parts = s.split(":")
    return int(parts[0]) * 60 + int(parts[1])


# =====================================================================
# Transformation Rule 1: Clean Stop Names & Derive Lahore Area
# =====================================================================
def clean_stop_name(raw_name, fallback_code_seq=None):
    """
    Standardize raw stop names:
      - Trim & collapse extra spaces
      - Missing / unnamed -> 'Unnamed Stop (R06-4)'
      - Markeet -> Market, Chongi/Chungi -> Chungi,
        Gool/Gol Chakar -> Gol Chakar, Puli/Pul -> Pul
      - Title Case while keeping acronyms (UET, LESCO, H/S, R. A.)
    """
    s = re.sub(r"\s+", " ", str(raw_name or "").strip())
    if not s:
        tag = (fallback_code_seq or "UNKNOWN").upper()
        return f"Unnamed Stop ({tag})"

    m = re.match(r"^unnamed\s+stop\s*\(([^)]+)\)$", s, flags=re.IGNORECASE)
    if m:
        return f"Unnamed Stop ({m.group(1).strip().upper()})"

    # Unify common transliteration spellings
    s = re.sub(r"\bmarkeet\b", "Market", s, flags=re.IGNORECASE)
    s = re.sub(r"\bchongi\b|\bchungi\b", "Chungi", s, flags=re.IGNORECASE)
    s = re.sub(r"\bgool\s+chakar\b|\bgol\s+chakar\b", "Gol Chakar", s, flags=re.IGNORECASE)
    s = re.sub(r"\bpuli\b|\bpul\b", "Pul", s, flags=re.IGNORECASE)

    # Smart Title Case preserving acronyms, ordinals, and hyphenated words
    def fix_token(tok):
        upper = tok.upper()
        if upper in ACRONYMS:
            return upper
        if re.match(r"^[A-Z]\.$", upper):            # 'R.' or 'A.'
            return upper
        if re.match(r"^\d+(st|nd|rd|th)$", tok, re.IGNORECASE):
            return tok.lower()
        if upper == "QAID-E-AZAM" or upper == "QUAID-E-AZAM":
            return "Quaid-e-Azam"
        if "-" in tok:
            return "-".join(fix_token(p) for p in tok.split("-"))
        if "/" in tok and upper != "H/S":
            return "/".join(fix_token(p) for p in tok.split("/"))
        return tok.capitalize()

    return " ".join(fix_token(w) for w in s.split(" "))


def derive_area(cleaned_name, lat, lon):
    """Derive a clean Lahore locality / corridor for geographical BI grouping."""
    n = cleaned_name.lower()
    if "uet" in n or "shalamar" in n or "darogha" in n or "mughal pura" in n or "baghban" in n or "jallo" in n:
        return "GT Road / UET Corridor"
    if "askari" in n or "defence" in n or "sadar" in n or "girja" in n or "r. a. bazar" in n or "kent" in n or "airport" in n:
        return "Cantt / DHA"
    if "wapda" in n or "johar" in n or "shoukat" in n or "valencia" in n or "punjab society" in n:
        return "Johar Town / Wapda Town"
    if "iqbal" in n or "multan" in n or "awan" in n or "moon market" in n or "kareem" in n or "samanabad" in n:
        return "Iqbal Town / Multan Road"
    if "model town" in n or "green town" in n or "township" in n or "nishtar" in n or "ghazi" in n or "akbar" in n or "fardoos" in n:
        return "Model Town / South Lahore"
    if "shad bagh" in n or "shahdra" in n or "kot abdul malik" in n or "badami" in n:
        return "North Lahore / Shahdara"
    # Fallback by latitude / longitude quadrant relative to central Lahore
    if lat >= 31.575:
        return "North / GT Road Corridor"
    if lon >= 74.375:
        return "East Lahore / Cantt"
    if lat <= 31.500:
        return "South Lahore"
    return "Central Lahore"


# =====================================================================
# EXTRACT: Postgres public schema + uet_routes.csv
# =====================================================================
def extract(url, last_trip_id, csv_path="uet_routes.csv"):
    def query_df(sql, params=None):
        with psycopg2.connect(url, connect_timeout=20) as c, c.cursor() as cur:
            cur.execute(sql, params or ())
            cols = [d[0] for d in cur.description]
            return pd.DataFrame(cur.fetchall(), columns=cols)

    df_routes = query_df(
        "SELECT route_id, route_code, first_stop, last_stop, "
        "morning_start, morning_arrival, afternoon_departure, afternoon_end, notes "
        "FROM public.routes ORDER BY route_id"
    )
    df_stops = query_df(
        "SELECT stop_id, stop_name, lat::float8 AS lat, lon::float8 AS lon, source "
        "FROM public.stops ORDER BY stop_id"
    )
    df_route_stops = query_df(
        "SELECT route_id, stop_seq, stop_id, scheduled_time "
        "FROM public.route_stops ORDER BY route_id, stop_seq"
    )
    df_buses = query_df(
        "SELECT bus_id, bus_number, capacity FROM public.buses ORDER BY bus_id"
    )
    df_drivers = query_df(
        "SELECT driver_id, full_name, phone FROM public.drivers ORDER BY driver_id"
    )

    # Extract finished trips newer than the watermark in 1,500-row chunks
    trip_chunks, cursor_tid = [], last_trip_id
    while True:
        chunk = query_df(
            "SELECT trip_id, route_id, bus_id, driver_id, direction, started_at, ended_at, "
            "status, passenger_count "
            "FROM public.trips "
            "WHERE status IN ('completed', 'cancelled') AND trip_id > %s "
            "ORDER BY trip_id LIMIT 1500",
            (cursor_tid,),
        )
        if chunk.empty:
            break
        cursor_tid = int(chunk["trip_id"].iloc[-1])
        trip_chunks.append(chunk)
    df_trips = (
        pd.concat(trip_chunks, ignore_index=True)
        if trip_chunks
        else pd.DataFrame(columns=[
            "trip_id", "route_id", "bus_id", "driver_id", "direction",
            "started_at", "ended_at", "status", "passenger_count",
        ])
    )
    print(f"  Extracted {len(df_trips):,} trips...", flush=True)

    # Extract stop_events in parallel 4,000-row ID ranges (~170 KB per connection)
    bounds = query_df(
        "SELECT MIN(e.event_id) AS min_id, MAX(e.event_id) AS max_id "
        "FROM public.stop_events e "
        "JOIN public.trips t ON t.trip_id = e.trip_id "
        "WHERE t.status IN ('completed', 'cancelled') AND e.trip_id > %s",
        (last_trip_id,),
    )
    min_id, max_id = bounds.iloc[0]["min_id"], bounds.iloc[0]["max_id"]
    if min_id is not None and not pd.isna(min_id):
        min_id, max_id = int(min_id), int(max_id)
        ranges = [(lo, min(lo + 3999, max_id)) for lo in range(min_id, max_id + 1, 4000)]

        def fetch_range(rg):
            return query_df(
                "SELECT e.event_id, e.trip_id, e.route_id, e.stop_id, e.stop_seq, "
                "EXTRACT(EPOCH FROM e.scheduled_time)::bigint AS sched_epoch, "
                "EXTRACT(EPOCH FROM e.actual_time)::bigint AS act_epoch, "
                "e.boarded, e.alighted "
                "FROM public.stop_events e "
                "JOIN public.trips t ON t.trip_id = e.trip_id "
                "WHERE t.status IN ('completed', 'cancelled') "
                "  AND e.trip_id > %s AND e.event_id BETWEEN %s AND %s "
                "ORDER BY e.event_id",
                (last_trip_id, rg[0], rg[1]),
            )

        with ThreadPoolExecutor(max_workers=4) as ex:
            event_chunks = [c for c in ex.map(fetch_range, ranges) if not c.empty]
        df_events = pd.concat(event_chunks, ignore_index=True)
        df_events["scheduled_time"] = pd.to_datetime(df_events.pop("sched_epoch"), unit="s", utc=True)
        df_events["actual_time"] = pd.to_datetime(df_events.pop("act_epoch"), unit="s", utc=True)
    else:
        df_events = pd.DataFrame(columns=[
            "event_id", "trip_id", "route_id", "stop_id", "stop_seq",
            "scheduled_time", "actual_time", "boarded", "alighted",
        ])
    print(f"  Extracted {len(df_events):,} stop_events...", flush=True)

    # Second source: uet_routes.csv
    df_csv_routes = pd.read_csv(csv_path, encoding="utf-8")
    return {
        "routes": df_routes,
        "stops": df_stops,
        "route_stops": df_route_stops,
        "buses": df_buses,
        "drivers": df_drivers,
        "trips": df_trips,
        "events": df_events,
        "csv_routes": df_csv_routes,
    }


# =====================================================================
# TRANSFORM
# =====================================================================
def transform_stops(df_stops, df_route_stops, df_routes):
    """
    Applies Rule 1 (name cleaning + area derivation) and Rule 2 (merging
    duplicate physical stops such as 'Defence Mor' twice on R03, or 'Abid Market'
    within 1.5 km across routes).
    Returns:
      dim_stop_df      : deduplicated physical stops ready for dw.dim_stop
      oltp_to_canon_id : dict mapping every public.stops.stop_id -> canonical stop_id
      metrics          : dict with cleaned_names_count and merged_stops_count
    """
    route_code_by_id = dict(zip(df_routes["route_id"], df_routes["route_code"]))

    # Map each stop_id to the set of route_codes it serves & a fallback tag like R06-4
    stop_routes = {}
    fallback_tag = {}
    for row in df_route_stops.itertuples(index=False):
        code = route_code_by_id.get(row.route_id, f"R{row.route_id}")
        stop_routes.setdefault(row.stop_id, set()).add(code)
        fallback_tag.setdefault(row.stop_id, f"{code}-{row.stop_seq}")

    df = df_stops.copy()
    df["clean_name"] = [
        clean_stop_name(raw, fallback_tag.get(sid))
        for sid, raw in zip(df["stop_id"], df["stop_name"])
    ]
    cleaned_names_count = int((df["clean_name"] != df["stop_name"].str.strip()).sum())

    # Rank coordinate quality so canonical row prefers fixed > found > estimated
    src_rank = {"fixed": 0, "found": 1, "estimated": 2}
    df["src_rank"] = df["source"].map(lambda s: src_rank.get(s, 3))
    df = df.sort_values(["src_rank", "stop_id"]).reset_index(drop=True)

    # Rule 2: Merge duplicate physical stops
    canonical_rows = []          # list of dicts
    oltp_to_canon_id = {}
    merged_details = []

    for row in df.itertuples(index=False):
        sid = int(row.stop_id)
        cname = row.clean_name
        my_routes = stop_routes.get(sid, set())
        matched_canon = None

        for c in canonical_rows:
            if c["stop_name"] != cname:
                continue
            same_route = bool(my_routes & c["routes"])
            close_landmark = (
                cname not in GENERIC_STOP_NAMES
                and haversine_km(row.lat, row.lon, c["lat"], c["lon"]) <= 1.5
            )
            if same_route or close_landmark:
                matched_canon = c
                break

        if matched_canon is not None:
            oltp_to_canon_id[sid] = matched_canon["stop_id"]
            matched_canon["routes"] |= my_routes
            merged_details.append(f"{cname} (stop_id {sid} -> {matched_canon['stop_id']})")
        else:
            oltp_to_canon_id[sid] = sid
            canonical_rows.append({
                "stop_id": sid,
                "stop_name": cname,
                "area": derive_area(cname, row.lat, row.lon),
                "lat": round(float(row.lat), 6),
                "lon": round(float(row.lon), 6),
                "coord_source": row.source,
                "routes": set(my_routes),
            })

    dim_stop_df = pd.DataFrame(canonical_rows).drop(columns=["routes"]).sort_values("stop_id")
    return dim_stop_df, oltp_to_canon_id, {
        "cleaned_names": cleaned_names_count,
        "merged_stops": len(merged_details),
        "merged_details": merged_details,
    }


def transform_routes(df_routes, df_route_stops, df_stops, df_csv_routes):
    """
    Applies Rule 3 (Haversine route length, stop count, scheduled duration)
    and Rule 4 (integrating uet_routes.csv to recover R18's 40-min duration
    and marking R02A as 'Unknown' without dropping it).
    """
    coords = df_stops.set_index("stop_id")[["lat", "lon"]].to_dict("index")
    csv_dur_map = {}
    for row in df_csv_routes.itertuples(index=False):
        csv_dur_map[str(row.route_code).strip()] = parse_hhmm_to_min(getattr(row, "total_duration", None))

    out = []
    missing_route_schedules = 0
    recovered_from_csv = 0

    for r in df_routes.itertuples(index=False):
        rs = df_route_stops[df_route_stops["route_id"] == r.route_id].sort_values("stop_seq")
        pts = [(coords[sid]["lat"], coords[sid]["lon"]) for sid in rs["stop_id"] if sid in coords]
        length_km = sum(
            haversine_km(pts[i][0], pts[i][1], pts[i + 1][0], pts[i + 1][1])
            for i in range(len(pts) - 1)
        )

        m_start = parse_hhmm_to_min(r.morning_start)
        m_arr = parse_hhmm_to_min(r.morning_arrival)
        csv_dur = csv_dur_map.get(r.route_code)

        if m_start is not None and m_arr is not None and m_arr >= m_start:
            sched_dur = float(m_arr - m_start)
            status = "Known"
        elif csv_dur is not None:
            sched_dur = float(csv_dur)
            status = "Recovered from CSV"
            recovered_from_csv += 1
        else:
            sched_dur = None
            status = "Unknown"
            missing_route_schedules += 1

        out.append({
            "route_id": int(r.route_id),
            "route_code": r.route_code,
            "first_stop": clean_stop_name(r.first_stop),
            "last_stop": clean_stop_name(r.last_stop) if r.last_stop else "UET",
            "total_stops": int(len(rs)),
            "scheduled_duration_min": sched_dur,
            "route_length_km": round(length_km, 2),
            "schedule_status": status,
        })

    return pd.DataFrame(out), {
        "recovered_from_csv": recovered_from_csv,
        "unknown_route_schedules": missing_route_schedules,
    }


def build_dim_date(extra_dates=()):
    """Rule 5a: Generate dw.dim_date with semester_week, holiday, exam & rain flags."""
    rng = random.Random(RAIN_SEED)
    sem_days = [SEM_START + timedelta(d) for d in range((SEM_END - SEM_START).days + 1)]
    school_days = [d for d in sem_days if d.weekday() < 5 and d not in HOLIDAYS]
    rain_days = set(rng.sample(school_days, N_RAIN_DAYS))
    exam_days = {w + timedelta(i) for w in EXAM_WEEKS for i in range(5)}

    all_dates = {CAL_START + timedelta(d) for d in range((CAL_END - CAL_START).days + 1)}
    all_dates |= set(extra_dates)

    rows = []
    for d in sorted(all_dates):
        iso_dow = d.isoweekday()                     # 1 = Monday .. 7 = Sunday
        if SEM_START <= d <= SEM_END:
            sem_week = ((d - SEM_START).days // 7) + 1
        else:
            sem_week = None
        rows.append({
            "date_key": d.year * 10000 + d.month * 100 + d.day,
            "full_date": d,
            "day_name": d.strftime("%A"),
            "day_of_week": iso_dow,
            "is_weekend": iso_dow >= 6,
            "week_of_year": int(d.isocalendar()[1]),
            "month": d.month,
            "month_name": d.strftime("%B"),
            "quarter": (d.month - 1) // 3 + 1,
            "year": d.year,
            "semester_week": sem_week,
            "is_holiday": d in HOLIDAYS,
            "is_exam_week": d in exam_days,
            "is_rain_day": d in rain_days,
        })
    return pd.DataFrame(rows)


def classify_time_slot(h, m):
    mins = h * 60 + m
    if 240 <= mins < 420:        # 04:00 - 06:59 (< 7:00)
        return "Early Morning"
    if 420 <= mins <= 480:       # 07:00 - 08:00
        return "Morning Peak"
    if 480 < mins < 720:         # 08:01 - 11:59
        return "Late Morning"
    if 720 <= mins < 1080:       # 12:00 - 17:59 (includes 16:15 afternoon trips)
        return "Afternoon"
    if 1080 <= mins < 1320:      # 18:00 - 21:59
        return "Evening"
    return "Night"


def build_dim_time():
    """Rule 5b: Generate 1,440 minutes of the day plus -1 ('Unknown') sentinel."""
    rows = [{
        "time_key": -1,
        "full_time": None,
        "hour": -1,
        "minute": -1,
        "time_slot": "Unknown",
    }]
    for h in range(24):
        for m in range(60):
            rows.append({
                "time_key": h * 100 + m,
                "full_time": time(h, m),
                "hour": h,
                "minute": m,
                "time_slot": classify_time_slot(h, m),
            })
    return pd.DataFrame(rows)


# =====================================================================
# LOAD DIMENSIONS (Upsert + SCD Type 2 on dim_driver)
# =====================================================================
def df_to_sql_tuples(df, int_cols=()):
    """Convert DataFrame rows to Python tuples, turning pandas NaN/NaT into SQL NULL (None)."""
    int_idx = {df.columns.get_loc(c) for c in int_cols if c in df.columns}
    rows = []
    for raw in df.itertuples(index=False, name=None):
        row = []
        for idx, val in enumerate(raw):
            if val is None or (isinstance(val, float) and math.isnan(val)) or pd.isna(val):
                row.append(None)
            elif idx in int_idx:
                row.append(int(val))
            elif hasattr(val, "item"):               # numpy scalar -> native Python scalar
                row.append(val.item())
            else:
                row.append(val)
        rows.append(tuple(row))
    return rows


def load_dimensions(cur, dim_date, dim_time, dim_route, dim_stop, df_buses, df_drivers):
    # 1. dim_date
    execute_values(
        cur,
        """
        INSERT INTO dw.dim_date (
            date_key, full_date, day_name, day_of_week, is_weekend, week_of_year,
            month, month_name, quarter, year, semester_week,
            is_holiday, is_exam_week, is_rain_day
        ) VALUES %s
        ON CONFLICT (date_key) DO UPDATE SET
            semester_week = EXCLUDED.semester_week,
            is_holiday    = EXCLUDED.is_holiday,
            is_exam_week  = EXCLUDED.is_exam_week,
            is_rain_day   = EXCLUDED.is_rain_day
        """,
        df_to_sql_tuples(dim_date, int_cols=("semester_week",)),
        page_size=500,
    )

    # 2. dim_time
    execute_values(
        cur,
        """
        INSERT INTO dw.dim_time (time_key, full_time, hour, minute, time_slot)
        VALUES %s
        ON CONFLICT (time_key) DO UPDATE SET
            time_slot = EXCLUDED.time_slot
        """,
        df_to_sql_tuples(dim_time, int_cols=("time_key", "hour", "minute")),
        page_size=500,
    )

    # 3. dim_route
    execute_values(
        cur,
        """
        INSERT INTO dw.dim_route (
            route_id, route_code, first_stop, last_stop, total_stops,
            scheduled_duration_min, route_length_km, schedule_status
        ) VALUES %s
        ON CONFLICT (route_id) DO UPDATE SET
            route_code             = EXCLUDED.route_code,
            first_stop             = EXCLUDED.first_stop,
            last_stop              = EXCLUDED.last_stop,
            total_stops            = EXCLUDED.total_stops,
            scheduled_duration_min = EXCLUDED.scheduled_duration_min,
            route_length_km        = EXCLUDED.route_length_km,
            schedule_status        = EXCLUDED.schedule_status
        """,
        df_to_sql_tuples(dim_route, int_cols=("route_id", "total_stops")),
    )

    # 4. dim_stop (SCD Type 1 overwrite with cleaned names & deduplicated physical stops)
    execute_values(
        cur,
        """
        INSERT INTO dw.dim_stop (stop_id, stop_name, area, lat, lon, coord_source)
        VALUES %s
        ON CONFLICT (stop_id) DO UPDATE SET
            stop_name    = EXCLUDED.stop_name,
            area         = EXCLUDED.area,
            lat          = EXCLUDED.lat,
            lon          = EXCLUDED.lon,
            coord_source = EXCLUDED.coord_source
        """,
        df_to_sql_tuples(dim_stop, int_cols=("stop_id",)),
    )

    # 5. dim_bus
    execute_values(
        cur,
        """
        INSERT INTO dw.dim_bus (bus_id, bus_number, capacity)
        VALUES %s
        ON CONFLICT (bus_id) DO UPDATE SET
            bus_number = EXCLUDED.bus_number,
            capacity   = EXCLUDED.capacity
        """,
        [(int(b.bus_id), b.bus_number, int(b.capacity)) for b in df_buses.itertuples(index=False)],
    )

    # 6. Rule 6 - dim_driver SCD Type 2 (track changes to driver_name or phone)
    cur.execute(
        "SELECT driver_key, driver_id, driver_name, phone "
        "FROM dw.dim_driver WHERE is_current = true"
    )
    current_drivers = {row[1]: (row[0], row[2], row[3]) for row in cur.fetchall()}

    now_ts = datetime.now(PKT)
    epoch_start = datetime(2026, 1, 1, 0, 0, tzinfo=PKT)
    scd2_inserts, scd2_updates = 0, 0

    for d in df_drivers.itertuples(index=False):
        did = int(d.driver_id)
        dname = str(d.full_name or "").strip()
        raw_phone = d.phone
        if raw_phone is None or pd.isna(raw_phone) or str(raw_phone).strip() == "":
            dphone = None
        else:
            dphone = str(raw_phone).strip()

        if did not in current_drivers:
            cur.execute(
                "INSERT INTO dw.dim_driver (driver_id, driver_name, phone, valid_from, valid_to, is_current) "
                "VALUES (%s, %s, %s, %s, NULL, true)",
                (did, dname, dphone, epoch_start),
            )
            scd2_inserts += 1
        else:
            old_key, old_name, old_phone = current_drivers[did]
            if (old_name or "") != dname or (old_phone or None) != dphone:
                # Close old version and insert new current version
                cur.execute(
                    "UPDATE dw.dim_driver SET valid_to = %s, is_current = false WHERE driver_key = %s",
                    (now_ts, old_key),
                )
                cur.execute(
                    "INSERT INTO dw.dim_driver (driver_id, driver_name, phone, valid_from, valid_to, is_current) "
                    "VALUES (%s, %s, %s, %s, NULL, true)",
                    (did, dname, dphone, now_ts),
                )
                scd2_updates += 1

    return {"driver_initial_inserts": scd2_inserts, "driver_scd2_changes": scd2_updates}


# =====================================================================
# TRANSFORM & LOAD FACTS (Incremental via Watermark)
# =====================================================================
def build_and_load_facts(cur, data, oltp_to_canon_stop):
    df_trips = data["trips"]
    df_events = data["events"]
    if df_trips.empty:
        return 0, 0, 0, 0

    # Surrogate key lookup dictionaries from dw dimensions
    cur.execute("SELECT route_id, route_key, scheduled_duration_min, route_length_km FROM dw.dim_route")
    route_lookup = {r[0]: (r[1], r[2], float(r[3])) for r in cur.fetchall()}

    cur.execute("SELECT stop_id, stop_key FROM dw.dim_stop")
    canon_stop_to_key = dict(cur.fetchall())
    stop_key_lookup = {
        oltp_sid: canon_stop_to_key[canon_sid]
        for oltp_sid, canon_sid in oltp_to_canon_stop.items()
        if canon_sid in canon_stop_to_key
    }

    cur.execute("SELECT bus_id, bus_key, capacity FROM dw.dim_bus")
    bus_lookup = {b[0]: (b[1], int(b[2])) for b in cur.fetchall()}

    cur.execute(
        "SELECT driver_id, driver_key, valid_from, valid_to, is_current "
        "FROM dw.dim_driver ORDER BY driver_id, valid_from"
    )
    driver_versions = {}
    for did, dkey, vfrom, vto, is_cur in cur.fetchall():
        driver_versions.setdefault(did, []).append((dkey, vfrom, vto, is_cur))

    def resolve_driver_key(did, ts):
        versions = driver_versions[did]
        for dkey, vfrom, vto, _ in versions:
            if vfrom <= ts and (vto is None or ts < vto):
                return dkey
        return versions[-1][0]

    # Identify which (route_id, stop_seq) and morning_start had official timetable times vs NULL
    official_stop_has_time = {
        (int(r.route_id), int(r.stop_seq)): (r.scheduled_time is not None and not pd.isna(r.scheduled_time))
        for r in data["route_stops"].itertuples(index=False)
    }
    official_route_has_am_start = {
        int(r.route_id): (parse_hhmm_to_min(r.morning_start) is not None)
        for r in data["routes"].itertuples(index=False)
    }
    max_seq_by_route = data["route_stops"].groupby("route_id")["stop_seq"].max().to_dict()

    # Pre-aggregate last event delay & total boarded per trip using pandas
    trip_end_delay = {}
    trip_boarded_sum = {}
    if not df_events.empty:
        ev = df_events.copy()
        ev["delay_min"] = (
            (pd.to_datetime(ev["actual_time"]) - pd.to_datetime(ev["scheduled_time"]))
            .dt.total_seconds() / 60.0
        )
        trip_boarded_sum = ev.groupby("trip_id")["boarded"].sum().to_dict()
        last_ev = ev.groupby("trip_id", sort=False).tail(1)
        trip_end_delay = dict(zip(last_ev["trip_id"], last_ev["delay_min"]))

    trip_dir_map = dict(zip(df_trips["trip_id"], df_trips["direction"]))

    # ---- Build dw.fact_trip rows ----
    unknown_time_links = 0
    fact_trip_rows = []
    for t in df_trips.itertuples(index=False):
        tid = int(t.trip_id)
        rid = int(t.route_id)
        bid = int(t.bus_id)
        did = int(t.driver_id)

        started_pkt = t.started_at.astimezone(PKT)
        d_key = started_pkt.year * 10000 + started_pkt.month * 100 + started_pkt.day

        # Rule 4: If morning route has no official morning_start (R02A), map start_time_key -> -1 ('Unknown')
        if t.direction == "morning" and not official_route_has_am_start.get(rid, True):
            start_t_key = -1
            unknown_time_links += 1
        else:
            start_t_key = started_pkt.hour * 100 + started_pkt.minute

        r_key, sched_dur, dist_km = route_lookup[rid]
        b_key, capacity = bus_lookup[bid]
        drv_key = resolve_driver_key(did, t.started_at)

        is_canc = (t.status == "cancelled")
        act_dur = None
        if t.ended_at is not None and not pd.isna(t.ended_at):
            act_dur = round(max((t.ended_at - t.started_at).total_seconds() / 60.0, 0.0), 2)

        end_delay = None
        if not is_canc and tid in trip_end_delay:
            end_delay = round(float(trip_end_delay[tid]), 2)

        pax = t.passenger_count
        if pax is None or pd.isna(pax):
            pax = trip_boarded_sum.get(tid, 0)
        pax = int(pax)
        occ_pct = round((pax / capacity) * 100.0, 2) if capacity > 0 else 0.0
        is_late = bool(end_delay is not None and end_delay > 5.0)

        fact_trip_rows.append((
            tid, d_key, start_t_key, r_key, b_key, drv_key, t.direction,
            float(sched_dur) if sched_dur is not None else None,
            act_dur, end_delay, dist_km, pax, occ_pct, is_canc, is_late,
        ))

    execute_values(
        cur,
        """
        INSERT INTO dw.fact_trip (
            source_trip_id, date_key, start_time_key, route_key, bus_key, driver_key,
            direction, scheduled_duration_min, actual_duration_min, delay_at_end_min,
            distance_km, passenger_count, occupancy_pct, is_cancelled, is_late
        ) VALUES %s
        ON CONFLICT (source_trip_id) DO UPDATE SET
            actual_duration_min = EXCLUDED.actual_duration_min,
            delay_at_end_min    = EXCLUDED.delay_at_end_min,
            passenger_count     = EXCLUDED.passenger_count,
            occupancy_pct       = EXCLUDED.occupancy_pct,
            is_cancelled        = EXCLUDED.is_cancelled,
            is_late             = EXCLUDED.is_late
        """,
        fact_trip_rows,
        page_size=1000,
    )

    # ---- Build dw.fact_stop_arrival rows ----
    trip_bus_map = dict(zip(df_trips["trip_id"], df_trips["bus_id"]))
    fact_arr_rows = []
    for e in df_events.itertuples(index=False):
        eid = int(e.event_id)
        tid = int(e.trip_id)
        rid = int(e.route_id)
        seq = int(e.stop_seq)
        direction = trip_dir_map[tid]

        sched_pkt = e.scheduled_time.astimezone(PKT)
        d_key = sched_pkt.year * 10000 + sched_pkt.month * 100 + sched_pkt.day

        # Rule 4: Check if official timetable knew this stop's scheduled time.
        # (For afternoon trips leaving UET at 16:15, the first stop of the return trip
        #  has known 16:15 departure; stops lacking official times get time_key = -1 'Unknown'.)
        has_official = official_stop_has_time.get((rid, seq), False)
        is_pm_uet_depart = (direction == "afternoon" and seq == max_seq_by_route.get(rid))
        if has_official or is_pm_uet_depart:
            t_key = sched_pkt.hour * 100 + sched_pkt.minute
        else:
            t_key = -1
            unknown_time_links += 1

        r_key = route_lookup[rid][0]
        s_key = stop_key_lookup[int(e.stop_id)]
        b_key = bus_lookup[int(trip_bus_map[tid])][0]
        delay_m = round((e.actual_time - e.scheduled_time).total_seconds() / 60.0, 2)

        sched_ts = e.scheduled_time.to_pydatetime() if hasattr(e.scheduled_time, "to_pydatetime") else e.scheduled_time
        act_ts = e.actual_time.to_pydatetime() if hasattr(e.actual_time, "to_pydatetime") else e.actual_time

        fact_arr_rows.append((
            eid, tid, d_key, t_key, r_key, s_key, b_key,
            direction, seq, sched_ts, act_ts,
            delay_m, int(e.boarded), int(e.alighted),
        ))

    if fact_arr_rows:
        execute_values(
            cur,
            """
            INSERT INTO dw.fact_stop_arrival (
                source_event_id, source_trip_id, date_key, time_key, route_key,
                stop_key, bus_key, direction, stop_seq, scheduled_time, actual_time,
                delay_min, boarded, alighted
            ) VALUES %s
            ON CONFLICT (source_event_id) DO UPDATE SET
                time_key    = EXCLUDED.time_key,
                stop_key    = EXCLUDED.stop_key,
                actual_time = EXCLUDED.actual_time,
                delay_min   = EXCLUDED.delay_min,
                boarded     = EXCLUDED.boarded,
                alighted    = EXCLUDED.alighted
            """,
            fact_arr_rows,
            page_size=2000,
        )

    new_last_trip_id = int(df_trips["trip_id"].max())
    return len(fact_trip_rows), len(fact_arr_rows), new_last_trip_id, unknown_time_links


# =====================================================================
# DATA QUALITY REPORT
# =====================================================================
def print_dq_report(cur, stats):
    print("\n================ DATA QUALITY & ETL REPORT ================")
    tables = [
        "dim_date", "dim_time", "dim_route", "dim_stop",
        "dim_bus", "dim_driver", "fact_trip", "fact_stop_arrival", "etl_log",
    ]
    print("1. Warehouse Table Row Counts:")
    for tbl in tables:
        cur.execute(f"SELECT COUNT(*) FROM dw.{tbl}")
        print(f"   dw.{tbl:<20} : {cur.fetchone()[0]:>7,}")

    print("\n2. Transformation & Cleaning Summary:")
    print(f"   Stop names cleaned/standardized : {stats['cleaned_names']}")
    print(f"   Duplicate physical stops merged : {stats['merged_stops']}  "
          f"({', '.join(stats['merged_details']) or 'none'})")
    print(f"   Route durations recovered (CSV) : {stats['recovered_from_csv']}  (R18 -> 40 min)")
    print(f"   Routes w/ unknown schedule      : {stats['unknown_route_schedules']}  (R02A kept, not dropped)")
    print(f"   Fact rows linked to Unknown time: {stats['unknown_time_links']}  (time_key = -1)")
    print(f"   SCD2 driver rows (new / changed): {stats['driver_initial_inserts']} new, "
          f"{stats['driver_scd2_changes']} historical updates")
    print(f"   Incremental rows loaded this run: {stats['trips_loaded']:,} trips, "
          f"{stats['arrivals_loaded']:,} stop arrivals (watermark = {stats['watermark']})")

    # 3. Null checks (unexpected vs expected business nulls)
    null_checks = [
        ("dw.dim_stop (stop_name/area/lat/lon)",
         "SELECT COUNT(*) FROM dw.dim_stop WHERE stop_name IS NULL OR area IS NULL OR lat IS NULL OR lon IS NULL"),
        ("dw.fact_trip (required FKs & pax)",
         "SELECT COUNT(*) FROM dw.fact_trip WHERE date_key IS NULL OR route_key IS NULL "
         "OR bus_key IS NULL OR driver_key IS NULL OR passenger_count IS NULL"),
        ("dw.fact_stop_arrival (keys & delay)",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival WHERE date_key IS NULL OR stop_key IS NULL "
         "OR route_key IS NULL OR delay_min IS NULL"),
        ("dw.dim_route.scheduled_duration_min (expected NULL on R02A)",
         "SELECT COUNT(*) FROM dw.dim_route WHERE scheduled_duration_min IS NULL"),
        ("dw.fact_trip.delay_at_end_min (expected NULL on cancelled/no-event trips)",
         "SELECT COUNT(*) FROM dw.fact_trip WHERE delay_at_end_min IS NULL"),
    ]
    print("\n3. Null Value Audit:")
    for label, sql in null_checks:
        cur.execute(sql)
        print(f"   {label:<68}: {cur.fetchone()[0]}")

    # 4. Orphan foreign-key checks across all star joins
    orphan_checks = [
        ("fact_trip -> dim_date",
         "SELECT COUNT(*) FROM dw.fact_trip f LEFT JOIN dw.dim_date d USING (date_key) WHERE d.date_key IS NULL"),
        ("fact_trip -> dim_time",
         "SELECT COUNT(*) FROM dw.fact_trip f LEFT JOIN dw.dim_time t ON t.time_key = f.start_time_key WHERE t.time_key IS NULL"),
        ("fact_trip -> dim_route",
         "SELECT COUNT(*) FROM dw.fact_trip f LEFT JOIN dw.dim_route r USING (route_key) WHERE r.route_key IS NULL"),
        ("fact_trip -> dim_bus",
         "SELECT COUNT(*) FROM dw.fact_trip f LEFT JOIN dw.dim_bus b USING (bus_key) WHERE b.bus_key IS NULL"),
        ("fact_trip -> dim_driver",
         "SELECT COUNT(*) FROM dw.fact_trip f LEFT JOIN dw.dim_driver dr USING (driver_key) WHERE dr.driver_key IS NULL"),
        ("fact_stop_arrival -> dim_date",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival f LEFT JOIN dw.dim_date d USING (date_key) WHERE d.date_key IS NULL"),
        ("fact_stop_arrival -> dim_time",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival f LEFT JOIN dw.dim_time t USING (time_key) WHERE t.time_key IS NULL"),
        ("fact_stop_arrival -> dim_route",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival f LEFT JOIN dw.dim_route r USING (route_key) WHERE r.route_key IS NULL"),
        ("fact_stop_arrival -> dim_stop",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival f LEFT JOIN dw.dim_stop s USING (stop_key) WHERE s.stop_key IS NULL"),
        ("fact_stop_arrival -> dim_bus",
         "SELECT COUNT(*) FROM dw.fact_stop_arrival f LEFT JOIN dw.dim_bus b USING (bus_key) WHERE b.bus_key IS NULL"),
    ]
    total_orphans = 0
    for _, sql in orphan_checks:
        cur.execute(sql)
        total_orphans += cur.fetchone()[0]
    print(f"\n4. Referential Integrity (Orphan FK Check across 10 joins): {total_orphans} orphans")
    print("===========================================================\n")


def export_dw_to_csv(url, out_dir="dw_export"):
    """Fallback for Power BI: export all 8 dw star-schema tables to CSV files."""
    os.makedirs(out_dir, exist_ok=True)
    small_tables = [
        ("dim_date", "date_key"),
        ("dim_time", "time_key"),
        ("dim_route", "route_key"),
        ("dim_stop", "stop_key"),
        ("dim_bus", "bus_key"),
        ("dim_driver", "driver_key"),
    ]
    for tbl, pk in small_tables:
        with psycopg2.connect(url, connect_timeout=20) as c, c.cursor() as cur:
            cur.execute(f"SELECT * FROM dw.{tbl} ORDER BY {pk}")
            cols = [d[0] for d in cur.description]
            df = pd.DataFrame(cur.fetchall(), columns=cols)
        df.to_csv(os.path.join(out_dir, f"{tbl}.csv"), index=False, encoding="utf-8")

    # Export fact_trip and fact_stop_arrival in compact chunks so slow networks never stall
    for tbl, pk, batch in [("fact_trip", "trip_key", 1500), ("fact_stop_arrival", "arrival_key", 3000)]:
        with psycopg2.connect(url, connect_timeout=20) as c, c.cursor() as cur:
            cur.execute(f"SELECT COALESCE(MIN({pk}), 1), COALESCE(MAX({pk}), 0) FROM dw.{tbl}")
            lo_id, hi_id = cur.fetchone()
        ranges = [(lo, min(lo + batch - 1, hi_id)) for lo in range(lo_id, hi_id + 1, batch)]

        def fetch_fact_chunk(rg):
            with psycopg2.connect(url, connect_timeout=20) as c, c.cursor() as cur:
                cur.execute(f"SELECT * FROM dw.{tbl} WHERE {pk} BETWEEN %s AND %s ORDER BY {pk}", rg)
                cols = [d[0] for d in cur.description]
                return pd.DataFrame(cur.fetchall(), columns=cols)

        with ThreadPoolExecutor(max_workers=4) as ex:
            chunks = [c for c in ex.map(fetch_fact_chunk, ranges) if not c.empty]
        df = pd.concat(chunks, ignore_index=True) if chunks else pd.DataFrame()
        df.to_csv(os.path.join(out_dir, f"{tbl}.csv"), index=False, encoding="utf-8")

    print(f"Exported all 8 dw tables to {os.path.abspath(out_dir)}\\*.csv (Power BI fallback ready).")


# =====================================================================
# MAIN ENTRYPOINT
# =====================================================================
def main():
    parser = argparse.ArgumentParser(description="UET Transport DW ETL pipeline")
    parser.add_argument("--full-refresh", action="store_true",
                        help="Truncate fact tables & reset watermark before loading")
    parser.add_argument("--export-csv", action="store_true",
                        help="Export dw star-schema tables to dw_export/*.csv for Power BI fallback")
    args = parser.parse_args()

    url = load_database_url()
    started_at = datetime.now(PKT)

    with psycopg2.connect(
        url,
        connect_timeout=20,
        keepalives=1,
        keepalives_idle=15,
        keepalives_interval=5,
        keepalives_count=4,
    ) as conn:
        with conn.cursor() as cur:
            if args.full_refresh:
                cur.execute("TRUNCATE TABLE dw.fact_stop_arrival, dw.fact_trip, dw.etl_log RESTART IDENTITY")
                print("Full refresh: truncated dw.fact_trip, dw.fact_stop_arrival, and dw.etl_log.")

            # Read watermark from last successful run
            cur.execute("SELECT COALESCE(MAX(last_trip_id), 0) FROM dw.etl_log WHERE status = 'success'")
            prev_watermark = int(cur.fetchone()[0])

            # Record ETL run start
            cur.execute(
                "INSERT INTO dw.etl_log (started_at, status, rows_loaded, last_trip_id) "
                "VALUES (%s, 'running', 0, %s) RETURNING run_id",
                (started_at, prev_watermark),
            )
            run_id = cur.fetchone()[0]
        conn.commit()

        try:
            print(f"ETL run #{run_id} started (previous watermark last_trip_id = {prev_watermark}) ...", flush=True)
            data = extract(url, prev_watermark)

            dim_stop, oltp_to_canon_stop, stop_stats = transform_stops(
                data["stops"], data["route_stops"], data["routes"]
            )
            dim_route, route_stats = transform_routes(
                data["routes"], data["route_stops"], data["stops"], data["csv_routes"]
            )

            extra_dates = []
            if not data["trips"].empty:
                extra_dates = [ts.astimezone(PKT).date() for ts in data["trips"]["started_at"]]
            dim_date = build_dim_date(extra_dates)
            dim_time = build_dim_time()

            with conn.cursor() as cur:
                scd_stats = load_dimensions(
                    cur, dim_date, dim_time, dim_route, dim_stop,
                    data["buses"], data["drivers"]
                )
                trips_loaded, arrivals_loaded, max_tid, unknown_links = build_and_load_facts(
                    cur, data, oltp_to_canon_stop
                )
                new_watermark = max(prev_watermark, max_tid) if trips_loaded > 0 else prev_watermark
                total_loaded = trips_loaded + arrivals_loaded

                cur.execute(
                    "UPDATE dw.etl_log "
                    "SET finished_at = %s, status = 'success', rows_loaded = %s, "
                    "    last_trip_id = %s, notes = %s "
                    "WHERE run_id = %s",
                    (
                        datetime.now(PKT),
                        total_loaded,
                        new_watermark,
                        f"Loaded {trips_loaded} trips and {arrivals_loaded} stop arrivals",
                        run_id,
                    ),
                )

                stats = {
                    **stop_stats,
                    **route_stats,
                    **scd_stats,
                    "trips_loaded": trips_loaded,
                    "arrivals_loaded": arrivals_loaded,
                    "watermark": new_watermark,
                    "unknown_time_links": unknown_links,
                }
                print_dq_report(cur, stats)
            conn.commit()
            if args.export_csv:
                export_dw_to_csv(url)
        except Exception as exc:
            conn.rollback()
            with conn.cursor() as cur:
                cur.execute(
                    "UPDATE dw.etl_log SET finished_at = %s, status = 'failed', notes = %s WHERE run_id = %s",
                    (datetime.now(PKT), str(exc)[:300], run_id),
                )
            conn.commit()
            raise


if __name__ == "__main__":
    main()

