# UET Transport Management & Operational Analytics Platform: Real-Time Fleet Tracking, Dimensional Data Warehousing, and Business Intelligence

**Course:** Data Warehousing and Business Integration (DWBI)  
**Institution:** University of Engineering and Technology (UET), Lahore, Pakistan  
**Submitted By:** *[Your Full Name – Registration / Roll No.]*  
**Submitted To:** *[Instructor Name]*  
**Semester:** Fall 2026  
**Repository & Live Deployment:** `https://github.com/shariqkhan27/uet-transport` · *[Paste Vercel URL]*

---

## Abstract

Thousands of students and staff commute daily to the University of Engineering and Technology (UET) Lahore across 23 designated bus routes spanning metropolitan Lahore and neighboring corridors. Despite the scale of operations, UET's transport system has historically relied on static PDF/web timetables with no real-time vehicle visibility and no historical performance database. Students waiting at roadside stops cannot tell whether a bus is stuck in traffic, running early, or broken down, while the Transport Office lacks quantitative evidence to adjust schedules or allocate relief buses during peak demand.

This project delivers an end-to-end, low-cost **Real-Time Bus Tracking and Business Intelligence (DWBI) Platform** tailored for UET Lahore. On the operational (OLTP) side, official route and stop schedules (23 routes, 252 scheduled route-stops) were extracted from the UET website, geocoded via OpenStreetMap Nominatim with linear coordinate interpolation, and loaded into a cloud **PostgreSQL (Supabase)** database protected by Row-Level Security (RLS). Two lightweight zero-backend web interfaces—deployed on **Vercel**—serve end users: a **Student Live Map** (`index.html`) that renders moving buses, route polylines, next-stop predictions, and estimated arrival times (ETAs) every 3 seconds, and a **Mobile Driver Console** (`driver.html`) that authenticates drivers via bcrypt-hashed PINs inside `SECURITY DEFINER` stored procedures to stream smartphone GPS coordinates every 5 seconds.

To enable strategic decision-making, a **Kimball Star Schema Data Warehouse** (schema `dw`, comprising 6 conformed/SCD dimensions and 2 multi-grain fact tables) was engineered alongside an automated **Python + `pandas` ETL pipeline** (`etl.py`). Evaluating a full semester of operational history (72 school days, 3,315 trips, 35,905 stop arrival events, and 98,607 passenger boardings), the ETL pipeline cleans 52 inconsistent Urdu-transliterated stop names, merges duplicate physical stops, reconciles missing schedules across two data sources without dropping records, maintains **Slowly Changing Dimension (SCD) Type 2** driver history, and enforces incremental watermark loading via `dw.etl_log`. Finally, a 4-page **Power BI** analytical suite uncovers actionable operational insights—revealing chronic `0%` punctuality on long routes (`R03`, `R21`), a `4×` arrival-delay surge on rainy days (`17.64` vs. `4.37` min), Monday morning congestion spikes (`11.42` min), and a `+30.7%` exam-week ridership surge responsible for `52.2%` of all overcrowded trips.

---

## 1. Introduction & Problem Statement

### 1.1 Background
University transport is an essential campus service at UET Lahore. Every weekday morning between 06:40 AM and 07:50 AM, 23 university buses (`UET-01` through `UET-23`, 50 seats each) traverse major arteries of Lahore—including GT Road, Ring Road, Canal Bank Road, Multan Road, Ferozepur Road, Cantt/DHA, Johar Town, Wapda Town, Allama Iqbal Town, and Shahdara—converging on the main campus before 08:00 AM classes and departing campus at 04:15 PM (`16:15`).

### 1.2 Problem Statement
Currently, route information is published only as a static timetable listing stop names and nominal morning pickup times. This manual setup creates two distinct problems:

1. **Operational Blindness for Students (OLTP Gap):**  
   Lahore's morning rush hour, monsoon/winter rainstorms, roadworks, and occasional mechanical breakdowns cause unpredictable deviations from static schedules. A student standing at *Chungi Amer Sidhu*, *Moon Market*, or *Daroghawala* at 07:10 AM has no way of knowing whether their bus is 12 minutes behind schedule or has already passed. Conversely, deploying dedicated hardware GPS trackers on every bus typically incurs recurring cellular IoT hardware and vendor subscription fees.
2. **Analytical Blindness for Transport Management (DWBI Gap):**  
   Because daily arrival times, delays, breakdowns, and passenger loads are never logged or integrated, the UET Transport Office cannot objectively answer key management questions:
   - *Which routes are structurally under-scheduled versus occasionally delayed by weather?*
   - *At which stop along a 14-to-21-stop route do delays accumulate beyond the 5-minute late threshold?*
   - *Which corridors suffer dangerous overcrowding (>50 riders), and does overcrowding happen year-round or primarily during exam weeks?*
   - *How do raw timetable inconsistencies (misspelled stop names, repeated stops, missing schedule times on Route 2A and Route 18) affect reporting accuracy?*

Bridging both gaps requires an integrated architecture where operational GPS/trip transactions feed a live student map in real time while nightly Extract-Transform-Load (ETL) batch jobs consolidate multi-source records into a dimensional data warehouse for Business Intelligence.

---

## 2. Project Objectives

1. **Digitize and Geocode UET's Bus Network:** Extract all 23 official UET bus routes and 252 route-stops into structured datasets and assign geographic coordinates (`lat`, `lon`) using OpenStreetMap geocoding and spatial interpolation.
2. **Build a Secure Real-Time Operational Database & Tracking Website:** Implement a normalized 3NF PostgreSQL operational schema on Supabase with Row-Level Security (RLS), a mobile HTML5 Geolocation driver app (`driver.html`), a Python GPS fleet simulator (`simulator.py`), and a live Leaflet student tracking map (`index.html`) hosted on Vercel.
3. **Generate Realistic Semester-Scale Operational History:** Model one full academic semester (72 operating weekdays, morning and afternoon shifts) capturing realistic urban transport patterns—weekday rush-hour effects, rainy-day gridlock, exam-week ridership surges, mechanical cancellations, and progressive along-route delay propagation.
4. **Design a Multi-Fact Kimball Star Schema Warehouse (`dw`):** Model conformed dimensions (`dim_date`, `dim_time`, `dim_route`, `dim_stop`, `dim_bus`, `dim_driver`) and dual-grain fact tables (`fact_trip` and `fact_stop_arrival`), incorporating surrogate keys and SCD Type 2 historical tracking.
5. **Implement an Automated, Auditable Multi-Source ETL Pipeline:** Develop `etl.py` (`pandas` + `psycopg2`) to integrate PostgreSQL operational tables with external CSV schedule metadata, standardize noisy stop names, deduplicate physical stops, preserve missing-time records via sentinel keys, load facts incrementally via watermark logging, and output a formal Data Quality audit.
6. **Deliver Executive Power BI Dashboards & Policy Recommendations:** Build a 4-page interactive Power BI report backed by DAX measures to translate warehouse data into concrete scheduling and capacity recommendations for the UET Transport Office.

---

## 3. Literature Review & Existing Systems

| System Category | Representative Examples | Strengths | Limitations for UET Lahore |
|---|---|---|---|
| **Static University Timetables** | Current UET Lahore website / noticeboard PDFs | Zero cost; familiar to students | No live location, delay alerts, or historical performance logs; contains data-entry typos and blank stop times |
| **Commercial Fleet Telematics** | Samsara, Teltonika OBD trackers, local Pakistani tracker vendors | Dedicated hardware GPS; tamper-resistant ignition telemetry | High upfront hardware + monthly SIM/SaaS fees per bus; closed vendor portals rarely expose raw data for custom DWBI star schemas or passenger analytics |
| **Public Transit GTFS-Realtime Systems** | Google Maps Transit, Metrobus / Orange Line Lahore | Standardized GTFS static + GTFS-RT protobuf feeds; accurate ETA | Designed for fixed-headway municipal rapid transit with dedicated stations, not closed-loop university commuter buses |
| **Smartphone-Based Campus Shuttles** | Passio GO!, TransLoc, academic IoT prototypes | Uses driver smartphones + web maps; rapid deployment | Commercial licences are costly; student research prototypes typically stop at live mapping and omit dimensional warehousing, SCD history, and BI dashboards |

**Positioning of Our Solution:** Our system combines the zero-hardware-cost advantage of browser-based smartphone GPS (`navigator.geolocation` + Wake Lock API) with a full enterprise DWBI back-end (3NF OLTP $\rightarrow$ Python/pandas ETL $\rightarrow$ Kimball Star Schema $\rightarrow$ Power BI), running entirely on free-tier cloud infrastructure (Supabase + GitHub + Vercel + Power BI Desktop).

---

## 4. System Architecture

The platform follows a two-tier **Operational + Analytical (OLTP $\rightarrow$ DWBI)** architecture within a single Supabase PostgreSQL instance partitioned into isolated schemas (`public` for operational transactions and `dw` for dimensional analytics), ensuring strict security boundaries between anonymous web clients, authenticated driver RPCs, ETL batch processes, and read-only BI consumers.

```mermaid
flowchart LR
    subgraph Sources["1. Data Capture & Sources"]
        WEB["UET Timetable CSVs (uet_routes.csv)"]
        OSM["OpenStreetMap Nominatim (geocode_stops.py)"]
        SIM["Python GPS Simulator (simulator.py - 3s)"]
        DRV["Driver Smartphone (driver.html - HTTPS 5s)"]
        HIST["Semester Generator (generate_history.py)"]
    end

    subgraph OLTP["2. Operational Layer (Supabase schema: public)"]
        RPC["SECURITY DEFINER RPCs (bcrypt PIN + Lahore bounds)"]
        LIVE["bus_live_location & gps_pings"]
        OPS["routes, stops, route_stops, buses, drivers, trips, stop_events"]
    end

    subgraph StudentApp["3. Live Web Tier (Vercel)"]
        MAP["Student Live Map (index.html - Leaflet 3s poll)"]
    end

    subgraph ETL_Layer["4. Nightly Integration (Task Scheduler 23:30)"]
        ETL["Python + pandas ETL (etl.py + watermark etl_log)"]
    end

    subgraph DW["5. Data Warehouse (Supabase schema: dw)"]
        DIMS["Dimensions: dim_date, dim_time, dim_route, dim_stop, dim_bus, dim_driver (SCD2)"]
        FACTS["Facts: fact_trip & fact_stop_arrival"]
    end

    subgraph BI["6. Business Intelligence"]
        PBI["Power BI Desktop (4 Pages via powerbi_reader / CSV)"]
    end

    WEB --> OPS
    OSM --> OPS
    SIM -->|service_role REST| LIVE
    SIM -->|service_role REST| OPS
    DRV -->|anon RPC| RPC
    RPC --> LIVE
    RPC --> OPS
    HIST -->|psycopg2 bulk| OPS
    LIVE -->|anon SELECT RLS| MAP
    OPS -->|anon SELECT RLS| MAP

    OPS --> ETL
    WEB --> ETL
    ETL -->|Upsert & Watermark| DIMS
    ETL -->|Incremental Load| FACTS
    DIMS --> PBI
    FACTS --> PBI
```

### Architectural Data Flow Summary
1. **Static & Spatial Ingestion:** `geocode_stops.py` enriches raw UET route-stop CSVs via OpenStreetMap Nominatim and linear interpolation; `make_seed.py` generates `seed.sql` to populate master OLTP tables.
2. **Real-Time Telemetry Path (Hot Path):** Either a driver's phone (`driver.html` calling `POST /rest/v1/rpc/driver_ping` every 5 s) or `simulator.py` (every 3 s) appends historical breadcrumbs to `public.gps_pings` and upserts the single-row-per-bus state table `public.bus_live_location`. Students viewing `index.html` poll `bus_live_location` every 3 s using only the Supabase publishable key (`anon` role).
3. **Analytical Batch Path (Cold Path):** Scheduled nightly at 23:30 via Windows Task Scheduler (`run_etl.bat`), `etl.py` extracts newly completed trips (`trip_id > last_trip_id`) from `public` alongside `uet_routes.csv`, applies cleaning, deduplication, and SCD Type 2 transformations in `pandas`, loads `dw` dimensions and facts, logs audit metrics in `dw.etl_log`, and refreshes Power BI datasets.

---

## 5. Data Sources & Multi-Source Integration

The warehouse integrates four distinct data streams, each exhibiting real-world messiness that justified dedicated ETL rules:

### 5.1 Official UET Bus Timetable (`uet_routes.csv` & `uet_route_stops.csv`)
Extracted from the UET Lahore transport timetable:
- **23 routes:** `R01` through `R22` plus supplementary route `R02A` (*Jallo Mor → UET*), served by 23 buses (`UET-01`..`UET-23`, capacity 50) and 23 assigned drivers.
- **252 scheduled route-stops:** Between 6 stops (`R19`) and 21 stops (`R18`) per route.
- **Real-world data quality anomalies discovered in the official source:**
  - *Missing stop times (18 stops):* Route `R02A` lists `07:45` only at UET while leaving all 17 preceding stop times and `morning_start` blank; Route `R18` lists `07:05` start and `0:40` total duration in `uet_routes.csv` but leaves the final UET arrival time blank.
  - *Unnamed stops (4 stops):* Route `R06` stop 4 and Route `R15` stops 4, 5, and 7 had blank stop names in the source schedule.
  - *Repeated stops on loop/dogleg paths:* `Defence Mor` appears twice on `R03` (seq 1 and seq 10); `R. A. Bazar` appears twice on `R04` (seq 1 and seq 4); `Kareem Markeet` (seq 3 and seq 6) and `Awan Town` (seq 9 and seq 10) appear twice on `R15`.
  - *Non-UET terminal listings:* `R10` ends at *Aslam Chowk* and `R12` ends at *Sardar H/S* in the published stop list.
  - *Inconsistent Urdu-to-English transliterations:* e.g., `Markeet` vs. `Market`, `Chongi` vs. `Chungi`, `Gool Chakar` vs. `Gol Chakar`, and `Puli` vs. `Pul`.

### 5.2 OpenStreetMap Geocoding & Spatial Interpolation (`uet_route_stops_with_coords.csv`)
Informal Pakistani roadside stop names (such as *Bohar Wala Chowk*, *Mian Sb*, or *4 # Tainki*) rarely match global gazetteers verbatim. `geocode_stops.py` queried OpenStreetMap's Nominatim API bounded to Lahore (`viewbox=74.15,31.68,74.55,31.35`, 1 request/sec rate limit) and resolved gaps sequentially:

| Coordinate Source (`source`) | Route-Stop Count (`uet_route_stops_with_coords.csv`) | Share of 252 Route-Stops | Unique Physical Stops in `dw.dim_stop` | Method |
|---|---:|---:|---:|---|
| **`found`** | 85 | 33.7% | 79 | Matched directly via OpenStreetMap Nominatim within Lahore bounds |
| **`fixed`** | 21 | 8.3% | 1 | Pinned to verified UET Lahore main campus gate (`31.5794° N, 74.3567° E`) |
| **`estimated`** | 146 | 57.9% | 143 | Linearly interpolated along the route sequence between nearest `found`/`fixed` anchor stops |
| **Total** | **252** | **100.0%** | **223** | *(After deduplicating shared stops and merging 2 duplicate landmarks in ETL)* |

*(An interactive Leaflet drag-and-drop tool, `stop_picker.html`, was also built so transport staff can manually refine estimated coordinates over time.)*

### 5.3 Live GPS Telemetry (`simulator.py` & `driver.html`)
Real-time trips write high-frequency pings (every 3–5 s) to `public.gps_pings` and maintain current bus positions in `public.bus_live_location`. Three completed live test trips from operational testing coexist alongside simulated semester trips in `public.trips` and flow seamlessly through `etl.py`.

### 5.4 Semester Historical Simulation (`generate_history.py`)
Because a newly deployed student project cannot wait four months to accumulate a semester of history, `generate_history.py` (deterministic seed `42`, bulk-loaded via `psycopg2.extras.execute_values`) simulated the complete **Fall 2026 semester (`2026-09-01` to `2026-12-15`)**:
- **72 operating weekdays** (Monday–Friday, excluding 4 holidays/mid-semester break days: Sep 11, Oct 12–13, Nov 9), with **10 random rainy days** and **2 exam weeks** (Oct 26–30 and Dec 7–11 = 10 exam days).
- **3,312 simulated trips** (`72 days × 23 routes × 2 directions`), comprising **3,246 completed trips** and **66 cancelled trips** (`1.99%` mid-route mechanical breakdown rate), plus **35,905 stop arrival events** (`public.stop_events`) and **98,607 passenger boardings**.
- **Embedded Domain Patterns:** Delay at stop $k$ is modeled as an accumulating process:

$$\text{Delay}_k = \Delta t_{\text{start}} + s_{\text{trip}} \cdot \tau_k + \sum_{j=1}^{k} \epsilon_j, \quad \epsilon_j \sim \mathcal{N}(0, 0.3^2)$$

where $\tau_k$ is scheduled elapsed driving minutes, $\Delta t_{\text{start}}$ adds exponential departure jitter plus rain/Monday penalties, and the slowness factor $s_{\text{trip}}$ combines baseline urban traffic (`0.03`), route-specific chronic congestion (`+0.10` on `R03`/`R21`, `+0.06` on `R16`, `+0.05` on `R15`), Monday morning rush (`+0.10`), and rainy-day gridlock (`+0.22`).

---

## 6. Operational Database Design (OLTP – Schema `public`)

The operational database is normalized to **Third Normal Form (3NF)** so high-frequency GPS updates and trip state transitions execute without update anomalies. In particular, separating `bus_live_location` (at most 23 tiny rows, upserted on `bus_id` and deleted on trip completion) from the append-only `gps_pings` history table allows thousands of student browsers to poll live positions every 3 seconds with sub-millisecond query cost.

```mermaid
erDiagram
    routes ||--o{ route_stops : "has sequence"
    stops ||--o{ route_stops : "located at"
    routes ||--|| route_assignments : "assigned"
    buses ||--o| route_assignments : "operates"
    drivers ||--o| route_assignments : "drives"

    routes ||--o{ trips : "runs"
    buses ||--o{ trips : "performs"
    drivers ||--o{ trips : "conducts"

    trips ||--o{ gps_pings : "logs"
    buses ||--o{ gps_pings : "emits"
    buses ||--o| bus_live_location : "current pos"
    trips ||--o| bus_live_location : "active trip"

    trips ||--o{ stop_events : "arrives"
    routes ||--o{ stop_events : "on route"
    stops ||--o{ stop_events : "at stop"

    routes {
        int route_id PK
        text route_code UK
        text first_stop
        text last_stop
        time morning_start
        time morning_arrival
        time afternoon_departure
        time afternoon_end
        text notes
    }
    stops {
        int stop_id PK
        text stop_name
        numeric lat
        numeric lon
        text source
    }
    route_stops {
        int route_id PK
        int stop_seq PK
        int stop_id FK
        time scheduled_time
    }
    buses {
        int bus_id PK
        text bus_number UK
        int capacity
        text status
    }
    drivers {
        int driver_id PK
        text full_name
        text phone
        text pin_hash
    }
    route_assignments {
        int route_id PK
        int bus_id FK
        int driver_id FK
    }
    trips {
        int trip_id PK
        int route_id FK
        int bus_id FK
        int driver_id FK
        text direction
        timestamptz started_at
        timestamptz ended_at
        text status
        int passenger_count
        boolean is_simulated
    }
    gps_pings {
        bigint ping_id PK
        int trip_id FK
        int bus_id FK
        numeric lat
        numeric lon
        numeric speed_kmh
        timestamptz recorded_at
    }
    bus_live_location {
        int bus_id PK
        int trip_id FK
        numeric lat
        numeric lon
        numeric speed_kmh
        timestamptz updated_at
    }
    stop_events {
        bigint event_id PK
        int trip_id FK
        int route_id FK
        int stop_id FK
        int stop_seq
        timestamptz scheduled_time
        timestamptz actual_time
        int boarded
        int alighted
    }
```

> **[Screenshot Placeholder 1 – Live Student Tracker & Driver Mobile Console]**  
> *Insert side-by-side screenshots here: (a) `index.html` on laptop showing Lahore route polylines, active moving bus badges, next-stop ETA popup, and route filter; (b) `driver.html` on smartphone showing `UET-01`, `● Live` badge, Screen Wake Lock indicator, GPS accuracy `±m`, speed `km/h`, and ping counter.*

---

## 7. Data Warehouse Design (Kimball Star Schema – Schema `dw`)

### 7.1 Why a Multi-Fact Star Schema (Fact Constellation)?
Querying 3NF operational tables directly for historical BI requires 5-to-7 table joins across tens of thousands of rows, competes with real-time GPS writes, and exposes uncleaned strings and missing schedules to report authors. By remodeling data into a **Kimball Fact Constellation (two fact tables sharing four conformed dimensions)** inside schema `dw`:
1. Every analytical query reduces to a single-hop join (`Dimension 1 → * Fact`), maximizing columnar compression in Power BI's VertiPaq engine.
2. Shared **conformed dimensions** (`dim_date`, `dim_time`, `dim_route`, `dim_bus`) enable cross-drilling—a single dashboard slicer on *Date*, *Route*, or *Exam Week* simultaneously filters trip-level KPIs and stop-level passenger maps without bidirectional join ambiguity.
3. Explicit B-tree indexes are created on every foreign key column of both fact tables (30 indexes total across `dw`), since PostgreSQL does not auto-index foreign keys.

```mermaid
erDiagram
    dim_date ||--o{ fact_trip : "date_key"
    dim_time ||--o{ fact_trip : "start_time_key"
    dim_route ||--o{ fact_trip : "route_key"
    dim_bus ||--o{ fact_trip : "bus_key"
    dim_driver ||--o{ fact_trip : "driver_key"

    dim_date ||--o{ fact_stop_arrival : "date_key"
    dim_time ||--o{ fact_stop_arrival : "time_key"
    dim_route ||--o{ fact_stop_arrival : "route_key"
    dim_stop ||--o{ fact_stop_arrival : "stop_key"
    dim_bus ||--o{ fact_stop_arrival : "bus_key"

    dim_date {
        int date_key PK
        date full_date
        text day_name
        smallint day_of_week
        boolean is_weekend
        smallint semester_week
        boolean is_holiday
        boolean is_exam_week
        boolean is_rain_day
    }
    dim_time {
        int time_key PK
        time full_time
        smallint hour
        smallint minute
        text time_slot
    }
    dim_route {
        int route_key PK
        int route_id UK
        text route_code UK
        text first_stop
        text last_stop
        smallint total_stops
        numeric scheduled_duration_min
        numeric route_length_km
        text schedule_status
    }
    dim_stop {
        int stop_key PK
        int stop_id UK
        text stop_name
        text area
        numeric lat
        numeric lon
        text coord_source
    }
    dim_bus {
        int bus_key PK
        int bus_id UK
        text bus_number UK
        smallint capacity
    }
    dim_driver {
        int driver_key PK
        int driver_id
        text driver_name
        text phone
        timestamptz valid_from
        timestamptz valid_to
        boolean is_current
    }
    fact_trip {
        bigint trip_key PK
        int source_trip_id UK
        int date_key FK
        int start_time_key FK
        int route_key FK
        int bus_key FK
        int driver_key FK
        text direction
        numeric scheduled_duration_min
        numeric actual_duration_min
        numeric delay_at_end_min
        numeric distance_km
        int passenger_count
        numeric occupancy_pct
        boolean is_cancelled
        boolean is_late
    }
    fact_stop_arrival {
        bigint arrival_key PK
        bigint source_event_id UK
        int source_trip_id
        int date_key FK
        int time_key FK
        int route_key FK
        int stop_key FK
        int bus_key FK
        text direction
        smallint stop_seq
        timestamptz scheduled_time
        timestamptz actual_time
        numeric delay_min
        int boarded
        int alighted
    }
```

### 7.2 Fact Table Grain Definitions
- **`dw.fact_trip` (3,315 rows) — Grain: *One individual bus trip*** (a single morning or afternoon run of one bus on one route on one calendar day). Stores trip-level additive and semi-additive measures (`passenger_count`, `occupancy_pct`, `scheduled_duration_min`, `actual_duration_min`, `delay_at_end_min`, `distance_km`, `is_cancelled`, `is_late`). Storing these at the trip grain prevents fan-trap multiplication across routes with varying stop counts (6 vs. 21 stops).
- **`dw.fact_stop_arrival` (35,905 rows) — Grain: *One bus arrival event at one physical stop during a trip***. Captures stop-sequence progression (`stop_seq`), scheduled versus actual timestamps, `delay_min`, `boarded`, and `alighted`, enabling stop-sequence delay curves and spatial boarding heatmaps.

### 7.3 Surrogate Keys & Sentinel Keys
All entity dimensions use warehouse-managed 4-byte integer `IDENTITY` surrogate primary keys (`route_key`, `stop_key`, `bus_key`, `driver_key`) while retaining OLTP natural keys (`route_id`, `stop_id`, `bus_id`, `driver_id`) for ETL lookup. Calendar and clock dimensions use human-readable integer smart keys: `date_key = YYYYMMDD` (e.g., `20260901`) and `time_key = HHMM` (`0..2359`), supplemented by sentinel key **`time_key = -1` (`'Unknown'`)** so unscheduled timetable stops maintain strict foreign-key referential integrity without dropping fact rows.

### 7.4 Slowly Changing Dimension (SCD) Strategy
- **SCD Type 2 on `dw.dim_driver` (`valid_from`, `valid_to`, `is_current`):** When a driver's name or phone number changes in `public.drivers`, overwriting in place (Type 1) would erase historical auditability. Instead, `dim_driver` closes the prior record (`valid_to = now()`, `is_current = false`) and inserts a new row with a fresh `driver_key` (`is_current = true`), enforced at the database level via a partial unique index `CREATE UNIQUE INDEX dim_driver_current_uidx ON dw.dim_driver(driver_id) WHERE is_current`. Historical trips link to the `driver_key` valid at `trips.started_at`.
- **SCD Type 1 (Overwrite) on `dw.dim_stop`, `dw.dim_route`, `dw.dim_bus`:** Standardizing a misspelled stop name (`Abid Markeet → Abid Market`) or refining an estimated coordinate is an error correction that should propagate uniformly across all historical charts.

---

## 8. ETL Process & Data Quality Audit

The ETL pipeline (`etl.py`, automated nightly via `run_etl.bat` and Windows Task Scheduler at 23:30) is structured around eight explicit transformation and loading rules.

```mermaid
flowchart TD
    START["Start ETL Run: Read MAX(last_trip_id) from dw.etl_log"] --> EXT1["Extract PostgreSQL public: routes, stops, route_stops, buses, drivers"]
    START --> EXT2["Extract Incremental Facts: finished trips & stop_events where trip_id > watermark"]
    START --> EXT3["Extract External CSV: uet_routes.csv (total_duration & notes)"]

    EXT1 --> TR1["Rule 1 & 2: Clean 52 Stop Names, Derive Lahore Areas & Merge 2 Duplicate Landmarks"]
    EXT1 --> TR3["Rule 3 & 4: Compute Haversine Route Length & Reconcile R18 / R02A Missing Times with CSV"]
    EXT3 --> TR3
    EXT1 --> TR5["Rule 5 & 6: Generate dim_date (153d) & dim_time (1441m) + Apply SCD Type 2 on dim_driver"]

    TR1 --> LD_DIM["Upsert Dimensions into schema dw"]
    TR3 --> LD_DIM
    TR5 --> LD_DIM

    LD_DIM --> TR7["Rule 7: Lookup Surrogate Keys (Temporal SCD2 Join), Map Unknown Schedules to time_key = -1, Compute Delays & Occupancy"]
    EXT2 --> TR7

    TR7 --> LD_FACT["Rule 8: Bulk Upsert fact_trip & fact_stop_arrival + Update dw.etl_log Watermark"]
    LD_FACT --> DQ["Run Automated Data Quality Audit (Counts, Nulls, 10 Orphan FK Joins)"]
```

### 8.1 Summary of Graded Transformation Rules
1. **Stop Name Cleaning & Area Classification:** Trims whitespace; standardizes transliterations (`Markeet → Market`, `Chongi/Chungi → Chungi`, `Gool/Gol Chakar → Gol Chakar`, `Puli/Pul → Pul`); applies acronym-aware Title Case (`UET`, `LESCO`, `H/S`, `R. A.`); formats blank stops as `'Unnamed Stop (R06-4)'`, `'Unnamed Stop (R15-4)'`, `'Unnamed Stop (R15-5)'`, `'Unnamed Stop (R15-7)'`; and classifies stops into 7 Lahore geographic corridors. **Result:** **52 stop names** standardized.
2. **Physical Stop Deduplication:** Detects stops sharing the same cleaned name on the same route or within `1.5 km` (excluding generic labels such as *School Stop*):
   - Merged **`Defence Mor`** (`stop_id 46 → 37`, appearing at both seq 1 and seq 10 on `R03`).
   - Merged **`Abid Market`** (`stop_id 188 → 116`, shared landmark across `R11` and `R18`).
   - Reduced `225` raw `public.stops` rows to **`223` unique physical stops** in `dw.dim_stop` while mapping **all `35,905` arrival events** cleanly to their canonical `stop_key`.
3. **Geodesic Route Length & Derived Measures:** Computes route distances along ordered stop sequences using the Haversine formula:

$$d = 2R \arcsin\left(\sqrt{\sin^2\left(\frac{\Delta\phi}{2}\right) + \cos\phi_1\cos\phi_2\sin^2\left(\frac{\Delta\lambda}{2}\right)}\right), \quad R = 6371\text{ km}$$

   and computes trip occupancy and punctuality indicators:

$$\text{Occupancy \%} = \frac{\text{passenger\_count}}{\text{capacity}} \times 100, \qquad \text{is\_late} = (\text{delay\_at\_end\_min} > 5.0)$$

4. **Multi-Source Schedule Reconciliation & Missing-Time Preservation:** Cross-references `public.routes` against `uet_routes.csv`. For **`R18`** (where `morning_arrival` is `NULL` in SQL), `etl.py` recovers `scheduled_duration_min = 40.0` from CSV `total_duration = '0:40'` (`schedule_status = 'Recovered from CSV'`). For **`R02A`** (missing `morning_start` and 17 stop times), rows are never dropped: `dim_route` flags `schedule_status = 'Unknown'` and `2,548` unscheduled morning fact rows link to sentinel `dim_time.time_key = -1` (`'Unknown'`).
5. **Calendar & Clock Generation:** Populates `153` days (`2026-08-01`..`2026-12-31`) in `dim_date` with `semester_week` (`1..16`), `is_holiday`, `is_exam_week`, and `is_rain_day`, plus `1,441` rows in `dim_time` (`Early Morning` `<07:00`, `Morning Peak` `07:00–08:00`, `Late Morning`, `Afternoon`, `Evening`, `Night`, and `Unknown`).
6. **SCD Type 2 Verification on `dim_driver`:** Tested live by updating `Driver 1`'s phone number to `'0300-4112233'` in `public.drivers` and re-running `etl.py`: row `driver_key = 1` was automatically closed (`valid_to = 2026-12-16`, `is_current = false`), preserving historical trip attribution, while `driver_key = 24` became the active version (`is_current = true`, `24` total rows for `23` drivers).
7. **Incremental Watermark Idempotency (`dw.etl_log`):** Run #1 advanced `last_trip_id` from `0 → 3318` (`3,315` trips + `35,905` stop arrivals = `39,220` fact rows). Immediate re-execution (Run #2) extracted **`0` rows** and loaded **`0` duplicates**.

### 8.2 Final Warehouse Data Quality Audit Results

| Warehouse Table / Audit Check | Verified Value | Notes |
|---|---:|---|
| `dw.dim_date` | 153 rows | Aug 1 – Dec 31, 2026 (`16` semester weeks, `10` rain days, `10` exam days) |
| `dw.dim_time` | 1,441 rows | `1,440` minutes (`00:00–23:59`) + sentinel `-1` (`'Unknown'`) |
| `dw.dim_route` | 23 rows | `21` Known, `1` Recovered from CSV (`R18`), `1` Unknown (`R02A`) |
| `dw.dim_stop` | 223 rows | `52` names cleaned; `2` duplicate physical stops merged |
| `dw.dim_bus` | 23 rows | `UET-01`..`UET-23` (`capacity = 50`) |
| `dw.dim_driver` | 24 rows | `23` active (`is_current = true`) + `1` historical SCD Type 2 row |
| `dw.fact_trip` | 3,315 rows | `3,312` simulated semester trips + `3` completed live GPS test trips |
| `dw.fact_stop_arrival` | 35,905 rows | All stop events preserved; `2,548` linked to `time_key = -1` |
| **Unexpected `NULL`s in required keys/measures** | **0** | Expected business `NULL`s: `1` (`R02A` duration), `69` (cancelled/no-event trip end delays) |
| **Orphan Foreign Keys (across all 10 star joins)** | **0** | 100% referential integrity verified |

---

## 9. Business Intelligence Dashboards & Actionable Insights

Power BI Desktop connects to schema `dw` via the read-only `powerbi_reader` role (with automated CSV export fallback `etl.py --export-csv`). All relationships are single-directional (`1 → *`) from conformed dimensions into `fact_trip` and `fact_stop_arrival`, with `dim_date` marked as the official Date Table.

### 9.1 Core DAX Measures & Verified Fleet Baseline

| KPI Measure | Unfiltered Semester Result | Business Meaning |
|---|---:|---|
| **Total Trips** | **3,315** | Completed (`3,249`) + Cancelled (`66`) trips |
| **Cancelled Trips** | **66** (`1.99%`) | Mid-route mechanical breakdowns |
| **On-Time %** | **58.6%** | Share of evaluated completed trips arriving with `delay_at_end_min <= 5.0` min |
| **Avg Delay (min)** | **6.22 min** | Mean arrival delay at the final terminal stop (`3.91 min` across all intermediate stops) |
| **Passengers** | **98,607** | Total student boardings across the semester |
| **Avg Occupancy %** | **59.9%** | Mean seat utilization across completed 50-seat bus runs |
| **Overcrowded Trips (>100%)** | **46 trips** | Runs exceeding 50 riders on board (peak observed load: `65` students = `130%`) |

> **[Screenshot Placeholder 2 – Power BI Page 1 (`Overview`) & Page 2 (`Delay Analysis`)]**  
> *Insert full-width screenshots of Power BI Page 1 (KPI cards, daily trip/passenger trend, On-Time % bar chart by route, Lahore stop bubble map) and Page 2 (weekday × direction delay chart, time-slot bar chart, rainy vs. dry combo chart, and stop-sequence delay growth curve).*

> **[Screenshot Placeholder 3 – Power BI Page 3 (`Route & Capacity`) & Page 4 (`Fleet & Drivers`)]**  
> *Insert full-width screenshots of Power BI Page 3 (occupancy by route, overcrowded trips by route, exam-week vs. normal-week ridership) and Page 4 (bus/driver scorecard, distance vs. delay scatter plot, and SCD Type 2 `dim_driver` audit table).*

### 9.2 Five Key Business Insights & Transport Office Recommendations

1. **Structurally Under-Scheduled Long Routes (`R03`, `R21`, `R16`, `R15`):**  
   - *Finding:* Routes **`R03`** (`13.50 min` avg terminal delay, **`0.0%` On-Time**) and **`R21`** (`12.76 min` delay, **`0.0%` On-Time**) failed to meet the 5-minute punctuality threshold on every single run of the semester, followed by **`R16`** (`9.62 min`, `9.9%` On-Time) and **`R15`** (`8.67 min`, `23.2%` On-Time).  
   - *Action:* Move morning first-stop departure **15 minutes earlier** on `R03` (`06:40 → 06:25`) and `R21` (`06:45 → 06:30`), and **10 minutes earlier** on `R15`/`R16`. Because delay reflects corridor traffic rather than driver negligence, timetable recalibration is required before using On-Time % for driver evaluation.

2. **Rainy-Day Traffic Collapse (`4×` Delay & `0%` Fleet Punctuality):**  
   - *Finding:* On dry weekdays, buses average **`4.37 min`** arrival delay with **`68.0%` On-Time** performance. Across the 10 rainy days, terminal delay quadruples to **`17.64 min`** and fleet-wide On-Time % collapses to **`0.0%`**.  
   - *Action:* Add a **"Rainy-Day Schedule Banner"** to `index.html` triggered by morning weather forecasts (shifting pickups 15 minutes earlier) and automate an official Transport Office email to academic departments requesting a 15-minute attendance grace period on wet mornings.

3. **Monday Morning & Friday Afternoon Congestion Peaks:**  
   - *Finding:* **Monday morning** arrival delay averages **`11.42 min`**—**`2.6×` higher** than Tuesday (`4.30 min`) or Wednesday (`4.39 min`) mornings—while **Friday afternoon** exhibits the worst return-trip delay (**`7.87 min`** vs. `~5.1 min` mid-week) due to Jummah and weekend intercity traffic on GT Road and Ring Road.  
   - *Action:* Institute a Monday-morning `-10 min` departure offset on arterial routes and shift Friday afternoon campus departure from `16:15` to `16:00` (or `16:30`) to clear campus gates ahead of peak weekend exit traffic.

4. **Exam-Week Surge Drives Over Half of All Fleet Overcrowding:**  
   - *Finding:* During the 2 exam weeks (10 days = `13.9%` of operating days), average load surges **`+30.7%`** from **`28.7` to `37.5` riders/trip** (`57.5% → 74.9%` occupancy), causing **`24` of the semester's `46` overcrowded trips (`52.2%`)**. Routes **`R15`** (`78.7%` avg occupancy, `8` overcrowded runs) and **`R11`** (`74.6%`, `7` overcrowded runs) experience the sharpest standing-room-only spikes.  
   - *Action:* Rather than buying permanent 50-seat buses that would run `<58%` full during regular teaching weeks, lease **2–3 short-term relief coasters** exclusively for the 10 Midterm and Final Exam days on corridors `R15`, `R11`, `R20`, and `R21`.

5. **Cumulative Along-Route Delay Crossing the Late Threshold at Stop 9–10:**  
   - *Finding:* Stop-level analysis (`fact_stop_arrival`) shows buses leave stop 1 nearly on time (**`1.65 min`** avg delay), but boarding dwell times and signal delays compound linearly to **`6.18+ min`** at the final stop, crossing the `5.0 min` late line around **stop 9–10** on routes with 12–21 stops.  
   - *Action:* Add `+1 min` schedule buffer every 3 stops on high-stop-count routes (`R18`, `R02A`, `R01`, `R03`, `R15`, `R20`) and consolidate adjacent low-ridership stops located `<400 m` apart.

---

## 10. Security Design

Because the web frontend is static HTML/JavaScript hosted publicly on Vercel without an intermediate Node/Python application server, database security is enforced directly inside PostgreSQL:

1. **Key Separation & `.gitignore` Hygiene:** Browser pages (`index.html`, `driver.html`) contain **only** the public Supabase publishable key (`sb_publishable_...`, mapped to PostgreSQL role `anon`). Privileged credentials (`SUPABASE_KEY` `service_role` and `DATABASE_URL`) reside strictly in local `.env`, excluded from Git via `.gitignore`.
2. **Row-Level Security (RLS) on All Operational Tables:** RLS is enabled across every table in `public`. Role `anon` holds `SELECT`-only policies on `routes`, `stops`, `route_stops`, `buses`, `route_assignments`, `trips`, and `bus_live_location`. Sensitive tables—**`drivers`** (containing phone numbers and `pin_hash`), **`gps_pings`** (raw breadcrumb history), and **`stop_events`**—have **zero** `anon` grants or policies, blocking browser scraping (`HTTP 401/403`).
3. **Zero-Backend `SECURITY DEFINER` RPCs with Bcrypt PINs:** Anonymous clients cannot `INSERT`, `UPDATE`, or `DELETE` any table directly. Instead, `driver.html` invokes three locked-down stored procedures (`driver_start_trip`, `driver_ping`, `driver_end_trip`) that:
   - Pin `SET search_path = ''` to prevent schema-hijacking attacks.
   - Verify the driver's PIN against `drivers.pin_hash` using `pgcrypto` bcrypt (`extensions.crypt(p_pin, d.pin_hash)`) with a 1-second `pg_sleep(1)` penalty on failed attempts to throttle brute-force guessing.
   - Enforce geographic bounding-box validation (`lat BETWEEN 31.0 AND 32.0`, `lon BETWEEN 73.8 AND 74.8` for Lahore) and clamp speed (`0..150 km/h`) so compromised clients cannot inject bogus coordinates outside Lahore.
   - Execute `REVOKE ALL FROM public, anon, authenticated` followed by `GRANT EXECUTE TO anon` solely on those three functions.
4. **Least-Privilege BI Role (`powerbi_reader`):** Schema `dw` is revoked from `public`, `anon`, and `authenticated`. Power BI connects via a dedicated login role `powerbi_reader` granted **only** `USAGE ON SCHEMA dw` and `SELECT` on `dw` tables—preventing BI users from modifying warehouse tables or reading private OLTP driver PIN hashes.

---

## 11. Limitations

1. **Interpolated Stop Coordinates (~58% of Route-Stops):** Only 85 of 252 route-stops (`33.7%`, plus 21 fixed UET terminals) matched OpenStreetMap Nominatim directly; the remaining 146 stop positions (`57.9%`) were linearly interpolated between neighboring stops. Consequently, polylines and Haversine distances (`route_length_km`) represent straight-line corridor approximations rather than turn-by-turn road network distances (notice `R21` has closely geocoded endpoints yielding an underestimated `3.82 km` chord length despite a 65-minute schedule).
2. **Simulated Semester History:** While the 23 routes, 252 stops, and morning/afternoon schedules are authentic UET data, the 72-day `stop_events` history was synthetically generated (`generate_history.py`) because actual multi-month operational logs do not yet exist.
3. **HTTP Polling & Foreground Browser Constraints:** `index.html` polls Supabase REST every 3 seconds rather than receiving WebSocket push events, and `driver.html` relies on the mobile browser staying open in the foreground (even with the Screen Wake Lock API, locking the phone or switching apps suspends HTML5 Geolocation).
4. **Shared Demo PIN Authentication:** For classroom demonstration, a test PIN (`1234`) was set across drivers; without individual driver logins and rate-limiting, anyone knowing the demo PIN could spoof a trip.

---

## 12. Future Work

1. **Dedicated OBD-II / ESP32 Hardware GPS Trackers:** Install low-cost ESP32 + NEO-6M GPS + GSM modules wired to bus ignition so telemetry streams continuously even without driver interaction, eliminating foreground mobile browser drop-offs.
2. **Supabase Realtime (WebSockets) & Road-Snapped Routing:** Replace 3-second REST polling in `index.html` with **Supabase Realtime** Postgres Change subscriptions for instant push updates, and snap route polylines/ETAs to actual Lahore road geometry via **OSRM (Open Source Routing Machine)**.
3. **Student QR / RFID Card Boarding Integration:** Scan UET student smart cards or QR codes upon boarding to capture true real-time `boarded`/`alighted` counts automatically into `public.stop_events`, replacing synthetic ridership estimates and enabling live *"Seats Available: 12/50"* indicators on the student map.
4. **Proactive Push / WhatsApp / SMS Delay Alerts:** Notify subscribed students automatically when their route's upstream delay exceeds 10 minutes or when the Wet-Weather Timetable Mode activates.
5. **Cloud-Scheduled ETL (`pg_cron` / GitHub Actions):** Migrate nightly scheduling from local Windows Task Scheduler to cloud GitHub Actions or Supabase `pg_cron` so warehouse refreshes run 24/7 independent of a local PC.

---

## 13. Conclusion

This project demonstrated how operational web engineering and classical Data Warehousing & Business Integration reinforce one another on a real campus problem at UET Lahore. Starting from raw, inconsistent timetable tables on the UET website, we built a secure, live cloud bus-tracking system (`index.html` + `driver.html` + Supabase RLS/RPCs on Vercel) that gives students immediate visibility into bus locations and ETAs at zero hardware cost. By pairing that operational database with a Python/`pandas` ETL pipeline (`etl.py`), a multi-grain Kimball Star Schema (`dw`), SCD Type 2 historical dimension tracking, and a 4-page Power BI analytical suite, raw daily movements were transformed into concrete operational policies—identifying the exact four routes needing 10–15 minute schedule shifts, quantifying the `4×` rainy-day delay penalty, and showing how targeted 2-week exam relief buses can eliminate over half of all student overcrowding at minimal cost.

---

---

# Part B – 10-Slide Presentation Outline (With Speaker Notes)

| Slide | Title | Key Visual / On-Slide Content (3–4 Bullets Max) | Speaker Talking Points (~45–60 s per slide) |
|---:|---|---|---|
| **1** | **UET Transport Live Tracking & BI Warehouse** | • Course: Data Warehousing & Business Integration (UET Lahore)<br>• Team / Roll No.<br>• Live Vercel URL + QR code so audience can open map on phones | Introduce the dual goal: solving today's student pain ("Where is my UET bus?") while giving the Transport Office a full Kimball Data Warehouse & Power BI decision system. |
| **2** | **The Problem at UET Lahore** | • 23 routes, 252 stops across Lahore — **static PDF timetable only**<br>• Students wait blindly during rain, breakdowns & Monday rush<br>• Transport Office has **zero historical data** on delays or overcrowding | Contrast operational blindness (students at roadside stops) with analytical blindness (management guessing schedules without data). |
| **3** | **End-to-End DWBI Architecture** | • *Embed System Architecture Mermaid Diagram*<br>• Hot Path: Phone GPS / Simulator $\rightarrow$ Supabase OLTP $\rightarrow$ Vercel Map<br>• Cold Path: Nightly Python/pandas ETL $\rightarrow$ `dw` Star Schema $\rightarrow$ Power BI | Walk left-to-right: one PostgreSQL cloud project cleanly separated into `public` (3NF OLTP) and `dw` (Star Schema), zero paid servers. |
| **4** | **Multi-Source Data & Real-World Messiness** | • Source 1: UET Website (`23` routes, `252` route-stops)<br>• Source 2: OpenStreetMap Nominatim (`85` found, `21` UET fixed, `146` interpolated)<br>• Source 3 & 4: Live GPS pings + Semester history (`72` school days, `3,315` trips)<br>• Messy data found: `52` inconsistent spellings, `4` unnamed stops, `18` blank times (`R02A`, `R18`), loop duplicates (`Defence Mor` twice on `R03`) | Highlight that real UET data wasn't clean—showing these anomalies proves genuine data integration work. |
| **5** | **Live Operational System & Zero-Backend Security** | • Screenshots of `index.html` (3 s Leaflet map + ETA) & `driver.html` (5 s phone GPS + Wake Lock)<br>• RLS locks down `drivers`, `gps_pings`, `stop_events`<br>• 3 `SECURITY DEFINER` RPC functions check **bcrypt PIN** (`pgcrypto`) + **Lahore GPS bounds** | Explain how a static Vercel site safely writes GPS without exposing any secret key in browser JS. |
| **6** | **Data Warehouse Design (Fact Constellation)** | • *Embed Star Schema Diagram*<br>• 6 Dimensions (`dim_date`, `dim_time`, `dim_route`, `dim_stop`, `dim_bus`, `dim_driver` **SCD Type 2**)<br>• 2 Fact Grains: `fact_trip` (`3,315` rows) & `fact_stop_arrival` (`35,905` rows) | Explain *why* two fact tables are needed (avoiding fan traps between trip occupancy and per-stop boarding) and show `Driver 1`'s 2-row SCD Type 2 history. |
| **7** | **Python + `pandas` ETL & Data Quality Audit** | • 8 Transformation Rules (`Markeet→Market`, Haversine km, `R18` `40m` recovered from CSV, `R02A` mapped to `time_key = -1 'Unknown'` with **0 rows dropped**)<br>• Incremental watermark table `dw.etl_log` (`Run #2 loaded 0 duplicates`)<br>• Audit table: **0 unexpected NULLs · 0 orphan FKs across 10 joins** | Emphasize idempotency, multi-source reconciliation (`public.routes` + `uet_routes.csv`), and automated nightly Windows Task Scheduler execution. |
| **8** | **Power BI Dashboards (4 Analytical Pages)** | • 2×2 screenshot grid: *Overview*, *Delay Analysis*, *Route & Capacity*, *Fleet & Drivers*<br>• Baseline KPIs: `3,315` Trips · `58.6%` On-Time · `6.22m` Avg Delay · `98,607` Riders · `46` Overcrowded Trips | Briefly orient the audience to the conformed slicers (*Date*, *Route*, *Direction*) and DAX KPI cards before diving into findings. |
| **9** | **5 Key Insights & Recommendations for UET** | • **`R03` & `R21` = `0%` On-Time** (`13.5m` / `12.8m` delay) $\rightarrow$ *Shift departure 15 min earlier*<br>• **Rainy days = `4×` delay** (`17.64m` vs `4.37m`) $\rightarrow$ *Wet-weather alert + 15m grace*<br>• **Monday AM = `11.42m`** (`2.6×` Tue/Wed) $\rightarrow$ *Monday `-10m` early start*<br>• **Exam weeks = `+30.7%` riders & `52%` of overcrowding** $\rightarrow$ *Charter 2–3 exam relief buses on `R15`/`R11`*<br>• **Delay crosses `5m` at Stop 9–10** $\rightarrow$ *Add `+1m` buffer every 3 stops* | Connect every chart pattern directly to a low-cost administrative decision the UET Transport Office can implement tomorrow. |
| **10** | **Limitations, Future Work & Live Demo** | • Current limits: `57.9%` interpolated coords, simulated history, foreground browser GPS<br>• Next steps: ESP32 hardware GPS, Supabase Realtime WebSockets, Student QR card boarding<br>• **Transition to 3-Minute Live Demo** | Be honest about engineering trade-offs, then pivot smoothly into the live demonstration. |

---

# Part C – Timed 3-Minute Live Demo Script

### Before You Walk Up to Present (60-Second Prep Checklist)
1. **Laptop Terminal:** Open PowerShell in `D:\Fleet-management` with this command typed and ready (don't press Enter yet):
   ```powershell
   python simulator.py --routes R01,R05,R13 --speed 20
   ```
   *(Leave **`UET-04` / `R03`** out of the simulator so you can drive `UET-04` live from your phone without collision!)*
2. **Laptop Browser Tab 1:** Open your **Vercel Student Map** (`https://<your-app>.vercel.app/`).
3. **Smartphone Browser:** Open **`https://<your-app>.vercel.app/driver.html`**, select **`UET-04 – R03 (Defence Mor)`**, type PIN **`1234`**, select **Morning**, ready to tap **▶ Start Trip**.
4. **Power BI Desktop:** Open `uet_transport_bi.pbix` on **Page 1 (`Overview`)** with no filters applied.

---

### Minute-by-Minute Live Script

#### `[0:00 – 0:45]` 1. Simulator + Live Student Map (45 sec)
- **Do:** Show the Vercel Student Map (`index.html`) on the projector ("No buses on the road right now"). Alt-Tab to PowerShell and press **Enter** on `python simulator.py --routes R01,R05,R13 --speed 20`. Switch back to the browser.
- **Say:** *"Here is our public Vercel website using only Supabase's read-only publishable key. I've just started three simulated UET buses—Routes 1, 5, and 13. Within 3 seconds they appear live across Lahore. Clicking `UET-01` shows its current speed, next scheduled stop, and live ETA, and filtering the dropdown to Route 1 highlights all 14 stops along Ring Road to UET."*
- **Do:** Set the route dropdown back to **All routes**.

#### `[0:45 – 1:35]` 2. Real Smartphone GPS via Secure RPC (50 sec)
- **Do:** Hold up your phone showing `/driver.html` (`UET-04`, PIN `1234`) and tap **▶ Start Trip** (tap *Allow Location* if prompted). Walk a few steps near the podium/window while pointing to the laptop screen.
- **Say:** *"No backend server is running—when I tap Start Trip on my phone, the browser calls a PostgreSQL `SECURITY DEFINER` stored procedure that verifies my bcrypt-hashed PIN and checks that my coordinates are inside Lahore. Notice the Screen Wake Lock keeps my phone awake, pings send at most every 5 seconds, and right here on the projector **`UET-04`** just appeared live at our exact campus coordinates! Watch what happens when I tap **End Trip** on my phone…"*
- **Do:** Tap **■ End Trip → OK** on your phone. Point out `UET-04` disappearing cleanly from the live student map within 3 seconds. Press `Ctrl+C` in PowerShell to stop the simulator cleanly.

#### `[1:35 – 3:00]` 3. Data Warehouse & Power BI Insights (85 sec)
- **Do:** Switch to **Power BI Desktop — Page 1 (`Overview`)**.
- **Say:** *"Live tracking solves today's commute, while our Kimball Star Schema warehouse in schema `dw`—loaded incrementally by `etl.py`—solves long-term planning across 3,315 semester trips and 35,905 stop arrivals. Fleet-wide On-Time arrival is 58.6%, but look at the On-Time % bar chart: long routes **R03 and R21 are at 0% on-time**, proving their static morning departure times need a 15-minute shift."*
- **Do:** Click **Page 2 (`Delay Analysis`)**.
- **Say:** *"On Page 2, slicing delays reveals three clear operational patterns: **Monday mornings** average 11.4 minutes delay—more than double Tuesday or Wednesday; **10 rainy days** quadruple terminal delay from 4.4 minutes to **17.6 minutes**; and the bottom line chart proves buses start stop 1 nearly on schedule at 1.65 minutes delay, crossing the 5-minute late threshold around **stop 9 to 10**."*
- **Do:** Click **Page 3 (`Route & Capacity`)**, then briefly flash **Page 4 (`Fleet & Drivers`)**.
- **Say:** *"Finally, Page 3 shows average ridership jumps **31% during the two exam weeks**, causing **24 of our 46 overcrowded trips**—meaning UET only needs 2 to 3 chartered relief buses on Routes 15 and 11 during exam weeks rather than buying year-round buses. And on Page 4, alongside our bus scorecard, you can see our **SCD Type 2 `dim_driver` table** preserving both the closed historical record and updated active record for Driver 1. Thank you—happy to take questions!"*
