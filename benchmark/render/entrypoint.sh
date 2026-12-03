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

push() {  # push small result files to branch bench-results of the repo (retry on races with other workers)
  [ -n "$GH_TOKEN" ] || return 0
  R="$DATA/pushrepo"
  [ -d "$R/.git" ] || { git clone -q --depth 1 --branch bench-results "https://x-access-token:$GH_TOKEN@github.com/AndreKalberer/nes-tetris-ai" "$R" 2>/dev/null \
      || { git init -q "$R" && git -C "$R" checkout -q -b bench-results && git -C "$R" remote add origin "https://x-access-token:$GH_TOKEN@github.com/AndreKalberer/nes-tetris-ai"; }; }
  mkdir -p "$R/render-results"; cp -r "$DATA/results/." "$R/render-results/" 2>/dev/null
  git -C "$R" add -A render-results
  git -C "$R" -c user.name=render-worker -c user.email=render-worker@users.noreply.github.com commit -q -m "render results $(date -u +%FT%TZ)" 2>/dev/null || return 0
  for i in 1 2 3 4 5; do
    git -C "$R" push -q origin bench-results 2>/dev/null && return 0
    git -C "$R" pull -q --rebase origin bench-results 2>/dev/null; sleep $((RANDOM % 20 + 5))
  done
  log "push failed (will retry later)"
}

# Progress line every 5 min in the Render log: last checkpoint (inputs = frames since power-on, peak level) + CPU load.
( sleep 60; while true; for s in $SEEDS; do m="$DATA/out/seed$s/ckpt/meta.json"; [ -f "$m" ] && echo "$(date -u +%FT%TZ) progress seed $s $(python -c "import json;d=json.load(open('$m'));print('frames',d['inputs'],'placements',d['placements'],'peak_level',d['peak_level'],'ckpt',d['time_utc'])") load $(cut -d' ' -f1-3 /proc/loadavg)"; done; echo "$(date -u +%FT%TZ) status $(ls $DATA/out/seed*/ 2>/dev/null | tr '\n' ' ') | $(tail -c 300 $(ls -t $DATA/out/seed*/part*.log 2>/dev/null | head -n 1) 2>/dev/null | tr '\n' ' ') | $(ps -eo pcpu,comm --sort=-pcpu | head -n 4 | tr '\n' ' ')"; sleep 300; done ) &
( while true; do sleep 1800; for s in $SEEDS; do [ -f "$DATA/out/seed$s/live.json" ] && cp "$DATA/out/seed$s/live.json" "$DATA/results/live-$s.json"; done; push; done ) &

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
  log "seed $SEED replay verification start"
  # verify_resume.py = verify_batch's exact check, with checkpoints so a restart doesn't lose hours.
  until [ -f "$DATA/results/seed-$SEED-verify/report.json" ]; do
    (cd /app && VRESUME="$D/vresume" MESEN_EXE="$MESEN" NES_MESEN_EXE="$MESEN" python "$PF/verify_resume.py" "$INP" "$DATA/results/seed-$SEED-verify" 0) >> "$DATA/results/seed-$SEED-verify.log" 2>&1 || sleep 30
    vt=$((${vt:-0}+1)); [ $vt -ge 5 ] && break
  done; vt=0
  tail -n 5 "$DATA/results/seed-$SEED-verify.log" | tee -a "$DATA/worker.log"
  push; log "seed $SEED finished"
done
log "all seeds done; idle (shut this service down)"
push
sleep infinity
