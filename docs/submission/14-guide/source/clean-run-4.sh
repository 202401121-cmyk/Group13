#!/bin/bash
# Waits for part 3, then applies the migrations again to a local database after making the two Supabase roles.
W=/c/mtv/docwork/14-guide
R=$W/run
C=$W/clean
VPY=$C/backend/.venv/Scripts/python.exe
URL="postgresql://postgres:postgres@127.0.0.1:55432/postgres"
until grep -q PART3-DONE $R/driver3.log; do read -t 5 <> <(:) || sleep 5; done
step() {
  local name=$1 shown=$2 dir=$3; shift 3
  local start end rc
  start=$(date +%s)
  (cd "$dir" && "$@") > "$R/$name.log" 2>&1
  rc=$?
  end=$(date +%s)
  printf '%s\t%s\t%s\t%s\t%s\n' "$name" "$shown" "$rc" "$((end-start))" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
  echo "$name rc=$rc $((end-start))s"
}
docker run -d --rm --name ss-doc14-db -e POSTGRES_PASSWORD=postgres -p 55432:5432 pgvector/pgvector:0.8.2-pg17 >/dev/null
sleep 3
for i in $(seq 1 60); do docker exec ss-doc14-db pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep 1; done
step db-roles 'docker exec ss-test-db psql -U postgres -c "create role anon nologin; create role authenticated nologin;"' "$W" docker exec ss-doc14-db psql -U postgres -v ON_ERROR_STOP=1 -c "create role anon nologin; create role authenticated nologin;"
step db-migrate-2 "the same db push command, after the two roles exist" "$C" bash -c "echo y | npx -y supabase@2.120.0 db push --db-url '$URL?sslmode=disable'"
docker exec ss-doc14-db psql -U postgres -Atc "select count(*) from supabase_migrations.schema_migrations" > "$R/db-migrations-count.txt" 2>&1
(cd "$C/backend" && DATABASE_URL="$URL" "$VPY" -m uvicorn app.main:app --port 8767 > "$R/uvicorn-db.log" 2>&1) &
UPID=$!
ok=1
for i in $(seq 1 60); do
  if curl -s -m 5 http://127.0.0.1:8767/api/health > "$R/health-db.json" 2>/dev/null && [ -s "$R/health-db.json" ]; then ok=0; break; fi
  sleep 1
done
printf '%s\t%s\t%s\t%s\t%s\n' "db-health-2" "the health check again, against the migrated local database" "$ok" "$i" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
WP=$(cat /proc/$UPID/winpid 2>/dev/null); [ -n "$WP" ] && taskkill //PID "$WP" //T //F > /dev/null 2>&1; kill $UPID 2>/dev/null
docker stop ss-doc14-db > /dev/null 2>&1
git -C "$C" status --porcelain > $R/status-after-run.txt
echo PART4-DONE
