-- =====================================================================
-- Step 6 - Driver page backend (3 secure functions)
-- Run in Supabase: SQL Editor -> New query -> paste ALL -> Run.
-- Safe to run again.
--
-- Why functions? The driver page only has the publishable (anon) key and
-- anon may NOT write to any table (RLS). So the page calls these functions
-- through Supabase RPC (/rest/v1/rpc/<name>). Each function checks the PIN
-- first and runs as SECURITY DEFINER (with the owner's rights), so a driver
-- can only start/ping/end their own trip - nothing else.
-- =====================================================================

-- pgcrypto gives crypt() + gen_salt() for bcrypt PIN hashes (Supabase keeps it in schema "extensions")
create extension if not exists pgcrypto with schema extensions;

-- PIN hash lives in the private drivers table (anon cannot read drivers)
alter table public.drivers add column if not exists pin_hash text;

-- remove functions from an earlier version of this step (if any)
drop function if exists public.driver_login(text, text);
drop function if exists public.driver_start_trip(text, text, text);
drop function if exists public.driver_ping(text, text, bigint, double precision, double precision, double precision);
drop function if exists public.driver_end_trip(text, text, bigint, text);
drop function if exists public.driver_ping(int, text, numeric, numeric, numeric);
drop function if exists public.driver_end_trip(int, text);
drop function if exists private.check_driver(text, text);
drop schema if exists private;

-- ---------------------------------------------------------------------
-- 1) Start trip: bus number + PIN -> new trip_id
-- ---------------------------------------------------------------------
create or replace function public.driver_start_trip(p_bus_number text, p_pin text, p_direction text)
returns int
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_bus_id    int;
  v_route_id  int;
  v_driver_id int;
  v_trip_id   int;
begin
  if p_direction is null or p_direction not in ('morning', 'afternoon') then
    raise exception 'Direction must be morning or afternoon';
  end if;

  -- bus -> its route and driver (route_assignments), and check the driver's PIN
  select b.bus_id, ra.route_id, ra.driver_id
    into v_bus_id, v_route_id, v_driver_id
  from public.buses b
  join public.route_assignments ra on ra.bus_id = b.bus_id
  join public.drivers d            on d.driver_id = ra.driver_id
  where b.bus_number = p_bus_number
    and p_pin is not null
    and d.pin_hash is not null
    and d.pin_hash = extensions.crypt(p_pin, d.pin_hash);

  if v_bus_id is null then
    perform pg_sleep(1);                         -- slows down PIN guessing
    raise exception 'Wrong bus or PIN';
  end if;

  -- close any trip this bus still has open (e.g. phone died, simulator)
  update public.trips set status = 'cancelled', ended_at = now()
   where bus_id = v_bus_id and status = 'running';
  delete from public.bus_live_location where bus_id = v_bus_id;

  insert into public.trips (route_id, bus_id, driver_id, direction, started_at, status)
  values (v_route_id, v_bus_id, v_driver_id, p_direction, now(), 'running')
  returning trip_id into v_trip_id;

  return v_trip_id;
end $$;

-- ---------------------------------------------------------------------
-- 2) Ping: save one GPS position (history table + live table)
-- ---------------------------------------------------------------------
create or replace function public.driver_ping(p_trip_id int, p_pin text,
                                              p_lat numeric, p_lon numeric, p_speed numeric)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_bus_id int;
  v_speed  numeric := round(least(greatest(coalesce(p_speed, 0), 0), 150), 1);  -- 0..150 km/h
begin
  if p_lat is null or p_lon is null
     or p_lat not between 31.0 and 32.0 or p_lon not between 73.8 and 74.8 then
    raise exception 'Position is outside the Lahore area';
  end if;

  -- the PIN must belong to the driver of this trip, and the trip must be running
  select t.bus_id into v_bus_id
  from public.trips t
  join public.drivers d on d.driver_id = t.driver_id
  where t.trip_id = p_trip_id
    and t.status = 'running'
    and p_pin is not null
    and d.pin_hash is not null
    and d.pin_hash = extensions.crypt(p_pin, d.pin_hash);

  if v_bus_id is null then
    perform pg_sleep(1);
    raise exception 'Trip is not running or wrong PIN';
  end if;

  insert into public.gps_pings (trip_id, bus_id, lat, lon, speed_kmh, recorded_at)
  values (p_trip_id, v_bus_id, round(p_lat, 6), round(p_lon, 6), v_speed, now());

  insert into public.bus_live_location (bus_id, trip_id, lat, lon, speed_kmh, updated_at)
  values (v_bus_id, p_trip_id, round(p_lat, 6), round(p_lon, 6), v_speed, now())
  on conflict (bus_id) do update
    set trip_id = excluded.trip_id, lat = excluded.lat, lon = excluded.lon,
        speed_kmh = excluded.speed_kmh, updated_at = excluded.updated_at;
end $$;

-- ---------------------------------------------------------------------
-- 3) End trip: mark completed and remove the bus from the live map
-- ---------------------------------------------------------------------
create or replace function public.driver_end_trip(p_trip_id int, p_pin text)
returns void
language plpgsql
security definer
set search_path = ''
as $$
declare
  v_bus_id int;
  v_status text;
begin
  select t.bus_id, t.status into v_bus_id, v_status
  from public.trips t
  join public.drivers d on d.driver_id = t.driver_id
  where t.trip_id = p_trip_id
    and p_pin is not null
    and d.pin_hash is not null
    and d.pin_hash = extensions.crypt(p_pin, d.pin_hash);

  if v_bus_id is null then
    perform pg_sleep(1);
    raise exception 'Trip not found or wrong PIN';
  end if;

  if v_status = 'running' then
    update public.trips set status = 'completed', ended_at = now() where trip_id = p_trip_id;
  end if;
  delete from public.bus_live_location where bus_id = v_bus_id;
end $$;

-- ---------------------------------------------------------------------
-- Permissions: nobody by default, then ONLY anon may call the 3 functions
-- (new functions get no API rights automatically in this project)
-- ---------------------------------------------------------------------
revoke all on function public.driver_start_trip(text, text, text)                from public, anon, authenticated;
revoke all on function public.driver_ping(int, text, numeric, numeric, numeric)  from public, anon, authenticated;
revoke all on function public.driver_end_trip(int, text)                         from public, anon, authenticated;

grant execute on function public.driver_start_trip(text, text, text)               to anon;
grant execute on function public.driver_ping(int, text, numeric, numeric, numeric) to anon;
grant execute on function public.driver_end_trip(int, text)                        to anon;

-- make the API see the new functions immediately
notify pgrst, 'reload schema';

-- =====================================================================
-- TEST PINs - FOR THE DEMO ONLY
-- Every driver gets PIN 1234. Only the bcrypt hash is stored, never "1234".
-- This is NOT secure for real use (everyone knows the PIN, so anyone could
-- send fake positions for any bus). In a real system each driver would get
-- a personal random PIN or a Supabase Auth login.
-- To give one driver a different PIN:
--   update public.drivers set pin_hash = extensions.crypt('5678', extensions.gen_salt('bf'))
--   where driver_id = 3;
-- =====================================================================
update public.drivers set pin_hash = extensions.crypt('1234', extensions.gen_salt('bf'));

-- check: every driver should show has_pin = true
select d.driver_id, d.full_name, b.bus_number, r.route_code, d.pin_hash is not null as has_pin
from public.drivers d
left join public.route_assignments ra on ra.driver_id = d.driver_id
left join public.buses b  on b.bus_id = ra.bus_id
left join public.routes r on r.route_id = ra.route_id
order by d.driver_id;
