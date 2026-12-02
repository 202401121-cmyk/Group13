-- US-37 (D-110): a read-only share link for a saved search.
--
-- The signed-in owner of a saved search can make a link that anyone may open without an account, and turn it off.
-- The link holds a random 128-bit token. Only its sha256 hash is stored here, never the token itself, with when the
-- link was made and when it stops working (30 days later). One link per search: a new one replaces the old. Turning it
-- off sets all three back to null. The backend writes these through DATABASE_URL only, naming the owner; nothing here
-- changes who owns a row (20261118104917_keep_owner_fixed still guards user_id).
--
-- Safe to run more than once, and on a plain Postgres in tests. Undo: supabase/rollback/20261201090000_search_shares_down.sql.

-- 1. The link: the token's hash and its two times, all set or all null.
alter table public.searches add column if not exists share_token_hash text;
alter table public.searches add column if not exists share_created_at timestamptz;
alter table public.searches add column if not exists share_expires_at timestamptz;

do $$
begin
  if not exists (select 1 from pg_constraint
                 where conname = 'searches_share_token_hash_check' and conrelid = 'public.searches'::regclass) then
    -- a sha256 hash, written as 64 lower-case hex characters
    alter table public.searches
      add constraint searches_share_token_hash_check check (share_token_hash ~ '^[a-f0-9]{64}$');
  end if;
  if not exists (select 1 from pg_constraint
                 where conname = 'searches_share_link_check' and conrelid = 'public.searches'::regclass) then
    alter table public.searches
      add constraint searches_share_link_check check (
        (share_token_hash is null and share_created_at is null and share_expires_at is null)
        or (share_token_hash is not null and share_created_at is not null and share_expires_at is not null
            and share_expires_at > share_created_at)
      );
  end if;
end
$$;

-- 2. Opening a link looks the search up by its hash alone. Unique, so one hash can only ever name one search.
create unique index if not exists searches_share_token_hash_idx
  on public.searches (share_token_hash) where share_token_hash is not null;

comment on column public.searches.share_token_hash is
  'US-37: the sha256 hash of the search''s read-only share link token, never the token. Null when it has no link.';
comment on column public.searches.share_created_at is 'US-37: when the share link was made. Null when it has no link.';
comment on column public.searches.share_expires_at is
  'US-37: when the share link stops working, 30 days after it was made. Null when it has no link.';
