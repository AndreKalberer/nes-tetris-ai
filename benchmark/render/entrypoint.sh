#!/bin/bash
# Real-time headless Mesen benchmark worker. One game at a time, 4 CPUs (planner cores 0,2,3 = mask 13, emulator core 1 = mask 2).
# Env: SEEDS="53000 53001 ..." (games to play in order), MAX_FRAMES (default unlimited), GH_TOKEN (pushes results), DATA (default /data)
# Everything lives on the persistent disk, so a restart resumes from the last 5-minute checkpoint (play2.py).
DATA=${DATA:-/data}; NES=/app/nes-bot; W=$NES/nes_original/weights; PF=/app/render
MESEN=/opt/mesen/Mesen; export NES_ROM_PATH=/opt/rom/Tetris.nes
export PYTHONPATH="$NES" FEED_DIR="$DATA/feed" CKPT_SECONDS=300
# Same bot settings as nes-bot/tools/run-score-nextbox.sh (real-time play: planning time is charged as game frames).
export NES_SPAWN_PREDICT=1 NES_HIDE_BOX=1 NES_FIRST_FRAME=1 NES_PICTURE_DELAY=1 NES_BLIND_FIRST=1 NES_SPAWN_SETTLE=1
export NES_RISK_BUDGET=17:.9,14:.5 NUMBA_CACHE_DIR="$DATA/numba-cache" NUMBA_NUM_THREADS=3
MAX_FRAMES=${MAX_FRAMES:-100000000}
# Real Mesen seeds are menu-wait frames (0..32766). A SEEDS_FILE in the image overrides SEEDS.
[ -n "$SEEDS_FILE" ] && [ -f "$PF/$SEEDS_FILE" ] && SEEDS=$(cat "$PF/$SEEDS_FILE")
[ "$MAX_FRAMES" = 200000 ] && [ -f "$PF/seeds-test.txt" ] && SEEDS=$(cat "$PF/seeds-test.txt")
mkdir -p "$DATA/out" "$DATA/results" /opt/jit
log() { echo "$(date -u +%FT%TZ) $*" | tee -a "$DATA/worker.log"; }
log "start; mesen $(sha256sum $MESEN | cut -c1-16) core $(sha256sum /opt/mesen/MesenCore.so | cut -c1-16)"

vdone() {  # verify finished? A Mesen crash/kill (MesenFault) is retried from the verify checkpoint; keep the failed report aside.
  local R="$1/report.json"; [ -f "$R" ] || return 1
  if grep -q '"verified": false' "$R" && grep -q 'MesenFault' "$R"; then mv "$R" "$1/report-fault-$(date +%s).json"; return 1; fi
  return 0
}

push() {  # push this worker's result files to its own branch bench-results-<first seed> (no races between workers)
  [ -n "$GH_TOKEN" ] || return 0
  set -- $SEEDS; B="bench-results-$1"; R="$DATA/pushrepo-$B"
  URL="https://x-access-token:$GH_TOKEN@github.com/AndreKalberer/nes-tetris-ai"
  if [ ! -d "$R/.git" ]; then
    git init -q "$R" && git -C "$R" checkout -q -b "$B" && git -C "$R" remote add origin "$URL"
    git -C "$R" fetch -q --depth 1 origin "$B" 2>/dev/null && git -C "$R" reset -q --soft FETCH_HEAD
  fi
  mkdir -p "$R/render-results"; cp -r "$DATA/results/." "$R/render-results/" 2>/dev/null
  git -C "$R" add -A render-results
  git -C "$R" -c user.name=render-worker -c user.email=render-worker@users.noreply.github.com commit -q -m "render results $(date -u +%FT%TZ)" 2>/dev/null
  for i in 1 2 3; do git -C "$R" push -q origin "HEAD:$B" && return 0; sleep 20; done
  log "push failed (will retry later)"
}

# Verify-only mode: VERIFY_SEED=N replays the proof on branch bench-results-N with this image's Mesen, then pushes the report there.
if [ -n "$VERIFY_SEED" ]; then
  SEEDS=$VERIFY_SEED; D="$DATA/out/seed$VERIFY_SEED"; mkdir -p "$D"; INP="$D/seed-$VERIFY_SEED.json"
  log "verify-only seed $VERIFY_SEED; mesen $(sha256sum $MESEN | cut -c1-16) core $(sha256sum /opt/mesen/MesenCore.so | cut -c1-16)"
  if [ ! -f "$INP" ]; then
    rm -rf "$DATA/vo"; git clone -q --depth 1 -b "bench-results-$VERIFY_SEED" "https://x-access-token:$GH_TOKEN@github.com/AndreKalberer/nes-tetris-ai" "$DATA/vo"
    gunzip -c "$DATA/vo/render-results/seed-$VERIFY_SEED-inputs.json.gz" > "$INP"
    cp -r "$DATA/vo/render-results/." "$DATA/results/"  # keep every file already on the branch
  fi
  until vdone "$DATA/results/seed-$VERIFY_SEED-verify"; do
    (cd /app && VRESUME="$D/vresume" MESEN_EXE="$MESEN" NES_MESEN_EXE="$MESEN" python "$PF/verify_resume.py" "$INP" "$DATA/results/seed-$VERIFY_SEED-verify" 0) >> "$DATA/results/seed-$VERIFY_SEED-verify.log" 2>&1 || sleep 30
    tail -n 5 "$DATA/results/seed-$VERIFY_SEED-verify.log"
    vt=$((${vt:-0}+1)); [ $vt -ge 5 ] && break
  done
  push; log "seed $VERIFY_SEED verify-only finished"; log "all seeds done; idle (shut this service down)"; sleep infinity
fi

# Save this machine's exact Mesen build next to the results, so a proof can be replay-checked on any computer.
mkdir -p "$DATA/results" && tar -C /opt -czf "$DATA/results/mesen-build-$(sha256sum $MESEN | cut -c1-12).tgz" mesen 2>/dev/null
# Status line every 5 min in the Render log (status.sh).
( sleep 60; while true; do bash "$PF/status.sh"; sleep 300; done ) &
( while true; do sleep 1800; bash "$PF/status.sh" > "$DATA/results/status-$(hostname).txt" 2>&1; for s in $SEEDS; do [ -f "$DATA/out/seed$s/live.json" ] && cp "$DATA/out/seed$s/live.json" "$DATA/results/live-$s.json"; done; push; done ) &

for SEED in $SEEDS; do
  D="$DATA/out/seed$SEED"; export RESUME_DIR="$D"; mkdir -p "$D"
  quick=0
  while [ ! -f "$D/DONE" ]; do
    K=1; while [ -e "$D/part$K" ]; do K=$((K+1)); done
    log "seed $SEED part $K start"; t0=$(date +%s)
    (cd /app && python "$PF/play3.py" --output "$D/part$K" --mesen "$MESEN" --jit-deps /opt/jit \
      --selector tuned-crash-map --weights dellacherie --beam 5 --reaction-frames 0 --late-plan retarget \
      --alt-weights "$W/v8-wide154.json" --seeds "$SEED" --endless --max-frames "$MAX_FRAMES" --process-timeout 1209600 \
      --zone-weights "$W/nosingles-156-158.json" --zone-levels 300 300 --zone-ban 2 --zone-expect 4 \
      --extra-zone "$W/dellacherie.json" 168 172 28 2 --extra-zone "$W/dellacherie.json" 173 173 4 2 \
      --cpu-mask 13 --emulator-cpu-mask 2 --transport pipe-blocking --verification-transport pipe \
      --nonactive-input neutral --stall-rescue-input a --stall-rescue-after 120 --stall-rescue-fallback right \
      --stall-rescue-primary-frames 8 --stall-grace-frames 2400 \
      --no-softdrop-levels $(seq 155 248) 250 251 252 254) > "$D/part$K.log" 2>&1
    [ -f "$D/DONE" ] && break
    tail -n 30 "$D/part$K.log" | tee "$DATA/results/error-seed$SEED-part$K.log"
    if [ $(( $(date +%s) - t0 )) -lt 300 ]; then quick=$((quick+1)); else quick=0; fi
    log "seed $SEED part $K ended without finishing (quick fails $quick)"
    [ $quick -ge 3 ] && { log "stopping after 3 quick failures"; push; sleep 86400; exit 1; }
    sleep 10
  done
  CASE=$(ls "$D"/part*/cases/seed-$SEED-case.json | tail -n 1); INP=$(ls "$D"/part*/cases/seed-$SEED.json | tail -n 1)
  cp "$CASE" "$DATA/results/seed-$SEED-case.json"; gzip -c "$INP" > "$DATA/results/seed-$SEED-inputs.json.gz"
  # Replay from power-on in a fresh emulator; the game only counts if this passes.
  # Default: run here on the same Mesen build that played (VERIFY=0 skips it); about an hour per game.
  # VERIFY_MIN_LAPS=N: only verify a record game (laps >= N); others just push their proof and idle.
  LAPS=$(python -c "import json,sys;print(json.load(open(sys.argv[1])).get('laps',0))" "$CASE" 2>/dev/null || echo 0)
  if [ -n "$VERIFY_MIN_LAPS" ] && [ "$LAPS" -lt "$VERIFY_MIN_LAPS" ]; then log "seed $SEED ended at $LAPS laps (< $VERIFY_MIN_LAPS): no replay check"; VERIFY=0; fi
  if [ "${VERIFY:-1}" = 1 ]; then
  log "seed $SEED replay verification start"
  # verify_resume.py = verify_batch's exact check, with checkpoints so a restart doesn't lose hours.
  until vdone "$DATA/results/seed-$SEED-verify"; do
    (cd /app && VRESUME="$D/vresume" MESEN_EXE="$MESEN" NES_MESEN_EXE="$MESEN" python "$PF/verify_resume.py" "$INP" "$DATA/results/seed-$SEED-verify" 0) >> "$DATA/results/seed-$SEED-verify.log" 2>&1 || sleep 30
    vt=$((${vt:-0}+1)); [ $vt -ge 5 ] && break
  done; vt=0
  fi
  push; log "seed $SEED finished"
done
log "all seeds done; idle (shut this service down)"
push
sleep infinity
