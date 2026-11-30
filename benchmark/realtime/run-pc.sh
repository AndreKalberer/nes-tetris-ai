#!/bin/sh
# Real-time (rule 7) unlimited sim on this PC: planning time is measured and charged as frames, RT_SCALE=1 (the PC's own speed).
# Usage (from repo root, after `source env.sh`): sh benchmark/realtime/run-pc.sh WORKERS SEED...   Re-run the same command to resume (checkpoint every 5 min, chunks of 1.8 h).
set -e
R=$(cd "$(dirname "$0")" && pwd); N=$1; shift
H=$HOME/bm-rt-unlim; mkdir -p $H/out/ckpt; cd $H
[ -f nes-bot/.offset ] || { rm -rf nes-bot; tar xzf $R/nes-bot-main-6361993-offset.tgz; touch nes-bot/.offset; }
while :; do
  RT_SCALE=1 NES_HIDE_BOX=1 NUMBA_CACHE_DIR=$H/nc NUMBA_NUM_THREADS=1 NES_SPAWN_SETTLE=0 NES_RISK_BUDGET=17:.9,14:.5 \
    python3 $R/endless_rt.py $H/nes-bot $H/out "$@" --workers $N --hours 1.8 --max-lines 100000000 --blind-first >> $H/log.txt 2>&1 || true
  left=0; for s in "$@"; do [ -f $H/out/game_$s.json ] || left=1; done
  [ $left = 0 ] && break
done
echo ALL DONE >> $H/log.txt
