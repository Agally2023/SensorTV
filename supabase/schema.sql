create table if not exists public.motion_events (
  id bigint generated always as identity primary key,
  created_at timestamptz not null default now(),
  source text not null check (source in ('camera', 'wifi')),
  score double precision not null
);
alter table public.motion_events enable row level security;
revoke all on public.motion_events from anon, authenticated;
grant insert on public.motion_events to anon;
create policy "app can insert" on public.motion_events for insert to anon with check (true);
