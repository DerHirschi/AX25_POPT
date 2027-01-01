"""
PRIO 26 S3: the core and the AX.25 layer must not load the sound module themselves.

- AST check: core/ and ax25/ never import sound.popt_sound at module level
- subprocess check: importing the core and the AX.25 connection leaves sound.popt_sound unloaded
- NullSound has the public API of POPT_Sound and lets close_sound_PH() finish at once
"""
import ast
import inspect
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARDED_DIRS = ('core', 'ax25')
SOUND_MOD = 'sound.popt_sound'


def _module_level_imports(tree):
    """ Imports outside of any function or class body """
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                yield alias.name
        elif isinstance(node, ast.ImportFrom) and node.module:
            yield node.module
        elif isinstance(node, (ast.If, ast.Try)):
            sub = ast.Module(body=list(ast.iter_child_nodes(node)), type_ignores=[])
            for name in _module_level_imports(sub):
                yield name


class TestNoSoundImportInCore(unittest.TestCase):
    def test_no_module_level_sound_import(self):
        offenders = []
        for top in GUARDED_DIRS:
            for dirpath, _dirs, files in os.walk(os.path.join(ROOT, top)):
                for name in files:
                    if not name.endswith('.py'):
                        continue
                    path = os.path.join(dirpath, name)
                    with open(path, encoding='utf-8') as f:
                        tree = ast.parse(f.read(), filename=path)
                    for mod in _module_level_imports(tree):
                        if mod == SOUND_MOD or mod.startswith(SOUND_MOD + '.'):
                            offenders.append(os.path.relpath(path, ROOT))
        self.assertEqual(offenders, [], "core/ax25 must use popt_handler.get_sound_modul()")

    def test_import_does_not_load_sound(self):
        code = ("import sys\n"
                "import core.popt_core\n"
                "import ax25.ax25_l3.ax25Connection\n"
                "print('LOADED' if %r in sys.modules else 'CLEAN')\n" % SOUND_MOD)
        res = subprocess.run([sys.executable, '-c', code], cwd=ROOT,
                             capture_output=True, text=True, timeout=120)
        self.assertEqual(res.returncode, 0, res.stderr[-2000:])
        self.assertEqual(res.stdout.strip().splitlines()[-1], 'CLEAN')


class TestNullSound(unittest.TestCase):
    def setUp(self):
        from sound.null_sound import NullSound
        self.snd = NullSound()

    def test_api_parity(self):
        from sound.popt_sound import POPT_Sound
        public = [n for n, _ in inspect.getmembers(POPT_Sound, callable) if not n.startswith('_')]
        self.assertTrue(public)
        for name in public:
            self.assertTrue(callable(getattr(self.snd, name, None)), name)
            want = list(inspect.signature(getattr(POPT_Sound, name)).parameters)
            have = list(inspect.signature(getattr(type(self.snd), name)).parameters)
            self.assertEqual(have, want, name)
        self.assertFalse(self.snd.master_sound_on)
        self.assertFalse(self.snd.master_sprech_on)

    def test_silent(self):
        self.assertFalse(self.snd.sprech('MD1ABC', wait=False))
        self.assertFalse(self.snd.sound_play('x.wav'))
        self.assertEqual(self.snd.get_sound_thread(), [])
        self.assertFalse(self.snd.is_gTTS())
        self.assertEqual(self.snd.set_speech_engine('gtts'), 'local')

    def test_close_sound_ph_does_not_wait(self):
        # PoPTCore.close_sound_PH() asks is_quit(); the caller waits until it is True
        from core.popt_core import PoPTCore
        ph = SimpleNamespace(_sound=self.snd)
        self.assertTrue(PoPTCore.close_sound_PH(ph))


class TestLoadSound(unittest.TestCase):
    def test_no_gui_null_sound(self):
        from core.popt_core import _load_sound
        from sound.null_sound import NullSound
        self.assertIsInstance(_load_sound(False), NullSound)

    def test_import_error_null_sound(self):
        from core.popt_core import _load_sound
        from sound.null_sound import NullSound
        with mock.patch.dict(sys.modules, {SOUND_MOD: None}):
            with self.assertLogs('PoPT', level='WARNING'):
                self.assertIsInstance(_load_sound(True), NullSound)

    def test_gui_real_sound(self):
        from core.popt_core import _load_sound
        from sound.popt_sound import SOUND
        self.assertIs(_load_sound(True), SOUND)


class TestSetDestCallSpeech(unittest.TestCase):
    """ ax25Connection: tolerant handler lookup (tests often build popt_handler as SimpleNamespace) """

    def test_source_uses_handler(self):
        path = os.path.join(ROOT, 'ax25', 'ax25_l3', 'ax25Connection.py')
        with open(path, encoding='utf-8') as f:
            src = f.read()
        # since CORE-54 (R49) the connect-script hop speaks through connection_manager.announce_call: tolerant
        # lookup on the handler, the sound module only in the connection manager (user channels 1-10 only)
        # GCV-76: the detection is the module function onward_rx(conn, ...) (also for L4 / local sessions)
        self.assertIn("getattr(getattr(conn._popt_handler, 'connection_manager', None), 'announce_call', None)", src)
        self.assertNotIn(".sprech(", src)
        with open(os.path.join(ROOT, 'core', 'connection_manager.py'), encoding='utf-8') as f:
            self.assertIn("self._sound().sprech(text, wait=False)", f.read())


if __name__ == '__main__':
    unittest.main()
