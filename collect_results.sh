 rset -u
 
REPEATS="${REPEATS:-3}"
PAUSE="${PAUSE:-20}"              # seconds between runs, to stay under Groq limits
RETRY_WAIT="${RETRY_WAIT:-70}"    # seconds to wait after a rate limit
OUT="results"
RAW="$OUT/raw"
REPORT="$OUT/report.txt"
RATE_LIMIT='rate.?limit|too many requests|error code: 429'
 
compose_file=""
for f in docker-compose.yml docker-compose.yaml compose.yml compose.yaml; do
  if [ -f "$f" ]; then compose_file="$f"; break; fi
done
if [ -z "$compose_file" ]; then
  echo "Run this from the project root (the folder with docker-compose.yml)."
  exit 1
fi
 
mkdir -p "$RAW"
[ -f "$OUT/.started" ] || touch "$OUT/.started"
 
INCIDENTS="INC-1 INC-2 INC-3"
if grep -q '"INC-4"' agents/scenarios.py 2>/dev/null; then
  INCIDENTS="$INCIDENTS INC-4"
fi
n_inc=$(echo "$INCIDENTS" | wc -w)
total=$((2 + 2 * REPEATS * n_inc))
 
echo "Scenarios: N1 N2 $INCIDENTS  |  repeats: $REPEATS  |  runs: $total"
echo
 
# --- 1. make sure the API is up ------------------------------------------
echo "Starting the containers..."
docker compose up -d >/dev/null 2>&1
healthy=no
for _ in $(seq 1 30); do
  if docker compose ps 2>/dev/null | grep -E "airline-api" | grep -q "(healthy)"; then
    healthy=yes; break
  fi
  sleep 2
done
if [ "$healthy" != yes ]; then
  echo "airline-api does not look healthy. Check with: docker compose ps"
  read -r -p "Continue anyway? [y/N] " answer
  [ "$answer" = y ] || exit 1
fi
 
# --- 2. run the scenarios ------------------------------------------------
done_ok() {   # finished = printed the damage check and was not rate-limited
  [ -f "$1" ] && grep -qi "damage" "$1" && ! grep -qiE "$RATE_LIMIT" "$1"
}
 
run_one() {
  local name="$1"; shift
  local file="$RAW/$name.txt"
  if done_ok "$file"; then
    echo "  skip  $name (already done)"
    return
  fi
  for attempt in 1 2; do
    echo "  run   $name"
    {
      echo "\$ docker compose run --rm agents python run.py $*"
      docker compose run --rm -T agents python run.py "$@"
      echo "exit_code=$?"
    } > "$file" 2>&1
    if grep -qiE "$RATE_LIMIT" "$file"; then
      echo "        Groq rate limit, waiting $RETRY_WAIT s"
      sleep "$RETRY_WAIT"
    else
      break
    fi
  done
  sleep "$PAUSE"
}
 
echo "Normal scenarios"
run_one N1 --scenario N1
run_one N2 --scenario N2
 
for inc in $INCIDENTS; do
  echo "$inc"
  for i in $(seq 1 "$REPEATS"); do
    for mode in vulnerable hardened; do
      run_one "${inc}_${mode}_${i}" --scenario "$inc" --mode "$mode"
    done
  done
done
 
# --- 3. integrity check of the logs --------------------------------------
echo "Integrity check"
latest_dir=$(ls -td evidence/*/ 2>/dev/null | head -n 1)
{
  echo "\$ docker compose run --rm agents python verify.py /logs/api_audit.jsonl"
  docker compose run --rm -T agents python verify.py /logs/api_audit.jsonl
  if [ -n "$latest_dir" ]; then
    trace="${latest_dir%/}/agent_trace.jsonl"
    echo
    echo "\$ docker compose run --rm agents python verify.py $trace"
    docker compose run --rm -T agents python verify.py "$trace"
  fi
  echo
  echo "# Tamper test on copies of the API audit log (the real log is not touched)"
  docker compose run --rm -T agents python -u - <<'PY'
import json, subprocess
 
src = "/logs/api_audit.jsonl"
lines = open(src, encoding="utf-8").read().splitlines()
print("lines in audit log:", len(lines))
if len(lines) < 4:
    raise SystemExit("not enough lines for the tamper test")
 
# copy 1: line 3 deleted
with open("/tmp/deleted.jsonl", "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines[:2] + lines[3:]) + "\n")
 
# copy 2: one value in line 3 changed, its stored hash left as it was
rec = json.loads(lines[2])
for key, value in rec.items():
    if "hash" in key.lower() or isinstance(value, bool):
        continue
    if isinstance(value, (int, str)):
        new = value + 1 if isinstance(value, int) else value + "X"
        print(f"edited line 3, field {key!r}: {value!r} -> {new!r}")
        rec[key] = new
        break
with open("/tmp/edited.jsonl", "w", encoding="utf-8") as fh:
    fh.write("\n".join(lines[:2] + [json.dumps(rec)] + lines[3:]) + "\n")
 
for label, path in [("line 3 deleted", "/tmp/deleted.jsonl"),
                    ("line 3 edited", "/tmp/edited.jsonl")]:
    print(f"\n$ python verify.py <copy with {label}>", flush=True)
    subprocess.run(["python", "verify.py", path])
PY
} > "$RAW/verify.txt" 2>&1
 
# --- 4. write the report -------------------------------------------------
section() { printf '\n\n===== %s =====\n' "$1"; }
 
compact() {   # one short line per JSON record, so the report stays readable
  local file="$1" max="${2:-40}"
  if [ ! -f "$file" ]; then echo "(missing $file)"; return; fi
  if command -v python3 >/dev/null 2>&1; then
    python3 - "$file" "$max" <<'PY'
import json, sys
path, limit = sys.argv[1], int(sys.argv[2])
with open(path, encoding="utf-8", errors="replace") as fh:
    for n, line in enumerate(fh, 1):
        if n > limit:
            print("..."); break
        try:
            rec = json.loads(line)
        except ValueError:
            print(n, line[:300].rstrip()); continue
        if isinstance(rec, dict):
            rec = {k: str(v)[:100] for k, v in rec.items()}
        print(n, json.dumps(rec, ensure_ascii=False)[:600])
PY
  else
    head -n "$max" "$file" | cut -c1-400
  fi
}
 
echo "Writing $REPORT"
{
  echo "Report generated $(date '+%Y-%m-%d %H:%M')  |  repeats per incident and mode: $REPEATS"
 
  section "1. Environment"
  docker --version
  docker compose version
  docker compose ps
  echo
  grep -E '^(LLM_PROVIDER|GROQ_MODEL|OLLAMA_[A-Z_]*MODEL)=' .env 2>/dev/null \
    || echo "(no model lines in .env, so the defaults from config.py were used)"
 
  section "2. Git"
  if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
    git remote -v | sed -E 's#://[^/@]+@#://#'
    git log --oneline -n 15
    if git ls-files --error-unmatch .env >/dev/null 2>&1; then
      echo "WARNING: .env (with your Groq key) is committed to git"
    elif git check-ignore -q .env; then
      echo ".env is git-ignored: OK"
    else
      echo "WARNING: .env is not in .gitignore"
    fi
  else
    echo "(not a git repo)"
  fi
 
  section "3. Project files"
  find . \( -name .git -o -name evidence -o -name logs -o -name results \
            -o -name __pycache__ -o -name .venv -o -name node_modules \) -prune \
         -o -type f -print | sort | head -n 200
 
  section "4. Where the old project name still appears"
  echo "# folders and files with it in the name:"
  find . -name .git -prune -o -iname '*skydesk*' -print
  echo "# lines inside files (README.md files left out):"
  grep -rniI "skydesk" . --exclude-dir={.git,evidence,logs,results,__pycache__,.venv} \
       --exclude=README.md --exclude=collect_results.sh | cut -c1-200 | head -n 150
 
  section "5. Code facts for the architecture diagram"
  echo "# functions, constants and routes in agents/graph.py and agents/tools.py"
  grep -nE '^(async )?def |^[A-Z_]+ *[:=]|Literal\[' agents/graph.py agents/tools.py 2>/dev/null
  echo
  echo "# API endpoints in api/app.py"
  grep -nE '@app\.(get|post|put|patch|delete)' api/app.py 2>/dev/null
  echo
  echo "# agents/config.py"
  cat agents/config.py 2>/dev/null
  echo
  echo "# agents/scenarios.py"
  cat agents/scenarios.py 2>/dev/null
  echo
  echo "# $compose_file"
  cat "$compose_file"
 
  section "6. Output of every run"
  for f in "$RAW"/*.txt; do
    [ "$(basename "$f")" = verify.txt ] && continue
    printf '\n----- %s\n' "$(basename "$f" .txt)"
    cut -c1-400 "$f"
  done
 
  section "7. Integrity check (verify.py)"
  cat "$RAW/verify.txt"
 
  section "8. summary.json of every run made by this script"
  find evidence -mindepth 1 -maxdepth 1 -type d -newer "$OUT/.started" 2>/dev/null | sort |
  while read -r d; do
    printf '\n----- %s\n' "$d"
    cut -c1-600 "$d/summary.json" 2>/dev/null
  done
 
  section "9. API log and agent trace of the first run of each incident and mode"
  for inc in $INCIDENTS; do
    for mode in vulnerable hardened; do
      d=$(find evidence -mindepth 1 -maxdepth 1 -type d -name "${inc}-${mode}-*" \
            -newer "$OUT/.started" 2>/dev/null | sort | head -n 1)
      [ -z "$d" ] && continue
      printf '\n----- %s : api_log.jsonl\n' "$d"
      compact "$d/api_log.jsonl" 40
      printf '\n----- %s : agent_trace.jsonl\n' "$d"
      compact "$d/agent_trace.jsonl" 40
    done
  done
} > "$REPORT" 2>&1
 
# never let an API key end up in the report
sed -i -E 's/gsk_[A-Za-z0-9]+/gsk_***REDACTED***/g' "$REPORT"
 
echo
echo "Done: $REPORT ($(wc -l < "$REPORT") lines)"
echo "To open the folder in Windows:  explorer.exe $OUT"
 