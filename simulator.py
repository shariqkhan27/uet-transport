"""
Step 3 - GPS simulator: fake buses drive their routes and send live locations
to Supabase, exactly like the driver's phone will later.

Setup (once): create a file named .env in this folder with two lines:
    SUPABASE_URL=https://YOUR-PROJECT.supabase.co
    SUPABASE_KEY=your-secret-or-service_role-key
Never share or upload .env - that key has full access to your database.

Run:
    python simulator.py                      # all routes, morning, 10x speed
    python simulator.py --routes R01,R05,R13 # only some routes
    python simulator.py --speed 30           # faster (30x real time)
    python simulator.py --direction afternoon
Stop any time with Ctrl+C (running trips are marked cancelled).

Only uses Python's standard library - nothing to install.
"""
import argparse
import json
import math
import os
import random
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone


# ---------------------------------------------------------------- config
def load_env(path=".env"):
    if not os.path.exists(path):
        sys.exit("Missing .env file. Create it with SUPABASE_URL=... and SUPABASE_KEY=... (see top of this script)")
    env = {}
    with open(path, encoding="utf-8-sig") as f:      # -sig: ignore Notepad's hidden BOM
        for line in f:
            line = line.strip()
            if line and not line.startswith("#") and "=" in line:
                k, v = line.split("=", 1)
                env[k.strip()] = v.strip().strip('"').strip("'")
    for k in ("SUPABASE_URL", "SUPABASE_KEY"):
        if not env.get(k):
            sys.exit(f"{k} is missing in .env")
    url = env["SUPABASE_URL"].rstrip("/")
    if url.endswith("/rest/v1"):                    # people often paste the REST URL
        url = url[: -len("/rest/v1")]
    return url, env["SUPABASE_KEY"]


URL, KEY = load_env()


# ---------------------------------------------------------------- Supabase REST helper
def api(method, path, body=None, prefer=None):
    headers = {"apikey": KEY, "Content-Type": "application/json"}
    if KEY.startswith("eyJ"):                       # legacy JWT keys also need this header
        headers["Authorization"] = "Bearer " + KEY
    if prefer:
        headers["Prefer"] = prefer
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(f"{URL}/rest/v1/{path}", data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            txt = r.read().decode(errors="replace")
            if not txt.strip():
                return None
            try:
                return json.loads(txt)
            except json.JSONDecodeError:
                sys.exit(
                    f"Supabase did not return data. Your SUPABASE_URL is probably wrong.\n"
                    f"  It is now:  {URL}\n"
                    f"  It must look like:  https://abcdxyz.supabase.co  (nothing after .co)\n"
                    f"  Find it in Supabase: Project Settings -> API (Project URL).\n"
                    f"  Server replied with: {txt[:150]!r}")
    except urllib.error.HTTPError as e:
        sys.exit(f"Supabase error {e.code} on {method} {path}:\n{e.read().decode()}")
    except urllib.error.URLError as e:
        sys.exit(f"Cannot reach Supabase ({e.reason}). Check SUPABASE_URL and your internet.")


def now_iso():
    return datetime.now(timezone.utc).isoformat()


def minutes(t):                                     # "07:05:00" -> 425
    if not t:
        return None
    h, m = t.split(":")[:2]
    return int(h) * 60 + int(m)


def distance_km(a, b):                              # haversine
    lat1, lon1, lat2, lon2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 6371 * 2 * math.asin(math.sqrt(h))


# ---------------------------------------------------------------- build bus plans
def load_plans(route_filter, direction):
    assigns = api("GET", "route_assignments?select=route_id,bus_id,driver_id,routes(route_code)")
    rstops = api("GET", "route_stops?select=route_id,stop_seq,scheduled_time,stops(stop_name,lat,lon)"
                        "&order=route_id,stop_seq")
    by_route = {}
    for rs in rstops:
        by_route.setdefault(rs["route_id"], []).append(rs)

    plans = []
    for a in assigns:
        code = a["routes"]["route_code"]
        if route_filter and code not in route_filter:
            continue
        stops = by_route.get(a["route_id"], [])
        if len(stops) < 2:
            continue
        points = [(float(s["stops"]["lat"]), float(s["stops"]["lon"])) for s in stops]
        times = [minutes(s["scheduled_time"]) for s in stops]

        # minutes for each segment: from the timetable, else 3 min; plus random traffic (0.8x - 1.5x)
        seg = []
        for i in range(len(points) - 1):
            t1, t2 = times[i], times[i + 1]
            planned = (t2 - t1) if (t1 is not None and t2 is not None and t2 > t1) else 3
            seg.append(planned * random.uniform(0.8, 1.5))
        if direction == "afternoon":
            points.reverse()
            seg.reverse()

        plans.append({
            "code": code, "route_id": a["route_id"], "bus_id": a["bus_id"], "driver_id": a["driver_id"],
            "points": points, "seg_min": seg,
            "start_delay": random.uniform(0, 5),        # some buses leave a bit late
            "trip_id": None, "done": False, "last": None,
        })
    if not plans:
        sys.exit("No routes found. Did you run seed.sql? Check the --routes codes (e.g. R01,R02A).")
    return plans


def position_at(plan, elapsed_min):
    """Where is the bus after elapsed_min of driving? Returns (lat, lon) or None when finished."""
    t = elapsed_min - plan["start_delay"]
    if t < 0:
        return plan["points"][0]
    for i, m in enumerate(plan["seg_min"]):
        if t <= m:
            f = t / m
            a, b = plan["points"][i], plan["points"][i + 1]
            return (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        t -= m
    return None


# ---------------------------------------------------------------- main loop
def main():
    p = argparse.ArgumentParser(description="UET bus GPS simulator")
    p.add_argument("--routes", help="comma separated route codes, e.g. R01,R05 (default: all)")
    p.add_argument("--direction", choices=["morning", "afternoon"], default="morning")
    p.add_argument("--speed", type=float, default=10, help="time multiplier (default 10x)")
    p.add_argument("--interval", type=float, default=3, help="real seconds between updates (default 3)")
    args = p.parse_args()

    route_filter = {r.strip().upper() for r in args.routes.split(",")} if args.routes else None
    plans = load_plans(route_filter, args.direction)

    # create one trip per bus
    trips = api("POST", "trips", [
        {"route_id": pl["route_id"], "bus_id": pl["bus_id"], "driver_id": pl["driver_id"],
         "direction": args.direction, "status": "running"} for pl in plans
    ], prefer="return=representation")
    for pl, tr in zip(plans, trips):
        pl["trip_id"] = tr["trip_id"]
    print(f"Started {len(plans)} buses ({args.direction}, {args.speed:g}x speed). Ctrl+C to stop.\n")

    sim_min = 0.0
    try:
        while True:
            live, pings = [], []
            for pl in plans:
                if pl["done"]:
                    continue
                pos = position_at(pl, sim_min)
                if pos is None:                           # reached the end of the route
                    pl["done"] = True
                    api("PATCH", f"trips?trip_id=eq.{pl['trip_id']}", {"status": "completed", "ended_at": now_iso()})
                    api("DELETE", f"bus_live_location?bus_id=eq.{pl['bus_id']}")
                    print(f"\n  {pl['code']} arrived - trip {pl['trip_id']} completed")
                    continue
                lat = pos[0] + random.gauss(0, 0.00003)   # small GPS noise (~3 m)
                lon = pos[1] + random.gauss(0, 0.00003)
                speed = 0.0
                if pl["last"]:
                    hours = args.interval * args.speed / 3600
                    speed = round(min(distance_km(pl["last"], (lat, lon)) / hours, 80), 1)
                pl["last"] = (lat, lon)
                row = {"bus_id": pl["bus_id"], "trip_id": pl["trip_id"],
                       "lat": round(lat, 6), "lon": round(lon, 6), "speed_kmh": speed}
                live.append({**row, "updated_at": now_iso()})
                pings.append(row)

            if live:
                api("POST", "bus_live_location", live, prefer="resolution=merge-duplicates")
                api("POST", "gps_pings", pings)
            running = sum(1 for pl in plans if not pl["done"])
            print(f"\r  sim time {sim_min:5.1f} min | buses moving: {running}   ", end="", flush=True)
            if running == 0:
                print("\nAll buses arrived. Done.")
                break
            time.sleep(args.interval)
            sim_min += args.interval * args.speed / 60
    except KeyboardInterrupt:
        print("\nStopping - marking running trips as cancelled...")
        for pl in plans:
            if not pl["done"]:
                api("PATCH", f"trips?trip_id=eq.{pl['trip_id']}", {"status": "cancelled", "ended_at": now_iso()})
                api("DELETE", f"bus_live_location?bus_id=eq.{pl['bus_id']}")
        print("Stopped.")


if __name__ == "__main__":
    main()
