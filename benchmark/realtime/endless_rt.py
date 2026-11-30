"""Uncapped benchmark: play Orcacle (main, run-score-nextbox.sh settings) lap after lap until it dies.

Same game loop as nes-bot/tools/zone_sim.py play() (whole game from level 18), but with no line cap,
per-lap records (lines/points at every 255 -> 0 rebirth) and a resumable checkpoint per game, so a
2-hour process kill loses at most a few minutes. Each game writes OUT/game_<seed>.json when it ends.

  NES_HIDE_BOX=1 NES_SPAWN_SETTLE=0 NES_RISK_BUDGET=17:.9,14:.5 python3 endless.py NESBOT_DIR OUT SEED [SEED...] --hours 1.8
"""
import argparse
import json
import multiprocessing as mp
import os
import pickle
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument('nesbot')
ap.add_argument('out', type=Path)
ap.add_argument('seeds', type=int, nargs='+')
ap.add_argument('--hours', type=float, default=1.8)
ap.add_argument('--workers', type=int, default=4)
ap.add_argument('--max-lines', type=int, default=1000000)
ap.add_argument('--blind-first', action='store_true')
ARGS = ap.parse_args()
RT_SCALE = float(os.environ.get('RT_SCALE', 1.0))   # speed calibration: measured seconds x RT_SCALE (1.0 = this machine as is)
BLIND = ARGS.blind_first
DBG = []
sys.path.insert(0, ARGS.nesbot)
sys.path.insert(0, ARGS.nesbot+'/tools')
import zone_sim as Z  # noqa: E402
from zone_sim import sim, CrashMapPrioritizer, NEEDS_PUSHDOWN, piece_class, ZERO_LINE_CRASH, BANDS, Control  # noqa: E402

LEVEL_AT = list(Z.LEVEL_AT)
while len(LEVEL_AT) < ARGS.max_lines+10:
    LEVEL_AT.append(Z.after_clear(LEVEL_AT[-1], (len(LEVEL_AT)-1) % 25600, 1)[0])

W = ARGS.nesbot+'/nes_original/weights'
TABLE = '18-28:1:.36 29-153:.99:.05 154-175:.07:.24 176-243:1:.08 244-255:.11:0'.split()
CONFIG = dict(beam=5, zone_weights=W+'/nosingles-156-158.json', zone_levels=[300, 300], zone_ban=2, zone_expect=4,
              extra_zones=[(W+'/dellacherie.json', '168', '172', '28', '2'), (W+'/dellacherie.json', '173', '173', '4', '2')],
              preempt=True, risk_budget=True, trap_penalty=30., budget_table=None, reaction=0,
              alt_weights=W+'/v8-wide154.json', alt_levels=None, playout=None, late_prob=0., late_tall_prob=None,
              late_tall_rows=9, late_retarget=True,
              late_table=[(int(r.split(':')[0].split('-')[0]), int(r.split(':')[0].split('-')[1]),
                           float(r.split(':')[1]), float(r.split(':')[2])) for r in TABLE])


def height_holes(board):
    filled = board.any(axis=1)
    h = 0 if not filled.any() else 20-int(np.argmax(filled))
    return h, int((np.maximum.accumulate(board, axis=0) & ~board).sum())


def play(seed):
    config = CONFIG
    out = ARGS.out/f'game_{seed}.json'
    if out.exists():
        return json.loads(out.read_text())
    ck = ARGS.out/'ckpt'/f'{seed}.pkl'
    deadline = START + ARGS.hours*3600
    if time.time() > deadline and not ck.exists():
        return dict(seed=seed, result='not started')
    prio = CrashMapPrioritizer(Z._selector(config), preempt=True, risk_budget=True, trap_penalty=30.)
    if ck.exists():
        S = pickle.loads(ck.read_bytes())
        rng = np.random.default_rng(); rng.bit_generator.state = S['rng']
        prio.counts, prio.counts_known, prio.previous = S['counts'], S['counts_known'], S['previous']
        prio.accepted_risks = S['accepted_risks']
        g = S['g']
    else:
        rng = np.random.default_rng(seed)
        prio.counts = [0, 0, 0, 0, 0]
        prio.counts_known, prio.previous = True, (0, 0)
        lfsr = 0x8988
        for _ in range(int(rng.integers(1, 30000))):
            lfsr = sim._lfsr(lfsr)
        count = 0
        lfsr, count, current = sim._draw(lfsr, count, 0)
        lfsr, count, upcoming = sim._draw(lfsr, count, current)
        g = dict(lines=0, placements=0, level=LEVEL_AT[0], points=0, board=np.zeros((20, 10), np.bool_), lfsr=lfsr,
                 count=count, current=int(current), upcoming=int(upcoming), das=0, late_replans=0, hidden_boxes=0,
                 laps=[], bands=[[0]*8 for _ in BANDS], tail=[], wall=0.)
    states = np.zeros((sim.MAX_CANDIDATES, 9), np.int64)
    t0 = time.time()

    def save():
        g['wall'] += time.time()-t0
        ck.write_bytes(pickle.dumps(dict(rng=rng.bit_generator.state, counts=list(prio.counts),
                                         counts_known=prio.counts_known, previous=prio.previous,
                                         accepted_risks=prio.accepted_risks, g=g)))
        g['wall'] -= time.time()-t0

    def end(result, **extra):
        h, holes = height_holes(g['board'])
        lap_pts = [b['points']-a['points'] for a, b in zip([dict(points=0)]+g['laps'], g['laps'])]
        r = dict(seed=seed, result=result, laps_done=len(g['laps']), level=g['level'], lines=g['lines'],
                 points=g['points'], placements=g['placements'], laps=g['laps'], lap_points=lap_pts,
                 death_height=h, death_holes=holes, death_board=[''.join('#' if c else '.' for c in r) for r in g['board']],
                 tail=g['tail'], late_replans=g['late_replans'], late_frames=g.get('late_frames', 0), late_plans=g.get('late_plans', 0), blind_late=g.get('blind_late', 0), recheck_late=g.get('recheck_late', 0), plan_ms=round(g.get('plan_ms', 0.)), hidden_boxes=g['hidden_boxes'],
                 bands={f'{a}-{b}': v for (a, b), v in zip(BANDS, g['bands'])},
                 wall_s=round(g['wall']+time.time()-t0), **extra)
        out.write_text(json.dumps(r, indent=1))
        return r

    last_save = time.time()
    while g['lines'] < ARGS.max_lines:
        if time.time() > deadline:
            save()
            return dict(seed=seed, result='paused', laps_done=len(g['laps']), lines=g['lines'], points=g['points'])
        if time.time()-last_save > 300:
            save(); last_save = time.time()
        board, level, lines, current, upcoming, das = g['board'], g['level'], g['lines'], g['current'], g['upcoming'], g['das']
        gravity_level = min(level, 29)
        if sim.SPAWN_SETTLE == 0:
            state, failed = (5, 0, int(current), 0, das, 0, 0, 0), False
        else:
            state, failed = sim.frame(board, (5, 0, int(current), 0, das, 0, 0, 0), 0, gravity_level)
        if failed:
            return end('top_out', how='spawn blocked')
        p_late = 0.
        for lo, hi, p_low, p_tall in config['late_table']:
            if lo <= level <= hi:
                filled = board.any(axis=1)
                tall = filled.any() and 20-int(np.argmax(filled)) > config['late_tall_rows']
                p_late = p_tall if tall else p_low
                break
        late = p_late > 0 and rng.random() < p_late

        start = [0]
        def build(react):
            n = sim.candidates_at(board, state, gravity_level, 2, states, react, start[0])
            boards, cleared, dead, controls, frames = [], [], [], [], []
            seen = {}
            for i in range(n):
                result, c, d = sim.lock(board, int(states[i, 0]), int(states[i, 1]), int(states[i, 2]))
                key = (result.tobytes(), int(states[i, 4]), bool(d))
                if key in seen:
                    j = seen[key]
                    if int(states[i, 8]) < frames[j]:
                        controls[j], frames[j] = Control(states[i]), int(states[i, 8])
                    continue
                seen[key] = len(boards)
                boards.append(result.astype(np.uint8)); cleared.append(c); dead.append(d)
                controls.append(Control(states[i])); frames.append(int(states[i, 8]))
            return boards, cleared, dead, controls, frames

        def choose(lists, nxt=None):
            boards, cleared, dead, controls, frames = lists
            actions = SimpleNamespace(boards=boards, lines=np.asarray(cleared), terminal=np.asarray(dead),
                                      controls=controls)
            obs = SimpleNamespace(board=board.astype(np.uint8), level=level, lines=lines % 25600, score=999999,
                                  placements=g['placements'], next_orientation=int(upcoming if nxt is None else nxt))
            return prio(obs, SimpleNamespace(actions=actions))

        t_0 = time.perf_counter()
        if BLIND:
            # Spawn frame: NEXT picture not drawn yet. Plan one-ply (no next piece) and make only the first
            # input of that plan; replan with the next piece one frame later from where the piece is then.
            l0 = build(config['reaction'])
            if all(l0[2]):
                return end('top_out', how='no move survives')
            c0 = l0[3][choose(l0, -1)]
            o0 = int(current)
            hz = 2 if 5 > c0.x else 1 if 5 < c0.x else 0
            u0 = (hz | int(sim.ROTATE[o0, c0.orientation])) if c0.orientation != o0 else (hz if hz else 4)
            if os.environ.get('BLIND_ZERO'): u0 = 0
            DBG.append((int(current), c0.x, c0.orientation, u0))
            state, failed = sim.frame(board, state, u0, gravity_level)
            if failed:
                return end('top_out', how='blocked after first input')
            g['blind_moves'] = g.get('blind_moves', 0) + 1
            # Spawn-frame plan has its own one-frame budget (frame 0); count any overrun (should be ~0).
            g['blind_late'] = g.get('blind_late', 0) + ((time.perf_counter()-t_0)*RT_SCALE > 1/60)
            start[0] = 0 if os.environ.get('BLIND_RESTART') else 1

        # REAL TIME (rule 7): the plan's measured compute time is charged as frames. Whatever
        # exceeds one frame (1/60 s) makes the plan land that many frames late; the chosen board is
        # then re-checked from the later pose (retarget), and a replan is charged the same way.
        t_a = time.perf_counter()   # main plan (NEXT visible from frame 1): its own one-frame budget
        lists = build(config['reaction'])
        if all(lists[2]):
            return end('top_out', how='no move survives')
        index = choose(lists)
        row = prio.last_rows[index]
        late_frames = max(0, int(np.ceil((time.perf_counter()-t_a)*RT_SCALE*60))-1)
        g['plan_ms'] = g.get('plan_ms', 0.) + (time.perf_counter()-t_a)*1000
        g['late_frames'] = g.get('late_frames', 0) + late_frames
        g['late_plans'] = g.get('late_plans', 0) + bool(late_frames)
        late = bool(late_frames)
        if late_frames:
            target = lists[0][index]
            delay = late_frames
            for _ in range(4):
                t_b = time.perf_counter()
                lists = build(config['reaction']+delay)
                if all(lists[2]):
                    return end('top_out', how='no move survives (late piece)')
                same = [i for i, b in enumerate(lists[0]) if np.array_equal(b != 0, target != 0)]
                if same:
                    index = same[0]
                    extra = max(0, int(np.ceil((time.perf_counter()-t_b)*RT_SCALE*60))-1)
                    g['recheck_late'] = g.get('recheck_late', 0) + bool(extra)   # slow re-check: counted (should be ~0)
                    break
                g['late_replans'] += 1
                index = choose(lists)
                row = prio.last_rows[index]
                extra = max(0, int(np.ceil((time.perf_counter()-t_b)*RT_SCALE*60))-1)
                g['late_frames'] += extra
                delay += extra
                target = lists[0][index]
                if not extra:
                    break
        if BLIND and os.environ.get('BLIND_DEBUG') and len(DBG) < 200: print('dbg', DBG[-1], lists[3][index].x, lists[3][index].orientation, height_holes(board), len(lists[0]), flush=True)
        boards, cleared, dead, controls, frames = lists
        h, holes = height_holes(board)
        g['tail'] = (g['tail']+[dict(lines=lines, level=level, piece=int(current), next=int(upcoming), height=h,
                                     holes=holes, cleared=int(cleared[index]), late=bool(late))])[-40:]
        if dead[index]:
            return end('top_out', how='locked above the top')
        p = row['modelled_crash_probability'] if cleared[index] else 0.
        if (not cleared[index] and level in NEEDS_PUSHDOWN and piece_class(controls[index].orientation) in NEEDS_PUSHDOWN[level]
                and not row.get('hide_box')):
            actual = max(0, controls[index].soft_points - int(rng.random() < .35))
            if actual < 2:
                p = ZERO_LINE_CRASH[level].get(piece_class(controls[index].orientation), 0.)
        g['hidden_boxes'] += bool(row.get('hide_box'))
        if p and rng.random() < p:
            return end('crash', clear=int(cleared[index]), crash_p=float(p),
                       alert=str(row.get('alert') or (row.get('accepted_risk') or {}).get('alert')))
        g['board'] = boards[index].astype(np.bool_)
        g['das'] = controls[index].das
        new_level, g['lines'] = LEVEL_AT[lines+int(cleared[index])], lines+int(cleared[index])
        gained = int(sim.BASE_POINTS[int(cleared[index])])*(new_level+1)
        g['points'] += gained
        if cleared[index]:
            band = next(k for k, (a, b) in enumerate(BANDS) if a <= new_level <= b)
            for k, v in ((0, gained), (1, int(cleared[index])), (2, 4 if cleared[index] == 4 else 0), (3+int(cleared[index]), 1)):
                g['bands'][band][k] += v
        if new_level < level:  # rebirth 255 -> 0: lap finished
            g['laps'].append(dict(lines=g['lines'], points=g['points'], placements=g['placements']+1,
                                  wall_s=round(g['wall']+time.time()-t0)))
            last_save = 0  # save on the next loop pass, once the whole state has moved on
        g['level'] = new_level
        g['placements'] += 1
        lfsr = g['lfsr']
        for _ in range(frames[index] + 14 + (20 if cleared[index] else 0)):
            lfsr = sim._lfsr(lfsr)
        g['current'] = g['upcoming']
        g['lfsr'], g['count'], up = sim._draw(lfsr, g['count'], g['current'])
        g['upcoming'] = int(up)
    return end('line_cap')


if __name__ == '__main__':
    START = time.time()
    (ARGS.out/'ckpt').mkdir(parents=True, exist_ok=True)
    with mp.Pool(min(ARGS.workers, len(ARGS.seeds))) as pool:
        for r in pool.imap_unordered(play, ARGS.seeds):
            print(json.dumps({k: r[k] for k in ('seed', 'result', 'laps_done', 'lines', 'points') if k in r}), flush=True)
