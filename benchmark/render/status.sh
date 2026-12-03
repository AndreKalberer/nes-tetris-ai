#!/bin/bash
# One status line per seed folder: last checkpoint, newest log tail, top processes, load.
DATA=${DATA:-/data}
for d in "$DATA"/out/seed*; do
  [ -d "$d" ] || continue
  m="$d/ckpt/meta.json"; ck=none
  [ -f "$m" ] && ck=$(python -c "import json,sys;d=json.load(open(sys.argv[1]));print('frames',d['inputs'],'placements',d['placements'],'peak',d['peak_level'],'at',d['time_utc'])" "$m")
  for lg in $(ls "$d"/part*.log 2>/dev/null); do echo "$(date -u +%FT%TZ) status $(basename "$d") $(basename "$lg") ($(stat -c %s "$lg") bytes): $(tail -c 300 "$lg" | tr "\n" " ")"; done; lg=$(ls -t "$d"/part*.log 2>/dev/null | head -n 1)
  echo "$(date -u +%FT%TZ) status $(basename "$d") ckpt: $ck | files: $(ls "$d" | tr '\n' ' ')| log: $(tail -c 250 "$lg" 2>/dev/null | tr '\n' ' ')"
done
echo "$(date -u +%FT%TZ) status load $(cut -d' ' -f1-3 /proc/loadavg) top: $(ps -eo pcpu,etime,comm --sort=-pcpu | sed -n 2,5p | tr -s ' ' | tr '\n' ';')"
