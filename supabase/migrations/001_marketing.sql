-- Marketing agent tables in the-sports-mattress Supabase project.
-- The agent writes with the service-role key (bypasses RLS). The dashboard reads with the public anon key,
-- so anon may SELECT posts and plans (all public content anyway) but never tokens.

create table if not exists public.marketing_posts (
  id          bigint generated always as identity primary key,
  created_at  timestamptz not null default now(),
  platform    text not null check (platform in ('x','reddit','facebook','instagram','tiktok','blog')),
  status      text not null check (status in ('posted','failed','skipped')),
  title       text,
  body        text,
  url         text,
  external_id text,
  image_url   text,
  error       text,
  season      int,
  nfl_week    int,
  theme       text
);
create index if not exists marketing_posts_platform_created on public.marketing_posts (platform, created_at desc);

create table if not exists public.marketing_plans (
  week_start  date primary key,
  created_at  timestamptz not null default now(),
  season      int,
  nfl_week    int,
  plan        jsonb not null
);

-- OAuth tokens that rotate (TikTok refresh tokens). Service role only: RLS on, no policies.
create table if not exists public.marketing_tokens (
  platform    text primary key,
  data        jsonb not null,
  updated_at  timestamptz not null default now()
);

alter table public.marketing_posts  enable row level security;
alter table public.marketing_plans  enable row level security;
alter table public.marketing_tokens enable row level security;

drop policy if exists "dashboard reads posts" on public.marketing_posts;
create policy "dashboard reads posts" on public.marketing_posts for select to anon, authenticated using (true);
drop policy if exists "dashboard reads plans" on public.marketing_plans;
create policy "dashboard reads plans" on public.marketing_plans for select to anon, authenticated using (true);

-- Public bucket for post images (Instagram and Facebook fetch images by URL).
insert into storage.buckets (id, name, public) values ('marketing', 'marketing', true)
on conflict (id) do nothing;
