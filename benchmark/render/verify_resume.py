"""Fresh replay from power-on of a recorded input proof (same check as verify_batch / verify_progress), but with
checkpoints so a machine restart doesn't lose hours: every CKPT_EVERY inputs the emulator snapshot and the
replay's Python state are saved in $VRESUME; rerunning the same command continues from the last one.

Only difference to the original check: it runs with bridge_resume.lua (the original bridge plus an inert
snapshot save/load, diff shown in the checkpoint notes) so the record's bridge hash is compared everywhere else
but the bridge. The end check is unchanged: final RAM hash, screen hash, result, placements must equal the record.
Usage: verify_resume.py PROOF.json OUTDIR GOAL_LEVEL   (env VRESUME=checkpoint dir, CKPT_EVERY=10000)"""
import hashlib, json, os, pickle, shutil, sys, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
proof, out, goal = sys.argv[1], Path(sys.argv[2]), int(sys.argv[3])
VR = Path(os.environ['VRESUME']); VR.mkdir(parents=True, exist_ok=True)
EVERY = int(os.environ.get('CKPT_EVERY', 10000))
BRIDGE = HERE / 'bridge_resume.lua'
from nes_original.mesen import MesenGame

DELAY_STATE = ('_shown', '_shown_placements', '_pending_track', '_last_buttons', '_predicted', 'predictions',
               'prediction_misses', '_spawner', '_seen_next', '_spawn_next', 'spawn_predictions')
_init = MesenGame.__init__
def _init2(self, *a, **k):
    _init(self, *a, **k)
    self.bridge = BRIDGE
    self.real_bridge_sha = self.identity['bridge_sha256']
    self.identity['bridge_sha256'] = hashlib.sha256(BRIDGE.read_bytes()).hexdigest()
    self._save_next = False
MesenGame.__init__ = _init2
_publish = MesenGame._publish
def _publish2(self, text):
    if getattr(self, '_save_next', False) and ' action ' in text:
        text = text.replace(' action ', ' actsave '); self._save_next = False
    return _publish(self, text)
MesenGame._publish = _publish2

def launch_from(game, snap):
    w = VR / f'load-{os.getpid()}.lua'
    w.write_text('MESEN_BRIDGE_LOAD=' + json.dumps(str(snap)) + '\ndofile(' + json.dumps(BRIDGE.as_posix()) + ')\n')
    real = game.bridge; game.bridge = w
    try: game._launch()
    finally: game.bridge = real

def save_ckpt(game):
    snap = game.session_dir / 'checkpoint.mss'
    if not snap.is_file(): return False
    new = VR / 'ckpt.new'; shutil.rmtree(new, ignore_errors=True); new.mkdir()
    shutil.copyfile(snap, new / 'state.mss')
    (new / 'inputs.bin').write_bytes(bytes(game.inputs))
    (new / 'py.pkl').write_bytes(pickle.dumps(dict(tracker=game._tracker, active_age=game._active_age,
        unknown_previews=game._unknown_previews, delay={k: getattr(game, k, None) for k in DELAY_STATE})))
    (new / 'meta.json').write_text(json.dumps(dict(inputs=len(game.inputs), placements=game.placements,
        start_frame=game.start_frame, start_level=game.start_level, seed=game.seed,
        ram_sha256=hashlib.sha256(game._ram.tobytes()).hexdigest())))
    old, cur = VR / 'ckpt.old', VR / 'ckpt'
    shutil.rmtree(old, ignore_errors=True)
    if cur.exists(): cur.rename(old)
    new.rename(cur); snap.unlink()
    return True

def find_ckpt():
    for n in ('ckpt', 'ckpt.old'):
        if (VR / n / 'meta.json').is_file(): return VR / n

out.mkdir(parents=True, exist_ok=True)
rec = json.loads(Path(proof).read_text(encoding='utf-8-sig'))
inputs = bytes.fromhex(rec['input_hex'])
t0 = time.time()
row = dict(proof=proof, verified=False)
try:
    game = MesenGame(executable=os.environ.get('NES_MESEN_EXE', '/home/claude/mesen/Mesen'), session_root=str(out / 'sessions'), affinity=2,
                     process_timeout=43200)
    ident = dict(game.identity); ident['bridge_sha256'] = rec['identity']['bridge_sha256']
    if rec['rom_sha256'] != game.rom_sha256 or rec['identity'] != ident:
        raise ValueError('Replay game, core executable or settings profile differs (bridge hash excluded)')
    ck = find_ckpt()
    with game:
        if ck is None:
            game.reset(start_level=rec['start_level'], seed=rec['menu_wait_seed'])
            boot = len(game.inputs)
            if bytes(game.inputs) != inputs[:boot] or game.start_frame != rec['start_frame']:
                raise ValueError('Boot controller trace did not reproduce')
            index = boot
        else:
            meta = json.loads((ck / 'meta.json').read_text())
            st = pickle.loads((ck / 'py.pkl').read_bytes())
            game.started = False
            game._tracker, game._active_age, game._unknown_previews = st['tracker'], st['active_age'], st['unknown_previews']
            for k, v in st['delay'].items(): setattr(game, k, v)
            game.inputs = bytearray((ck / 'inputs.bin').read_bytes())
            assert len(game.inputs) == meta['inputs'] and bytes(game.inputs) == inputs[:meta['inputs']]
            game.placements, game.start_frame = meta['placements'], meta['start_frame']
            game.start_level, game.seed = meta['start_level'], meta['seed']
            game._nmi_stalled = game._semantic_stalled = 0
            game.stall_events = []; game.journal_fault = None
            launch_from(game, ck / 'state.mss'); game.started = True
            if hashlib.sha256(game._ram.tobytes()).hexdigest() != meta['ram_sha256']:
                raise RuntimeError('Resumed RAM differs from checkpoint')
            game.observe()
            index = meta['inputs']
            print(f'resumed from {ck.name} at input {index}', flush=True)
        want_save = False
        for index in range(index, len(inputs)):
            if want_save or (index % EVERY == 0 and index):
                game._save_next = True; want_save = True
            game.step(inputs[index])
            if want_save and not game._save_next:
                want_save = False
                if save_ckpt(game): print(f'{time.time()-t0:.0f}s checkpoint at input {len(game.inputs)}', flush=True)
            if len(game.inputs) % 5000 == 0: print(f'{time.time()-t0:.0f}s input {len(game.inputs)}', flush=True)
        actual = game.replay()
        if actual['fingerprint'] != rec['fingerprint'] or actual['result'] != rec['result']:
            raise ValueError('Replay diverged from recorded RAM, RGB, clock or game result')
        if not game.observe().level >= goal: raise ValueError('goal not reached')
        row.update(verified=True, level=int(game.observe().level), result=rec['result'], placements=game.placements)
except Exception as e:
    import traceback; row.update(error=repr(e), traceback=traceback.format_exc())
row['wall_seconds'] = time.time() - t0
(out / 'report.json').write_text(json.dumps(row, indent=2) + '\n'); print(json.dumps(row)[:600])
