"""
Step 1 - Get approximate coordinates for every UET bus stop (no manual work).

Run on your own computer (needs internet):
    python geocode_stops.py

Input : uet_route_stops.csv              (same folder)
Output: uet_route_stops_with_coords.csv  (every stop gets lat/lon)
        stops_geocoded.csv               (cache - delete it to search again)

How it works:
  1. Searches each stop name in OpenStreetMap (Nominatim), inside Lahore.
  2. Stops that are not found get an ESTIMATED position between the nearest
     found stops before and after them on the same route (spaced by time).
  The 'source' column says which: found / estimated / fixed.
Takes about 4 minutes the first time (Nominatim allows 1 request per second).
"""
import csv
import json
import os
import time
import urllib.parse
import urllib.request

INPUT = "uet_route_stops.csv"
CACHE = "stops_geocoded.csv"
OUTPUT = "uet_route_stops_with_coords.csv"

UET = (31.5794, 74.3567)                 # UET Lahore main campus (approx) - adjust if needed
VIEWBOX = "74.10,31.70,74.60,31.30"      # Lahore bounding box
GENERIC = {                              # too generic to search - will be estimated
    "uet", "school stop", "mosque", "quarter", "park stop", "chongi", "chungi",
    "nursery", "ground stop", "bank stop", "thana stop", "metro stop",
    "kachari stop", "main markeet", "cng pump", "shadi hall",
}
HEADERS = {"User-Agent": "UET-transport-student-project/1.0 (university DWBI project)"}


def search(query):
    params = urllib.parse.urlencode({
        "q": query, "format": "json", "limit": 1,
        "countrycodes": "pk", "viewbox": VIEWBOX, "bounded": 1,
    })
    req = urllib.request.Request(
        "https://nominatim.openstreetmap.org/search?" + params, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return (float(data[0]["lat"]), float(data[0]["lon"])) if data else None


def geocode_all(names):
    found = {}
    if os.path.exists(CACHE):            # reuse earlier results
        with open(CACHE, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                if r["lat"]:
                    found[r["stop_name"]] = (float(r["lat"]), float(r["lon"]))
        print(f"Using cached results from {CACHE} ({len(found)} found)")
        return found

    rows = []
    for i, name in enumerate(names, 1):
        hit = None
        if name.lower() not in GENERIC:
            try:
                hit = search(f"{name}, Lahore")
            except Exception as e:
                print(f"   error: {e}")
            time.sleep(1.1)
        print(f"[{i}/{len(names)}] {name}: {'%.5f, %.5f' % hit if hit else '-'}")
        if hit:
            found[name] = hit
        rows.append([name, hit[0] if hit else "", hit[1] if hit else ""])

    with open(CACHE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["stop_name", "lat", "lon"])
        w.writerows(rows)
    return found


def minutes(t):
    if not t:
        return None
    h, m = t.split(":")
    return int(h) * 60 + int(m)


def fill_route(stops, found):
    """Give every stop on one route a position: found, fixed (UET) or estimated."""
    for s in stops:
        if s["stop_name"] == "UET":
            s["lat"], s["lon"], s["source"] = UET[0], UET[1], "fixed"
        elif s["stop_name"] in found:
            s["lat"], s["lon"] = found[s["stop_name"]]
            s["source"] = "found"
        else:
            s["lat"] = s["lon"] = None
            s["source"] = "estimated"

    known = [i for i, s in enumerate(stops) if s["lat"] is not None]
    if not known:                        # nothing found on this route at all
        for s in stops:
            s["lat"], s["lon"] = UET
        return

    for i, s in enumerate(stops):
        if s["lat"] is not None:
            continue
        before = [k for k in known if k < i]
        after = [k for k in known if k > i]
        if before and after:
            a, b = stops[before[-1]], stops[after[0]]
            ta, tb, ti = minutes(a["morning_time"]), minutes(b["morning_time"]), minutes(s["morning_time"])
            if None not in (ta, tb, ti) and tb > ta:
                frac = (ti - ta) / (tb - ta)           # space by time
            else:
                frac = (i - before[-1]) / (after[0] - before[-1])  # space by position
            frac = min(max(frac, 0.0), 1.0)
            s["lat"] = a["lat"] + (b["lat"] - a["lat"]) * frac
            s["lon"] = a["lon"] + (b["lon"] - a["lon"]) * frac
        else:                            # at the start or end with no known neighbour
            k = stops[before[-1] if before else after[0]]
            s["lat"], s["lon"] = k["lat"], k["lon"]


def main():
    with open(INPUT, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    for r in rows:
        r["stop_name"] = r["stop_name"].strip()

    names = sorted({r["stop_name"] for r in rows if r["stop_name"] and r["stop_name"] != "UET"})
    found = geocode_all(names)

    routes = {}
    for r in rows:
        routes.setdefault(r["route_code"], []).append(r)
    for stops in routes.values():
        stops.sort(key=lambda s: int(s["stop_seq"]))
        fill_route(stops, found)

    with open(OUTPUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["route_code", "stop_seq", "stop_name", "morning_time", "lat", "lon", "source"])
        for stops in routes.values():
            for s in stops:
                w.writerow([s["route_code"], s["stop_seq"], s["stop_name"], s["morning_time"],
                            round(s["lat"], 6), round(s["lon"], 6), s["source"]])

    total = len(rows)
    n_found = sum(1 for r in rows if r["source"] == "found")
    print(f"\nDone. {n_found}/{total} stops found, the rest estimated. Saved to {OUTPUT}")
    print("Optional: open stop_picker.html -> Import CSV -> this file, to see or fix positions.")


if __name__ == "__main__":
    main()
