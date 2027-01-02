#!/bin/bash
# safe lossless gzip that works on a FULL folder: copy original to local disk, check, remove shared original,
# write .gz back and compare; if anything fails, put the original back. Skips SKIP seeds (default 7082, replay check pending).
S=/tmp/claude-0/rb/gz3; mkdir -p $S; [ -e $S/orig ] && { echo "leftover $S/orig from a failed run: restore it first"; exit 1; }; SKIP=" ${SKIP:-7082 7424} "
z(){ f=$1; [ -f "$f" ] || return 0; [ $(stat -c %s "$f") -gt 1000000 ] || return 0
  cp "$f" $S/orig && cmp -s "$f" $S/orig && gzip -c $S/orig > $S/x.gz && gzip -t $S/x.gz || { echo "FAIL prep $f"; exit 1; }
  rm "$f"
  if cp $S/x.gz "$f.gz" && cmp -s $S/x.gz "$f.gz"; then return 0; fi
  rm -f "$f.gz"; cp $S/orig "$f" && cmp -s $S/orig "$f" && echo "FAIL gz $f (original restored)" || echo "FAIL $f: ORIGINAL ONLY AT $S/orig"; exit 1; }
cd /mnt/project-files/benchmark/local-games
for d in seed*/; do d=${d%/}; [ -f $d/DONE ] || continue; [[ "$SKIP" == *" ${d#seed} "* ]] && continue
  for f in $d/ckpt/inputs.bin $d/ckpt.old/inputs.bin $d/part*/*.jsonl $d/part*/*.inputs $d/part*/cases/*.json; do z "$f"; done; done
if [ -n "$LIVE" ]; then
  N=$(ls -d seed$LIVE/part* | grep -v log | sed 's/.*part//' | sort -n | tail -1)
  for k in $(seq 1 $((N-2))); do for f in seed$LIVE/part$k/*.jsonl seed$LIVE/part$k/*.inputs; do z "$f"; done; done
fi
rm -f $S/orig $S/x.gz; du -sh /mnt/project-files/benchmark/local-games
