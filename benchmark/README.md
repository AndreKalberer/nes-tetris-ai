# Real-game benchmark scripts

Scripts that played the real Mesen games (Orcacle with PR 40 + 41, real time, replay-verified) and
checked their replays. They were kept on the `bench/render` branch and in the project files until the
wrap-up. Bot code is in `nes-bot/`; these only run it.

| Path | What it is |
|---|---|
| `render/play3.py` | Plays one real Mesen game with the screen-read NEXT box. Saves a checkpoint every few minutes and resumes after a restart. |
| `render/bridge_resume.lua` | The Mesen bridge plus an inert save/load for those checkpoints. |
| `render/verify_resume.py` | Replays a saved input proof from power-on and compares final RAM, screen and result (checkpointed). A proof only verifies on the exact Mesen build that played it. |
| `render/Dockerfile`, `entrypoint.sh`, `status.sh`, `seeds-*.txt` | The Render.com worker that ran the first games (`GH_TOKEN` comes from the environment, never from the repo). |
| `local-games/local-games-play-v2.sh SEED` | Runs one game on a cloud sandbox in 6900 s chunks, resuming from `benchmark/local-games/seed<N>/`. Paths inside are the sandbox's; edit them for another machine. |
| `local-games/local-games-compress3.sh` | Lossless gzip of finished games' big input files (original restored if anything fails). |

The game ROM is not in the repo: install it as described in `nes-bot/docs/SETUP.md` and point
`NES_ROM_PATH` at it.
