"""
Step 7 - Historical data generator for the data warehouse.

Creates one university semester of bus trips (2026-09-01 .. 2026-12-15, Mon-Fri)
for all routes, morning + afternoon, and writes them to Supabase:
    trips        (one row per trip, is_simulated = true)
    stop_events  (one row per bus arrival at a stop: scheduled/actual time, boarded, alighted)
No gps_pings are generated (too many rows) - stop_events is enough for the warehouse.

Setup (once):
  1. pip install psycopg2-binary
  2. Run step7_history_tables.sql in the Supabase SQL Editor.
  3. Put the database connection string in .env (see the guide in the chat):
         DATABASE_URL=postgresql://postgres.xxxx:YOUR-PASSWORD@aws-0-xx.pooler.supabase.com:5432/postgres

Run:
  python generate_history.py --dry-run   # build everything from the CSV files, print summary, write NOTHING
  python generate_history.py             # write to the database (stops if history already exists)
  python generate_history.py --reset     # delete previously generated history, then generate again
(--reset only deletes trips where is_simulated = true; real/simulator trips are never touched.)

The random seed is fixed, so every run produces exactly the same data.
"""
import argparse
import csv
import os
import random
import sys
from collections import Counter
from datetime import date, datetime, time, timedelta, timezone

# ---------------------------------------------------------------- settings
SEED = 42
START, END = date(2026, 9, 1), date(2026, 12, 15)
PKT = timezone(timedelta(hours=5))                      # Pakistan time (no daylight saving)

# Sample holidays / breaks (not an official calendar - edit freely)
HOLIDAYS = {
    date(2026, 9, 11),                                  # Quaid-e-Azam death anniversary
    date(2026, 11, 9),                                  # Iqbal Day
    date(2026, 10, 12), date(2026, 10, 13),             # sample mid-semester break
}
# Two exam weeks (Monday .. Friday): more passengers
EXAM_WEEKS = [date(2026, 10, 26), date(2026, 12, 7)]
N_RAIN_DAYS = 10

PM_DEPART_MIN = 16 * 60 + 15                            # afternoon buses leave UET at 16:15
CAPACITY, MAX_LOAD = 50, 65                             # seats; absolute maximum on board
P_CANCEL = 0.02                                         # ~2 % trips cancelled (breakdown)
P_CROWD = 0.04                                          # chance of an extra-busy trip

# Chronically slow routes: extra delay (minutes lost per scheduled minute of driving)
CHRONIC = {"R03": 0.10, "R21": 0.10, "R16": 0.06, "R15": 0.05}


# ---------------------------------------------------------------- helpers
def hhmm(text):
    """'07:45' or '07:45:00' -> minutes after midnight (None if blank)."""
    if text is None or str(text).strip() == "":
        return None
    parts = str(text).split(":")
    return int(parts[0]) * 60 + int(parts[1])


def fill_times(times, arrival):
    """Some stops have no timetable time. Fill the gaps so every stop has a time (minutes)."""
    n = len(times)
    t = list(times)
    known = [i for i, x in enumerate(t) if x is not None]
    if not known:                                       # nothing known: end at arrival, 2 min per stop
        end = arrival if arrival is not None else 7 * 60 + 45
        return [end - 2 * (n - 1 - i) for i in range(n)]
    k0, k1 = known[0], known[-1]
    for i in range(k0 - 1, -1, -1):                     # before the first known time: 2 min per stop
        t[i] = t[i + 1] - 2
    tail = n - 1 - k1                                   # after the last known time
    if tail > 0:
        end = arrival if (arrival is not None and arrival > t[k1] + tail) else t[k1] + 2 * tail
        for j in range(1, tail + 1):
            t[k1 + j] = round(t[k1] + (end - t[k1]) * j / tail)
    for a, b in zip(known, known[1:]):                  # gaps in the middle: straight line
        for i in range(a + 1, b):
            t[i] = round(t[a] + (t[b] - t[a]) * (i - a) / (b - a))
    for i in range(1, n):                               # never go back in time
        t[i] = max(t[i], t[i - 1])
    return t


def load_env(path=".env"):
    env = {}
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as f:
            for line in f:
                line = line.strip()
                if line and not line.startswith("#") and "=" in line:
                    k, v = line.split("=", 1)
                    env[k.strip()] = v.strip().strip('"').strip("'")
    return env


# ---------------------------------------------------------------- load routes
def routes_from_csv():
    """Dry run: read the two CSV files (no database needed)."""
    with open("uet_routes.csv", newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    with open("uet_route_stops.csv", newline="", encoding="utf-8") as f:
        stop_rows = list(csv.DictReader(f))
    routes, stop_id = [], 0
    for i, r in enumerate(sorted(rows, key=lambda r: r["route_code"]), start=1):
        st = sorted((s for s in stop_rows if s["route_code"] == r["route_code"]), key=lambda s: int(s["stop_seq"]))
        stops = []
        for s in st:
            stop_id += 1
            stops.append((stop_id, int(s["stop_seq"]), hhmm(s["morning_time"])))
        routes.append({"route_id": i, "code": r["route_code"], "arrival": hhmm(r["morning_arrival"]),
                       "bus_id": i, "driver_id": i, "stops": stops})
    return routes


def routes_from_db(cur):
    cur.execute("select route_id, route_code, morning_arrival from public.routes order by route_code")
    routes = {rid: {"route_id": rid, "code": code, "arrival": hhmm(arr), "stops": []} for rid, code, arr in cur.fetchall()}
    cur.execute("select route_id, stop_seq, stop_id, scheduled_time from public.route_stops order by route_id, stop_seq")
    for rid, seq, stop_id, t in cur.fetchall():
        routes[rid]["stops"].append((stop_id, seq, hhmm(t)))
    cur.execute("select route_id, bus_id, driver_id from public.route_assignments")
    for rid, bus_id, driver_id in cur.fetchall():
        if rid in routes:
            routes[rid]["bus_id"], routes[rid]["driver_id"] = bus_id, driver_id
    return [r for r in sorted(routes.values(), key=lambda r: r["code"]) if len(r["stops"]) >= 2 and "bus_id" in r]


def prepare(routes):
    """Add the filled-in timetable (minutes) to each route."""
    for r in routes:
        r["times"] = fill_times([s[2] for s in r["stops"]], r["arrival"])
        r["duration"] = max(r["times"][-1] - r["times"][0], 1)


# ---------------------------------------------------------------- one trip
def simulate_trip(rng, route, direction, day, rainy, exam, base_pax):
    n = len(route["stops"])
    pm = direction == "afternoon"
    dow = day.weekday()                                 # 0 = Monday
    monday_am = dow == 0 and not pm

    # position k along the trip -> index into the morning stop list, plus scheduled time (minutes)
    if not pm:
        order = list(range(n))
        sched_min = [route["times"][i] for i in order]
    else:                                               # reverse order, same segment durations, leave UET 16:15
        order = list(range(n - 1, -1, -1))
        sched_min = [PM_DEPART_MIN + route["times"][-1] - route["times"][i] for i in order]
    elapsed = [m - sched_min[0] for m in sched_min]     # scheduled minutes since the trip started

    # ---- delay model (minutes): start delay + (slowness x elapsed time) + random walk
    slow = (0.03 + CHRONIC.get(route["code"], 0.0) + (0.015 if pm else 0.0)
            + (0.10 if monday_am else 0.0) + (0.22 if rainy else 0.0) + rng.gauss(0, 0.02))
    slow = max(slow, 0.0)
    start_delay = rng.expovariate(1 / 1.2) + (2.5 if rainy else 0.0) + (1.0 if monday_am else 0.0)

    # ---- passengers on this trip
    pax = base_pax * (1.30 if exam else 1.0) * (0.92 if dow == 4 else 1.0) \
        * (0.95 if rainy else 1.0) * (0.93 if pm else 1.0) * rng.gauss(1.0, 0.10)
    if rng.random() < P_CROWD:
        pax *= rng.uniform(1.3, 1.7)
    pax = max(5, min(MAX_LOAD, round(pax)))
    boards, alights = [0] * n, [0] * n
    if not pm:                                          # board at every stop except the last (UET), all get off at UET
        for k, c in Counter(rng.choices(range(n - 1), [rng.random() + 0.3 for _ in range(n - 1)], k=pax)).items():
            boards[k] = c
        alights[n - 1] = pax
    else:                                               # everybody boards at UET, gets off along the route
        boards[0] = pax
        for k, c in Counter(rng.choices(range(1, n), [rng.random() + 0.3 for _ in range(n - 1)], k=pax)).items():
            alights[k] = c

    cancelled = rng.random() < P_CANCEL
    emitted = rng.randint(0, n - 1) if cancelled else n  # breakdown: bus stops after this many stops

    midnight = datetime.combine(day, time(0, 0), tzinfo=PKT)
    events, noise, prev_act = [], 0.0, None
    for k in range(emitted):
        noise += rng.gauss(0, 0.3)
        delay = max(start_delay + slow * elapsed[k] + noise, -1.5)
        sched = midnight + timedelta(minutes=sched_min[k])
        act_s = round(sched_min[k] * 60 + delay * 60)
        if prev_act is not None:
            act_s = max(act_s, prev_act)                # a bus cannot arrive before the previous stop
        prev_act = act_s
        stop_id, stop_seq, _ = route["stops"][order[k]]
        events.append((stop_id, stop_seq, sched, midnight + timedelta(seconds=act_s), boards[k], alights[k]))

    first_sched = midnight + timedelta(minutes=sched_min[0])
    trip = {
        "route_id": route["route_id"], "bus_id": route["bus_id"], "driver_id": route["driver_id"],
        "direction": direction,
        "started_at": events[0][3] if events else first_sched,
        "ended_at": events[-1][3] if events else first_sched,
        "status": "cancelled" if cancelled else "completed",
        "passenger_count": sum(e[4] for e in events),
        "peak": pax, "code": route["code"], "day": day, "rainy": rainy, "monday_am": monday_am,
        "exam": exam, "pm": pm,
    }
    return trip, events


# ---------------------------------------------------------------- whole semester
def generate(routes):
    rng = random.Random(SEED)
    days = [START + timedelta(d) for d in range((END - START).days + 1)]
    school_days = [d for d in days if d.weekday() < 5 and d not in HOLIDAYS]
    rain_days = set(rng.sample(school_days, N_RAIN_DAYS))
    exam_days = {w + timedelta(i) for w in EXAM_WEEKS for i in range(5)}
    base_pax = {r["code"]: rng.uniform(22, 40) for r in routes}

    trips, events = [], []                              # events carry the trip's index in `trips`
    for day in school_days:
        for route in routes:
            for direction in ("morning", "afternoon"):
                trip, evs = simulate_trip(rng, route, direction, day, day in rain_days,
                                          day in exam_days, base_pax[route["code"]])
                trips.append(trip)
                events.extend((len(trips) - 1, route["route_id"]) + e for e in evs)
    return trips, events, school_days, rain_days, exam_days


# ---------------------------------------------------------------- summary
def summary(trips, events, school_days, rain_days, exam_days):
    def avg(values):
        values = list(values)
        return sum(values) / len(values) if values else 0.0

    delay = [(e[5] - e[4]).total_seconds() / 60 for e in events]     # actual - scheduled, minutes
    by_trip = {}
    for e, d in zip(events, delay):
        by_trip.setdefault(e[0], []).append(d)

    def trip_delay(pred):                                # average event delay over trips matching pred
        return avg(d for i, ds in by_trip.items() if pred(trips[i]) for d in ds)

    print("\n================ SUMMARY ================")
    print(f"School days          : {len(school_days)}  ({len(rain_days)} rainy, {len(exam_days)} exam days)")
    print(f"Trips                : {len(trips)}  (cancelled: {sum(t['status'] == 'cancelled' for t in trips)})")
    print(f"Stop events          : {len(events)}")
    print(f"Passengers carried   : {sum(t['passenger_count'] for t in trips)}")
    print(f"Overcrowded trips    : {sum(t['peak'] > CAPACITY and t['status'] == 'completed' for t in trips)}"
          f"  (more than {CAPACITY} on board, max {max(t['peak'] for t in trips)})")
    print(f"Average delay        : {avg(delay):.2f} min")
    print("--- patterns (average delay, minutes) ---")
    print(f"Monday mornings      : {trip_delay(lambda t: t['monday_am']):.2f}   "
          f"other mornings: {trip_delay(lambda t: not t['pm'] and not t['monday_am'] and not t['rainy']):.2f}")
    print(f"Rainy days           : {trip_delay(lambda t: t['rainy']):.2f}   dry days: {trip_delay(lambda t: not t['rainy']):.2f}")
    print(f"Chronic routes       : {trip_delay(lambda t: t['code'] in CHRONIC):.2f}   others: {trip_delay(lambda t: t['code'] not in CHRONIC):.2f}")
    print(f"Exam-week passengers : {avg(t['passenger_count'] for t in trips if t['exam'] and t['status'] == 'completed'):.1f} per trip   "
          f"normal weeks: {avg(t['passenger_count'] for t in trips if not t['exam'] and t['status'] == 'completed'):.1f}")
    first = [ds[0] for ds in by_trip.values()]
    last = [ds[-1] for ds in by_trip.values()]
    print(f"Delay at first stop  : {avg(first):.2f}   at last stop: {avg(last):.2f}   (delay grows along the route)")
    print("=========================================")


# ---------------------------------------------------------------- database
def write_db(url, trips, events, reset):
    import psycopg2
    from psycopg2.extras import execute_values

    conn = psycopg2.connect(url, connect_timeout=15)
    try:
        with conn:                                       # one transaction: all or nothing
            with conn.cursor() as cur:
                cur.execute("select count(*) from public.trips where is_simulated")
                existing = cur.fetchone()[0]
                if existing and not reset:
                    sys.exit(f"{existing} generated trips already exist. Run with --reset to replace them.")
                if reset:
                    cur.execute("delete from public.trips where is_simulated")       # stop_events go with them (cascade)
                    print(f"Reset: deleted {cur.rowcount} previously generated trips (and their stop events).")

                # reserve trip ids first, so stop_events can point to them without extra round trips
                cur.execute("select nextval(pg_get_serial_sequence('public.trips', 'trip_id')) "
                            "from generate_series(1, %s)", (len(trips),))
                ids = [r[0] for r in cur.fetchall()]

                execute_values(cur,
                    "insert into public.trips (trip_id, route_id, bus_id, driver_id, direction, started_at, "
                    "ended_at, status, passenger_count, is_simulated) values %s",
                    [(ids[i], t["route_id"], t["bus_id"], t["driver_id"], t["direction"], t["started_at"],
                      t["ended_at"], t["status"], t["passenger_count"], True) for i, t in enumerate(trips)],
                    page_size=1000)
                execute_values(cur,
                    "insert into public.stop_events (trip_id, route_id, stop_id, stop_seq, scheduled_time, "
                    "actual_time, boarded, alighted) values %s",
                    [(ids[e[0]],) + e[1:] for e in events], page_size=2000)
        print(f"Saved {len(trips)} trips and {len(events)} stop events to the database.")
    finally:
        conn.close()


def main():
    p = argparse.ArgumentParser(description="Generate one semester of bus history")
    p.add_argument("--reset", action="store_true", help="delete previously generated history first")
    p.add_argument("--dry-run", action="store_true", help="use the CSV files, print the summary, write nothing")
    args = p.parse_args()

    if args.dry_run:
        routes = routes_from_csv()
        url = None
    else:
        url = os.environ.get("DATABASE_URL") or load_env().get("DATABASE_URL")
        if not url:
            sys.exit("DATABASE_URL is missing in .env (Supabase -> Connect -> Session pooler). "
                     "Or try:  python generate_history.py --dry-run")
        if "[YOUR-PASSWORD]" in url or "YOUR-PASSWORD" in url:
            sys.exit("DATABASE_URL still contains [YOUR-PASSWORD]. Replace it with your database password.")
        import psycopg2
        if url.startswith("postgresql:postgresql://"):
            url = url[len("postgresql:"):]
        try:
            with psycopg2.connect(url, connect_timeout=15) as conn, conn.cursor() as cur:
                routes = routes_from_db(cur)
        except psycopg2.Error as e:
            msg = str(e).strip().replace(url, "<DATABASE_URL>")
            sys.exit(f"Cannot read from the database: {msg[:300]}")
    if not routes:
        sys.exit("No routes found. Did you run seed.sql?")
    prepare(routes)

    print(f"Generating history for {len(routes)} routes ({START} to {END}) ...")
    trips, events, school_days, rain_days, exam_days = generate(routes)
    summary(trips, events, school_days, rain_days, exam_days)

    if args.dry_run:
        print("\nDry run: nothing was written.")
        return
    try:
        write_db(url, trips, events, args.reset)
    except Exception as e:                                # show a short message instead of a long traceback
        if isinstance(e, SystemExit):
            raise
        sys.exit(f"Database error: {str(e).strip()[:400]}")


if __name__ == "__main__":
    main()

