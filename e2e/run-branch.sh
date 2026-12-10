#!/usr/bin/env bash
# Usage: ./run-branch.sh <branche sans "feature/"> <spec> [--keep]
# Crée un worktree du front sur origin/feature/<branche>, lance back develop (base vierge) + ce front,
# exécute e2e/tests/<spec> en headed, puis arrête les serveurs et supprime le worktree.
set -u
B="$1"; SPEC="$2"; KEEP="${3:-}"
E2E="$(cd "$(dirname "$0")" && pwd)"; BACK="$(dirname "$E2E")"
FRONT="$(dirname "$BACK")/quizmo_frontend"; WT="$(dirname "$BACK")/worktrees/$B"
RUN="${TMPDIR:-/tmp}/quizmo-e2e-$B"; export QUIZMO_SECRET_KEY="e2e-secret-key-e2e-secret-key-e2e-secret-key-0123456789"; SECRET="$QUIZMO_SECRET_KEY"
cleanup() {
  [ -n "${BPID:-}" ] && kill "$BPID" 2>/dev/null; [ -n "${FPID:-}" ] && kill "$FPID" 2>/dev/null
  lsof -ti tcp:8000,5173 -sTCP:LISTEN | xargs -r kill 2>/dev/null
  [ "$KEEP" = "--keep" ] || { (cd "$FRONT" && git worktree remove --force "$WT" 2>/dev/null); }
}
trap cleanup EXIT
lsof -ti tcp:8000,5173 -sTCP:LISTEN | xargs -r kill 2>/dev/null; sleep 1
mkdir -p "$(dirname "$WT")"
[ -d "$WT" ] || (cd "$FRONT" && git worktree add --detach "$WT" "origin/feature/$B" >/dev/null) || exit 1
if cmp -s "$FRONT/package.json" "$WT/package.json"; then ln -sfn "$FRONT/node_modules" "$WT/node_modules"
else (cd "$WT" && npm ci --no-audit --no-fund >/dev/null 2>&1) || exit 1; fi
rm -rf "$RUN"; mkdir -p "$RUN/storage"
(cd "$BACK" && QUIZMO_SECRET_KEY="$SECRET" QUIZMO_UTILISATEUR_DEV=enseignantA QUIZMO_DATABASE_PATH="$RUN/q.db" QUIZMO_STORAGE_DIR="$RUN/storage" \
  uv run fastapi dev app/main.py --port 8000 >"$RUN/back.log" 2>&1) & BPID=$!
(cd "$WT" && VITE_API_MODE=http npm run dev >"$RUN/front.log" 2>&1) & FPID=$!
for i in $(seq 1 40); do curl -sf localhost:8000/api/auth/me >/dev/null && curl -sf localhost:5173/ >/dev/null && break; sleep 1; done
cd "$E2E" && rm -f "captures/$B"/KO_*.png; BRANCH="$B" QUIZMO_DB="$RUN/q.db" QUIZMO_STORAGE="$RUN/storage" npx playwright test "tests/$SPEC" ${HEADLESS:+} $([ -n "$HEADLESS" ] || echo --headed)
echo "exit=$?"
