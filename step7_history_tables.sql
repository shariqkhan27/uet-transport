-- =====================================================================
-- Step 7 - Tables for historical data (run once in Supabase SQL Editor)
--
-- stop_events : one row each time a bus arrives at a stop
--               (scheduled vs actual time, passengers boarded / alighted)
-- trips.passenger_count : total passengers carried on the trip
-- trips.is_simulated    : true for rows made by generate_history.py,
--                         so "--reset" can delete ONLY generated history
-- =====================================================================

alter table public.trips add column if not exists passenger_count int;
alter table public.trips add column if not exists is_simulated boolean not null default false;

create table if not exists public.stop_events (
  event_id       bigserial primary key,
  trip_id        int         not null references public.trips(trip_id) on delete cascade,
  route_id       int         not null references public.routes(route_id),
  stop_id        int         not null references public.stops(stop_id),
  stop_seq       int         not null,
  scheduled_time timestamptz not null,
  actual_time    timestamptz not null,
  boarded        int         not null default 0,
  alighted       int         not null default 0
);

create index if not exists stop_events_trip_idx  on public.stop_events(trip_id);
create index if not exists stop_events_route_idx on public.stop_events(route_id, scheduled_time);
create index if not exists trips_sim_idx         on public.trips(is_simulated) where is_simulated;

-- Security: RLS on, no policy for anon => the website cannot read it
-- (history is only for the warehouse/ETL, which uses the secret key / direct DB login).
alter table public.stop_events enable row level security;

-- New tables get NO API privileges automatically in this project -> grant explicitly.
grant select, insert, update, delete on public.stop_events to service_role;
grant usage, select on sequence public.stop_events_event_id_seq to service_role;

notify pgrst, 'reload schema';

-- check
select column_name, data_type from information_schema.columns
where table_schema = 'public' and table_name = 'stop_events' order by ordinal_position;

