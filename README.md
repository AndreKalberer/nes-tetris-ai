# Orcacle

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
![Emulator: MesenCE 2.2.1](https://img.shields.io/badge/emulator-MesenCE%202.2.1-orange.svg)

Orcacle is a bot that plays the original NES Tetris (USA, NTSC, A-Type) for the highest score it
can. It survives the whole level cycle, from level 18 to level 255 and around again, and it plays
fairly: it sees only what a human player sees, and it presses buttons in real time.

> **Draft.** Items marked **[OPEN]** are filled in when the last games finish their replay checks.

## Results

All games are real-time games in the MesenCE emulator. A result counts only after its recorded
button presses are replayed from power-on and match exactly.

| | Laps | Points | Status |
|---|---|---|---|
| Longest verified game (earlier bot version, seed 7082) | 107 | 9.39B | Replay-verified |
| Best game of the final bot (seed 7424) | 103 | 9.26B | **[OPEN]** replay check running |
| Final bot, all 25 games | **[OPEN]** | **[OPEN]** | **[OPEN]** |

A *lap* is one 810-line cycle of levels (level 18 up to 255, then back to 0). Typical scoring is
about 88M points per lap, and about 100M on the first lap.

**Chance of dying per lap** (top-outs plus rare ROM crashes): about 6.4% for the earlier version
and about 2.9% for the final one, based on 19 deaths so far. **[OPEN: final rate after 25 games]**

Numbers from before the fair-play fixes (about 101M per lap, 98.5% survival, 19.24B) and all
simulator numbers are upper bounds, not results.

## Fair play

The bot follows seven rules, audited twice:

1. It reads the next piece from the screen picture of the NEXT box, never from memory.
2. Board, piece, level, lines and score come from memory only one frame late, so they match the screen.
3. It never reads the random-number state or any hidden value, and never predicts real pieces.
   It only weights pieces by the randomizer's published odds.
4. It never writes to RAM or ROM. Savestates are crash recovery only, never a retry.
5. Allowed: the Select trick (only when it reveals no hidden piece), reading faint pixels on
   glitched-color levels, and up to 30 button taps per second.
6. Results count only when replay-verified from power-on.
7. Real time: the game never pauses while the bot plans.

Details: [nes-bot/docs/LEGITIMACY.md](nes-bot/docs/LEGITIMACY.md).

## How it works

1. **Find every reachable spot** for the current piece, using only legal timed inputs, starting on
   the frame the piece appears.
2. **Score each resulting board** on 25 features (holes, bumpiness, well depth, tetris-ready and
   more) using hand-tuned weights.
3. **Look ahead.** The best moves are played forward over the likely next pieces, weighted by the
   randomizer's odds, and a small neural net estimates the points a board will still earn.
4. **Switch modes.** *Tetris mode* keeps one column open and builds toward tetrises. *Burn mode*
   clears rows when the stack gets high. *Safe mode* plays levels where points are not worth the risk.
5. **Avoid ROM crashes.** At high levels some line clears make the score routine overrun and crash
   the game. A crash-timing model rates every clear, and the bot picks a safe one.

Full write-up: [nes-bot/docs/NES-255.md](nes-bot/docs/NES-255.md).

## Run it

You need Python 3.13 and a portable [MesenCE 2.2.1](https://github.com/nesdev-org/MesenCE/releases/tag/2.2.1).
The game image comes with the `gym-tetris` dependency and is not included here.
Setup steps for Windows and Linux: [nes-bot/docs/SETUP.md](nes-bot/docs/SETUP.md).

```bash
sh nes-bot/tools/run-score-nextbox.sh 957        # one lap to level 255
sh nes-bot/tools/run-score-nextbox.sh 957 511    # keep going around again
python -m pytest -q                              # tests (emulator tests skip without MesenCE)
```

The seed is the number of frames waited on the menu, which fixes the piece sequence. Every game is
replay-checked when it ends. Test changes in the simulator first (`nes-bot/tools/zone_sim.py`);
see [nes-bot/tools/README.md](nes-bot/tools/README.md). Long real-time benchmark games:
[benchmark/README.md](benchmark/README.md).

## Repository map

| Path | What it is |
|---|---|
| [`nes-bot/nes_original/`](nes-bot/nes_original/README.md) | The bot: planner, simulator, crash model, controller, emulator driver |
| [`nes-bot/nes/`](nes-bot/nes/README.md) | NES rules engine: pieces, gravity, randomizer, legal inputs |
| [`nes-bot/tools/`](nes-bot/tools/README.md) | Launchers, simulator, net training, replay viewer |
| [`nes-bot/docs/`](nes-bot/docs/) | How it works, verified results, setup, fair-play notes |
| [`benchmark/`](benchmark/README.md) | Scripts for long real-time games and replay checks |
| `nes-bot/tests/` | Tests, including simulator golden files |

Contributing: [CONTRIBUTING.md](CONTRIBUTING.md). Earlier experiments (a DQN, a modern-rules
version) are in git history before commit `6d85b58`.

## Limits

- Verified in an emulator, not on NES hardware.
- A Mesen replay only verifies on the exact emulator build that played it, so checks of 100-lap
  games take days.
- Death rates come from a small number of games and have wide error bars.

## Credits

[HydrantDude](https://github.com/kirjavascript/TetrisGYM) (crash research),
[MesenCE](https://github.com/nesdev-org/MesenCE),
[TetrisNESDisasm](https://github.com/CelestialAmber/TetrisNESDisasm),
[MeatFighter](https://meatfighter.com/nintendotetrisai/),
[negative-seven](https://negative-seven.github.io/tetris_explained/#high-levels--crashing-the-game),
[StackRabbit](https://github.com/GregoryCannon/StackRabbit) (playouts),
[BetaTetris](https://github.com/BetaTetris/betatetris-tablebase) (next-box idea),
[nes-py](https://github.com/Kautenja/nes-py) and [gym-tetris](https://github.com/Kautenja/gym-tetris).

Tetris is a trademark of The Tetris Company. This is an independent research project, not
affiliated with or endorsed by Nintendo or The Tetris Company.

MIT License, see [LICENSE](LICENSE).
