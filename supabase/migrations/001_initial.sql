-- ============================================================
-- Analytiqa — Initial Schema
-- Run this in Supabase SQL Editor
-- ============================================================

-- Enable UUID extension
create extension if not exists "uuid-ossp";

-- ── USERS (extends Supabase auth.users) ─────────────────────
create table public.users (
  id uuid primary key references auth.users(id) on delete cascade,
  email text unique not null,
  full_name text,
  avatar_url text,
  plan text not null default 'free' check (plan in ('free', 'pro')),
  analyses_used_this_month integer not null default 0,
  paddle_customer_id text,
  paddle_subscription_id text,
  plan_expires_at timestamptz,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

-- Auto-create user profile on signup
create or replace function public.handle_new_user()
returns trigger as $$
begin
  insert into public.users (id, email, full_name, avatar_url)
  values (
    new.id,
    new.email,
    coalesce(new.raw_user_meta_data->>'full_name', split_part(new.email, '@', 1)),
    new.raw_user_meta_data->>'avatar_url'
  );
  return new;
end;
$$ language plpgsql security definer;

create trigger on_auth_user_created
  after insert on auth.users
  for each row execute procedure public.handle_new_user();

-- Reset monthly analysis count (call via pg_cron or external cron)
create or replace function public.reset_monthly_analyses()
returns void as $$
begin
  update public.users set analyses_used_this_month = 0;
end;
$$ language plpgsql security definer;

-- ── PROJECTS ─────────────────────────────────────────────────
create table public.projects (
  id uuid primary key default uuid_generate_v4(),
  user_id uuid not null references public.users(id) on delete cascade,
  name text not null,
  description text,
  is_demo boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index idx_projects_user_id on public.projects(user_id);

-- ── DATASETS ─────────────────────────────────────────────────
create table public.datasets (
  id uuid primary key default uuid_generate_v4(),
  project_id uuid not null references public.projects(id) on delete cascade,
  name text not null,
  file_path text not null,
  file_type text not null check (file_type in ('csv', 'xlsx', 'xls', 'sav', 'dta')),
  file_size_bytes integer,
  column_metadata jsonb,
  row_count integer,
  created_at timestamptz not null default now()
);

create index idx_datasets_project_id on public.datasets(project_id);

-- ── ANALYSES ─────────────────────────────────────────────────
create table public.analyses (
  id uuid primary key default uuid_generate_v4(),
  project_id uuid not null references public.projects(id) on delete cascade,
  dataset_id uuid not null references public.datasets(id) on delete cascade,
  name text,
  question text not null,
  recommended_approach text,
  analysis_type text,
  generated_code text,
  result_summary text,
  result_raw jsonb,
  charts jsonb,
  assumption_warnings jsonb,
  pinned boolean not null default false,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create index idx_analyses_project_id on public.analyses(project_id);
create index idx_analyses_dataset_id on public.analyses(dataset_id);
create index idx_analyses_pinned on public.analyses(project_id, pinned);

-- ── MESSAGES (multi-turn follow-up) ──────────────────────────
create table public.messages (
  id uuid primary key default uuid_generate_v4(),
  analysis_id uuid not null references public.analyses(id) on delete cascade,
  role text not null check (role in ('user', 'assistant')),
  content text not null,
  created_at timestamptz not null default now()
);

create index idx_messages_analysis_id on public.messages(analysis_id);

-- ── LITERATURE RESULTS ────────────────────────────────────────
create table public.literature_results (
  id uuid primary key default uuid_generate_v4(),
  analysis_id uuid not null references public.analyses(id) on delete cascade,
  title text,
  authors jsonb,
  abstract_snippet text,
  doi text,
  publication_year integer,
  relevance_score float,
  open_alex_id text,
  created_at timestamptz not null default now()
);

create index idx_literature_analysis_id on public.literature_results(analysis_id);

-- ── ROW LEVEL SECURITY ────────────────────────────────────────
alter table public.users enable row level security;
alter table public.projects enable row level security;
alter table public.datasets enable row level security;
alter table public.analyses enable row level security;
alter table public.messages enable row level security;
alter table public.literature_results enable row level security;

-- Users: can only see/edit own profile
create policy "users_own" on public.users for all using (auth.uid() = id);

-- Projects: own only
create policy "projects_own" on public.projects for all using (auth.uid() = user_id);

-- Datasets: via project ownership
create policy "datasets_own" on public.datasets for all using (
  exists (select 1 from public.projects where id = datasets.project_id and user_id = auth.uid())
);

-- Analyses: via project ownership
create policy "analyses_own" on public.analyses for all using (
  exists (select 1 from public.projects where id = analyses.project_id and user_id = auth.uid())
);

-- Messages: via analysis → project ownership
create policy "messages_own" on public.messages for all using (
  exists (
    select 1 from public.analyses a
    join public.projects p on p.id = a.project_id
    where a.id = messages.analysis_id and p.user_id = auth.uid()
  )
);

-- Literature: via analysis → project ownership
create policy "literature_own" on public.literature_results for all using (
  exists (
    select 1 from public.analyses a
    join public.projects p on p.id = a.project_id
    where a.id = literature_results.analysis_id and p.user_id = auth.uid()
  )
);

-- ── STORAGE BUCKET ────────────────────────────────────────────
-- Run this separately in Supabase dashboard → Storage → New bucket
-- Bucket name: datasets
-- Public: false
-- File size limit: 52428800 (50MB for pro), enforce in API

-- ── UPDATED_AT TRIGGER ────────────────────────────────────────
create or replace function public.set_updated_at()
returns trigger as $$
begin
  new.updated_at = now();
  return new;
end;
$$ language plpgsql;

create trigger set_users_updated_at before update on public.users
  for each row execute procedure public.set_updated_at();
create trigger set_projects_updated_at before update on public.projects
  for each row execute procedure public.set_updated_at();
create trigger set_analyses_updated_at before update on public.analyses
  for each row execute procedure public.set_updated_at();
