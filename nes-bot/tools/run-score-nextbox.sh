#!/bin/sh
# Play one original-game attempt with Orcacle, the current score bot, in MesenCE, then fresh-replay verify it.
# The bot: tetris mode with a 9-row stack (6 rows at 151-158, 8 at 240-255) at levels 18-167, 174-248, 250-252 and 254;
# 2-piece playouts with value net v8b at levels 18-153 and 176-243; bot sees only RAM that matches
# the picture (NES_PICTURE_DELAY=1), first input 1 frame after spawn (docs/LEGITIMACY.md); no risky
# crash-zone clears below a 14-row stack; Dellacherie safe play at 168-173, 249, 253 and 255; and Select hides the
# next-piece box before clears the crash model rates safer that way (NES_HIDE_BOX=1).  Usage:
#   sh nes-bot/tools/run-score-nextbox.sh SEED [TARGET] [PLANNER_MASK EMULATOR_MASK]  (planner wants 3 cores: default 13 = cores 0,2,3)
#     TARGET: 255 (default), 511 (rebirth, then level 255 again) or "endless" (until top-out or crash)
# Paths: set MESEN (portable MesenCE 2.2.1 Mesen.exe), PY (emulator venv python with nes-py and
# gym-tetris) and JIT_DEPS (folder with numba) or edit the defaults below. Output: runs/run-score-nextbox/seed<SEED>.
# For a frozen experiment, copy nes-bot/ to a separate folder first and run from there.
set -e
ROOT=$(cd "$(dirname "$0")/../.." && pwd)  # repository root
NES="$ROOT/nes-bot"
SEED=${1:?seed (menu wait frames)}
TARGET=${2:-255}
PLANNER=${3:-13}
EMULATOR=${4:-2}
MESEN=${MESEN:-"$ROOT/../nes-late-fidelity/mesence-2.2.1/Mesen.exe"}
PY=${PY:-"$ROOT/../nes-original-env/.venv/Scripts/python.exe"}
JIT_DEPS=${JIT_DEPS:-"$ROOT/../nes-lookahead-deps"}
W="$NES/nes_original/weights"
if [ "$TARGET" = endless ]; then GOAL="--endless --max-frames 100000000 --process-timeout 1209600"
else GOAL="--target-level $TARGET --max-frames 4000000 --process-timeout 43200"; fi
OUT="$ROOT/runs/run-score-nextbox"; mkdir -p "$OUT"
cd "$ROOT"
export PYTHONPATH="$NES"
# NES_PICTURE_DELAY=1 (Andre 2026-11-18): the bot only sees RAM that matches the picture on screen (one frame
# behind) and predicts the falling piece's current frame from its own last input. NES_SPAWN_PREDICT=1 also predicts
# the spawn frame, so with NES_BLIND_FIRST=1 every piece gets an input on the frame it spawns. The lookahead must
# assume the same for the pieces that follow: NES_SPAWN_SETTLE=0. (1 was left over from before the spawn
# prediction and made it judge tall stacks one frame too pessimistically; docs/LEGITIMACY.md.) With
# NES_SPAWN_PREDICT=0 use NES_SPAWN_SETTLE=1.
export NES_SPAWN_PREDICT=${NES_SPAWN_PREDICT:-1}
export NES_HIDE_BOX=1 NES_FIRST_FRAME=1 NES_PICTURE_DELAY=${NES_PICTURE_DELAY:-1} NES_BLIND_FIRST=${NES_BLIND_FIRST:-1} NES_SPAWN_SETTLE=${NES_SPAWN_SETTLE:-0}
export NES_RISK_BUDGET=17:.9,14:.5  # no risky crash-zone clears below a 14-row stack (fixes level-157 deaths)
# numba bakes NES_SPAWN_SETTLE into its cache, so keep this bot's cache apart from the others.
export NUMBA_CACHE_DIR=${NUMBA_CACHE_DIR:-"$ROOT/.numba-cache/settle$NES_SPAWN_SETTLE"}
export NUMBA_NUM_THREADS=${NUMBA_NUM_THREADS:-3}  # playouts run on 3 planner threads
exec "$PY" -m nes_original.endurance --output "$OUT/seed$SEED" --mesen "$MESEN" --jit-deps "$JIT_DEPS"   --selector tuned-crash-map --weights dellacherie --beam 5 --reaction-frames 0 --late-plan retarget --alt-weights "$W/v8-wide154.json" --seeds "$SEED" $GOAL   --zone-weights "$W/nosingles-156-158.json" --zone-levels 300 300 --zone-ban 2 --zone-expect 4    --extra-zone "$W/dellacherie.json" 168 172 28 2 --extra-zone "$W/dellacherie.json" 173 173 4 2   --cpu-mask "$PLANNER" --emulator-cpu-mask "$EMULATOR" --transport pipe-blocking --verification-transport pipe   --nonactive-input neutral --stall-rescue-input a --stall-rescue-after 120 --stall-rescue-fallback right   --stall-rescue-primary-frames 8 --stall-grace-frames 2400   --no-softdrop-levels 155 156 157 158 159 160 161 162 163 164 165 166 167 168 169 170 171 172 173 174 175 176 177 178 179 180 181 182 183 184 185 186 187 188 189 190 191 192 193 194 195 196 197 198 199 200 201 202 203 204 205 206 207 208 209 210 211 212 213 214 215 216 217 218 219 220 221 222 223 224 225 226 227 228 229 230 231 232 233 234 235 236 237 238 239 240 241 242 243 244 245 246 247 248 250 251 252 254
