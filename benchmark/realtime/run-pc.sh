#!/bin/sh
# Real-time (rule 7) unlimited sim: each plan's measured compute time is charged as frames (RT_SCALE=1 = this machine).
# Plays the CURRENT repo bot (nes-bot/ of this checkout, copied once into $H so later repo edits can't change a running batch).
# 3 planner threads per game like run-score-nextbox.sh. Usage (repo root, after `source env.sh`):
#   sh benchmark/realtime/run-pc.sh GAMES_AT_ONCE SEED...      (re-run the same command to resume; checkpoints every 5 min)
set -e
R=$(cd "$(dirname "$0")" && pwd); ROOT=$(cd "$R/../.." && pwd); N=$1; shift
H=${RT_HOME:-$HOME/bm-rt-unlim-main}; mkdir -p $H/out/ckpt
if [ ! -d $H/nes-bot ]; then cp -r $ROOT/nes-bot $H/nes-bot; git -C $ROOT rev-parse HEAD > $H/commit.txt; fi
cd $H
while :; do
  RT_SCALE=1 NES_HIDE_BOX=1 NUMBA_CACHE_DIR=$H/nc NUMBA_NUM_THREADS=3 NES_SPAWN_SETTLE=0 NES_RISK_BUDGET=17:.9,14:.5 \
    python3 $R/endless_rt.py $H/nes-bot $H/out "$@" --workers $N --hours 1.8 --max-lines 1000000 --blind-first >> $H/log.txt 2>&1 || true
  left=0; for s in "$@"; do [ -f $H/out/game_$s.json ] || left=1; done
  [ $left = 0 ] && break
done
echo ALL DONE >> $H/log.txt
