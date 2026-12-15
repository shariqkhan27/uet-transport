-- =====================================================================
-- Step 6 - Driver page backend
-- Run ONCE in Supabase: SQL Editor -> New query -> paste -> Run.
--
-- Idea: the driver page only has the publishable (anon) key, and anon is
-- NOT allowed to write to any table. So instead of opening the tables, we
-- create 4 small functions. Each one first checks "bus number + PIN" and
-- only then writes. They run as SECURITY DEFINER (with the owner's rights),
-- so the driver can do exactly these 4 things and nothing else.
--
-- The LAST statement creates a new random 6-digit PIN for every driver and
-- shows them in the results table. Save that table (Export -> CSV) - PINs
-- are stored only as bcrypt hashes and cannot be read back later.
-- Running this file again creates NEW PINs.
-- =====================================================================

-- bcrypt hashing (crypt / gen_salt). Supabase keeps extensions in schema "extensions".
create extension if not exists pgcrypto with schema extensions;

-- PIN hash lives in the private drivers table (anon cannot read drivers)
alter table public.drivers add column if not exists pin_hash text;

-- helper schema that is NOT exposed through the API
create schema if not exists private;
revoke all on schema private from public, anon, authenticated;

-- ---------------------------------------------------------------------
-- Helper: check bus number + PIN. Returns the bus, driver and route.
-- ---------------------------------------------------------------------
create or replace function private.check_driver(
  p_bus_number text, p_pin text,
  out bus_id bigint, out driver_id bigint, out route_id bigint)
language plpgsql
set search_path = ''
as $$
begin
  select b.bus_id, d.driver_id, ra.route_id
    into bus_id, driver_id, route_id
  from public.buses b
  join public.route_assignments ra on ra.bus_id = b.bus_id
  join public.drivers d            on d.driver_id = ra.driver_id
  where b.bus_number = p_bus_number
    and d.pin_hash is not null
    and d.pin_hash = extensions.crypt(p_pin, d.pin_hash);

  if not found then
    perform pg_sleep(1);                       -- slows down PIN guessing
    raise exception 'Wrong bus or PIN';
  end if;
end $$;
revoke all on function private.check_driver(text, text) from public, anon, authenticated;

-- ---------------------------------------------------------------------
-- 1) Login: returns driver name, route, and a running trip (to resume)
-- ---------------------------------------------------------------------
create or replace function public.driver_login(p_bus_number text, p_pin text)
returns json
language plpgsql security definer
set search_path = ''
as $$
declare
  v record;
  result json;
begin
  select * into v from private.check_driver(p_bus_number, p_pin);

  select json_build_object(
           'driver_name', d.full_name,
           'bus_number',  p_bus_number,
           'route_id',    v.route_id,
           'route_code',  r.route_code,
           'first_stop',  r.first_stop,
           'last_stop',   r.last_stop,
           'trip_id',     t.trip_id,        -- null if no trip is running
           'direction',   t.direction)
    into result
  from public.drivers d
  join public.routes r on r.route_id = v.route_id
  left join lateral (
         select tr.trip_id, tr.direction from public.trips tr
         where tr.bus_id = v.bus_id and tr.status = 'running'
         order by tr.started_at desc limit 1) t on true
  where d.driver_id = v.driver_id;

  return result;
end $$;

-- ---------------------------------------------------------------------
-- 2) Start trip: closes any old running trip of this bus, creates a new one
-- ---------------------------------------------------------------------
create or replace function public.driver_start_trip(p_bus_number text, p_pin text, p_direction text)
returns bigint
language plpgsql security definer
set search_path = ''
as $$
declare
  v record;
  new_trip bigint;
begin
  if p_direction not in ('morning', 'afternoon') then
    raise exception 'Direction must be morning or afternoon';
  end if;
  select * into v from private.check_driver(p_bus_number, p_pin);

  update public.trips set status = 'cancelled', ended_at = now()
   where bus_id = v.bus_id and status = 'running';
  delete from public.bus_live_location where bus_id = v.bus_id;

  insert into public.trips (route_id, bus_id, driver_id, direction, started_at, status)
  values (v.route_id, v.bus_id, v.driver_id, p_direction, now(), 'running')
  returning trip_id into new_trip;

  return new_trip;
end $$;

-- ---------------------------------------------------------------------
-- 3) Ping: save one GPS position (history + live table)
-- ---------------------------------------------------------------------
create or replace function public.driver_ping(
  p_bus_number text, p_pin text, p_trip_id bigint,
  p_lat double precision, p_lon double precision, p_speed_kmh double precision default 0)
returns void
language plpgsql security definer
set search_path = ''
as $$
declare
  v record;
  spd numeric := round(least(greatest(coalesce(p_speed_kmh, 0), 0), 150)::numeric, 1);
begin
  select * into v from private.check_driver(p_bus_number, p_pin);

  if not exists (select 1 from public.trips
                 where trip_id = p_trip_id and bus_id = v.bus_id and status = 'running') then
    raise exception 'Trip % is not running for this bus', p_trip_id;
  end if;
  if p_lat is null or p_lon is null or p_lat not between -90 and 90 or p_lon not between -180 and 180 then
    raise exception 'Invalid coordinates';
  end if;

  insert into public.gps_pings (trip_id, bus_id, lat, lon, speed_kmh, recorded_at)
  values (p_trip_id, v.bus_id, round(p_lat::numeric, 6), round(p_lon::numeric, 6), spd, now());

  insert into public.bus_live_location (bus_id, trip_id, lat, lon, speed_kmh, updated_at)
  values (v.bus_id, p_trip_id, round(p_lat::numeric, 6), round(p_lon::numeric, 6), spd, now())
  on conflict (bus_id) do update
    set trip_id = excluded.trip_id, lat = excluded.lat, lon = excluded.lon,
        speed_kmh = excluded.speed_kmh, updated_at = excluded.updated_at;
end $$;

-- ---------------------------------------------------------------------
-- 4) End trip: mark completed (or cancelled) and remove from live map
-- ---------------------------------------------------------------------
create or replace function public.driver_end_trip(
  p_bus_number text, p_pin text, p_trip_id bigint, p_status text default 'completed')
returns void
language plpgsql security definer
set search_path = ''
as $$
declare
  v record;
begin
  if p_status not in ('completed', 'cancelled') then
    raise exception 'Status must be completed or cancelled';
  end if;
  select * into v from private.check_driver(p_bus_number, p_pin);

  update public.trips set status = p_status, ended_at = now()
   where trip_id = p_trip_id and bus_id = v.bus_id and status = 'running';
  delete from public.bus_live_location where bus_id = v.bus_id;
end $$;

-- ---------------------------------------------------------------------
-- Permissions: new functions get NO API rights in this project -> grant them.
-- ---------------------------------------------------------------------
revoke all on function public.driver_login(text, text)                                     from public;
revoke all on function public.driver_start_trip(text, text, text)                          from public;
revoke all on function public.driver_ping(text, text, bigint, double precision, double precision, double precision) from public;
revoke all on function public.driver_end_trip(text, text, bigint, text)                    from public;

grant execute on function public.driver_login(text, text)                                  to anon, authenticated, service_role;
grant execute on function public.driver_start_trip(text, text, text)                       to anon, authenticated, service_role;
grant execute on function public.driver_ping(text, text, bigint, double precision, double precision, double precision) to anon, authenticated, service_role;
grant execute on function public.driver_end_trip(text, text, bigint, text)                 to anon, authenticated, service_role;

-- tell the API to pick up the new functions right away
notify pgrst, 'reload schema';

-- ---------------------------------------------------------------------
-- Create a random 6-digit PIN for every driver and SHOW them once.
-- Save this result (Export -> CSV). Do NOT commit it to GitHub.
-- ---------------------------------------------------------------------
with new_pins as (
  select driver_id, lpad(floor(random() * 1000000)::int::text, 6, '0') as pin
  from public.drivers
), upd as (
  update public.drivers d
     set pin_hash = extensions.crypt(n.pin, extensions.gen_salt('bf'))
    from new_pins n
   where d.driver_id = n.driver_id
  returning d.driver_id
)
select b.bus_number, r.route_code, d.full_name, n.pin
from new_pins n
join upd u                     on u.driver_id = n.driver_id
join public.drivers d          on d.driver_id = n.driver_id
left join public.route_assignments ra on ra.driver_id = n.driver_id
left join public.buses b       on b.bus_id = ra.bus_id
left join public.routes r      on r.route_id = ra.route_id
order by b.bus_number nulls last;

