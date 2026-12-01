-- The down SQL for supabase/migrations/20261201090000_add_search_shares.sql (US-37, D-110).
--
-- Migrations here only move forward, and `db push` never reads this folder. Run this by hand only to take share links
-- back out, then mark the migration reverted in Supabase's history (docs/database.md, "Share links (US-37)"). Every
-- share link stops working: there is no undo. The saved searches themselves stay as they were.
--
-- It undoes exactly what the up added: the index, both checks and the three columns (with their comments). Safe to
-- run more than once.

drop index if exists public.searches_share_token_hash_idx;
alter table public.searches drop constraint if exists searches_share_link_check;
alter table public.searches drop constraint if exists searches_share_token_hash_check;
alter table public.searches drop column if exists share_expires_at;
alter table public.searches drop column if exists share_created_at;
alter table public.searches drop column if exists share_token_hash;
