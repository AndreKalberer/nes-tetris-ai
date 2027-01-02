#!/bin/bash
# Local cloud-sandbox Mesen game, same bot settings as benchmark/render/entrypoint.sh. One 6900s chunk; resumes from checkpoint.
[ -f /mnt/project-files/benchmark/local-games/seed$1/STOPPED ] && { echo "seed $1 was stopped on purpose; pick a new seed"; exit 1; }
grep -q hide_zero_line /home/user/nes-tetris-ai/nes-bot/nes_original/crash_model.py || { echo "old bot code: fetch and check out origin/bench/render first (PR 40+41)"; exit 1; }
SEED=$1; L=/tmp/claude-0/rb/lg; MESEN=$L/mesen/Mesen; PY=/tmp/claude-0/rb/venv/bin/python
D=/mnt/project-files/benchmark/local-games/seed$SEED; mkdir -p $D $L/jit $L/feed
cd /home/user/nes-tetris-ai; W=nes-bot/nes_original/weights
export PYTHONPATH=nes-bot NES_ROM_PATH=/mnt/project-files/cloud-mesen/rom/Tetris.nes RESUME_DIR=$D FEED_DIR=$L/feed CKPT_SECONDS=300
export NES_SPAWN_PREDICT=1 NES_HIDE_BOX=1 NES_FIRST_FRAME=1 NES_PICTURE_DELAY=1 NES_BLIND_FIRST=1 NES_SPAWN_SETTLE=0
export NES_RISK_BUDGET=17:.9,14:.5 NUMBA_CACHE_DIR=$L/numba-cache NUMBA_NUM_THREADS=3
[ -f $D/DONE ] && { echo GAME ENDED; cat $D/DONE; exit 0; }
pkill -f "$L/mesen/Mesen" 2>/dev/null
K=1; while [ -e "$D/part$K" ]; do K=$((K+1)); done
timeout 6900 $PY benchmark/render/play3.py --output "$D/part$K" --mesen "$MESEN" --jit-deps $L/jit \
  --selector tuned-crash-map --weights dellacherie --beam 5 --reaction-frames 0 --late-plan retarget \
  --alt-weights "$W/v8-wide154.json" --seeds "$SEED" --endless --max-frames 100000000 --process-timeout 1209600 \
  --zone-weights "$W/nosingles-156-158.json" --zone-levels 300 300 --zone-ban 2 --zone-expect 4 \
  --extra-zone "$W/dellacherie.json" 168 172 28 2 --extra-zone "$W/dellacherie.json" 173 173 4 2 \
  --cpu-mask 13 --emulator-cpu-mask 2 --transport pipe-blocking --verification-transport pipe \
  --nonactive-input neutral --stall-rescue-input a --stall-rescue-after 120 --stall-rescue-fallback right \
  --stall-rescue-primary-frames 8 --stall-grace-frames 2400 \
  --no-softdrop-levels $(seq 155 248) 250 251 252 254 > "$D/part$K.log" 2>&1
pkill -f "$L/mesen/Mesen" 2>/dev/null
if [ -f $D/DONE ]; then echo GAME ENDED; cat $D/DONE; else echo "still playing"; tail -c 400 $D/part$K.log; ls $D; fi
exit 0
