"""The NEXT-box samples read from one getScreenBuffer() call equal per-pixel getPixel reads.

Real-core test, opt in via NES_MESEN_EXE (and NES_ROM_PATH if the ROM is not bundled). It plays a short
game through a test copy of the bridge that reads every sampled pixel both ways and stops the emulator
on the first difference, so any mismatch fails the run.
"""
import os
import tempfile
import unittest
from pathlib import Path

from nes_original.mesen import MesenGame

LOOKUP = '      local c = screen[y * 256 + x + 1]'
CHECK = ('      local c = screen[y * 256 + x + 1]\n'
         '      if c ~= emu.getPixel(x, y) then fail("preview_buffer_mismatch") end')


@unittest.skipUnless(os.environ.get('NES_MESEN_EXE'),
    'Set NES_MESEN_EXE to an initialized dedicated portable MesenCE build')
class PreviewBufferTest(unittest.TestCase):
    def test_buffer_matches_get_pixel(self):
        source = (Path(__file__).resolve().parents[1] / 'nes_original' / 'mesen_bridge.lua').read_text()
        self.assertEqual(source.count(LOOKUP), 1)
        with tempfile.TemporaryDirectory() as folder:
            bridge = Path(folder) / 'bridge_check.lua'
            bridge.write_text(source.replace(LOOKUP, CHECK))
            game = MesenGame(executable=os.environ['NES_MESEN_EXE'], session_root=Path(folder) / 'sessions',
                             transport='pipe-blocking', affinity=None)
            game.bridge = bridge
            with game:
                game.reset(start_level=18, seed=95)
                for frame in range(3000):
                    # Neutral, with a Select press now and then so hidden and shown boxes are both covered.
                    game._step_raw(4 if frame % 400 == 0 else 0)


if __name__ == '__main__':
    unittest.main()
