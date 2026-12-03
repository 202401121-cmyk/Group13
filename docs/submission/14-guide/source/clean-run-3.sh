#!/bin/bash
# DOC-14, third part: the local database (throwaway Docker Postgres with pgvector) and the one-command start.
set -u
W=/c/mtv/docwork/14-guide
R=$W/run
C=$W/clean
export PYTHONUTF8=1
export PATH=/c/mtv/node24:$PATH
VPY=$C/backend/.venv/Scripts/python.exe
URL="postgresql://postgres:postgres@127.0.0.1:55432/postgres"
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
step db-start "docker run -d --rm --name ss-test-db -e POSTGRES_PASSWORD=postgres -p 55432:5432 pgvector/pgvector:0.8.2-pg17" "$W" docker run -d --rm --name ss-doc14-db -e POSTGRES_PASSWORD=postgres -p 55432:5432 pgvector/pgvector:0.8.2-pg17
for i in $(seq 1 60); do docker exec ss-doc14-db pg_isready -h 127.0.0.1 -U postgres >/dev/null 2>&1 && break; sleep 1; done
step db-migrate 'npx supabase@2.120.0 db push --db-url "postgresql://postgres:postgres@127.0.0.1:55432/postgres?sslmode=disable"' "$C" bash -c "echo y | npx -y supabase@2.120.0 db push --db-url '$URL?sslmode=disable'"
docker exec ss-doc14-db psql -U postgres -Atc "select count(*) from supabase_migrations.schema_migrations" > "$R/db-migrations-count.txt" 2>&1
(cd "$C/backend" && DATABASE_URL="$URL" "$VPY" -m uvicorn app.main:app --port 8767 > "$R/uvicorn-db.log" 2>&1) &
UPID=$!
ok=1
for i in $(seq 1 60); do
  if curl -s -m 5 http://127.0.0.1:8767/api/health > "$R/health-db.json" 2>/dev/null && [ -s "$R/health-db.json" ]; then ok=0; break; fi
  sleep 1
done
printf '%s\t%s\t%s\t%s\t%s\n' "db-health" "uvicorn with DATABASE_URL set to the local database, then GET /api/health" "$ok" "$i" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
WP=$(cat /proc/$UPID/winpid 2>/dev/null); [ -n "$WP" ] && taskkill //PID "$WP" //T //F > /dev/null 2>&1; kill $UPID 2>/dev/null
step pytest-db 'TEST_DATABASE_URL=... REQUIRE_DB_TESTS=1 pytest -q -m db' "$C/backend" env TEST_DATABASE_URL="$URL" REQUIRE_DB_TESTS=1 "$VPY" -m pytest -p no:cacheprovider -q -m db --junitxml="$R/pytest-db.xml"
docker stop ss-doc14-db > /dev/null 2>&1
step exclusions "python -m scripts.coverage_exclusions --check" "$C/backend" "$VPY" -m scripts.coverage_exclusions --check
# the one-command start, database off, on spare ports
(cd "$C" && "$VPY" scripts/dev.py --no-db --backend-port 8768 --frontend-port 3468 > "$R/dev-script.log" 2>&1) &
DPID=$!
ok=1
for i in $(seq 1 90); do
  a=$(curl -s -m 5 http://127.0.0.1:8768/api/health 2>/dev/null)
  b=$(curl -s -m 5 -o /dev/null -w '%{http_code}' http://localhost:3468/ 2>/dev/null)
  if [ -n "$a" ] && [ "$b" = "200" ]; then ok=0; echo "$a" > "$R/health-dev.json"; sleep 8; break; fi
  sleep 1
done
printf '%s\t%s\t%s\t%s\t%s\n' "dev-script" "python scripts/dev.py --no-db (on spare ports)" "$ok" "$i" "$(date -u +%Y-%m-%dT%H:%M:%SZ)" >> $R/steps.tsv
WP=$(cat /proc/$DPID/winpid 2>/dev/null); [ -n "$WP" ] && taskkill //PID "$WP" //T //F > /dev/null 2>&1; kill $DPID 2>/dev/null
git -C "$C" status --porcelain > $R/status-after-run.txt
cat $R/status-after-run.txt
echo PART3-DONE
