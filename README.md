# Orcacle

[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
![Python 3.13](https://img.shields.io/badge/python-3.13-blue.svg)
![Emulator: MesenCE 2.2.1](https://img.shields.io/badge/emulator-MesenCE%202.2.1-orange.svg)

Orcacle is a bot that plays the original NES Tetris (USA, NTSC, A-Type) for the highest score it
can. It survives the whole level cycle, from level 18 to level 255 and around again, while playing
fairly: it sees only what a human player sees, and the game never waits for it.

> **Draft.** Items marked **[OPEN]** are filled in when the last replay checks finish.

## Results

25 real-time games in the MesenCE emulator. A game counts only after its recorded button presses
are replayed from power-on and match exactly. A *lap* is one 810-line cycle (level 18 up to 255).

| | Result |
|---|---|
| Games played | 25 |
| Best game | **[OPEN]** laps, **[OPEN]** points, replay-verified: **[OPEN]** |
| Average lap count | **[OPEN]** |
| Points per lap | about 88M on average, about 100M on lap 1 **[OPEN: final]** |
| Chance of dying per lap | about 2.9% so far (19 deaths), **[OPEN: final]** |

## Fair play

Next piece read from the screen only; board and counters from memory one frame late; no random
state or hidden values; no writes to RAM or ROM; real-time play; replay-verified results.
Full rules and audits: [nes-bot/docs/LEGITIMACY.md](nes-bot/docs/LEGITIMACY.md).

## How it works

For every piece, Orcacle lists each spot it can legally reach, scores the resulting boards, and
looks ahead over likely next pieces (weighted by the game's published odds). It builds toward
tetrises, clears rows when the stack gets high, and avoids line clears that could crash the game's
ROM at high levels. Full write-up: [nes-bot/docs/NES-255.md](nes-bot/docs/NES-255.md).

## Run it

You need Python 3.13 and a portable [MesenCE 2.2.1](https://github.com/nesdev-org/MesenCE/releases/tag/2.2.1).
The game image comes with the `gym-tetris` dependency and is not included. Setup:
[nes-bot/docs/SETUP.md](nes-bot/docs/SETUP.md).

```bash
sh nes-bot/tools/run-score-nextbox.sh 957        # one lap to level 255
python -m pytest -q                              # tests (emulator tests skip without MesenCE)
```

The seed is the number of frames waited on the menu, which fixes the piece sequence. Long
real-time benchmark games: [benchmark/README.md](benchmark/README.md).

## Repository map

| Path | What it is |
|---|---|
| [`nes-bot/nes_original/`](nes-bot/nes_original/README.md) | The bot: planner, simulator, crash model, controller |
| [`nes-bot/nes/`](nes-bot/nes/README.md) | NES rules engine |
| [`nes-bot/tools/`](nes-bot/tools/README.md) | Launchers, simulator, replay viewer |
| [`nes-bot/docs/`](nes-bot/docs/) | How it works, results, setup, fair-play notes |
| [`benchmark/`](benchmark/README.md) | Scripts for long games and replay checks |

Contributing: [CONTRIBUTING.md](CONTRIBUTING.md).

## Limits

Verified in an emulator, not on NES hardware. Replays only verify on the exact emulator build that
played them, so checks of 100-lap games take days. Death rates come from few games.

## Credits

[HydrantDude](https://github.com/kirjavascript/TetrisGYM) (crash research),
[MesenCE](https://github.com/nesdev-org/MesenCE),
[TetrisNESDisasm](https://github.com/CelestialAmber/TetrisNESDisasm),
[MeatFighter](https://meatfighter.com/nintendotetrisai/),
[negative-seven](https://negative-seven.github.io/tetris_explained/#high-levels--crashing-the-game),
[StackRabbit](https://github.com/GregoryCannon/StackRabbit),
[BetaTetris](https://github.com/BetaTetris/betatetris-tablebase),
[nes-py](https://github.com/Kautenja/nes-py), [gym-tetris](https://github.com/Kautenja/gym-tetris).

Tetris is a trademark of The Tetris Company. Independent research project, not affiliated with or
endorsed by Nintendo or The Tetris Company. MIT License, see [LICENSE](LICENSE).
