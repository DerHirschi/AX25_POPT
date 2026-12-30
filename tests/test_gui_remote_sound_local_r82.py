"""R82 (KOORDINATION, decision A on GUI-2-308): the remote GUI plays cues and speech on its own computer with its own
settings - gui/guiMain/sound_access never sends sound.cue / sound.speak to the core from there (an admin's sounded
at the core's computer, an operator's were refused and audited). Tk-free.

  * the GUI on the core's computer: unchanged - cue / speak go to the core, the local player is never loaded
  * the remote GUI: cue / speak / speaking / sound_on / speech_on use the local player (this computer's switches),
    no core call; state() / set_flags stay the core's
  * no player (no audio libraries): silent, False, done(False), no exception, logged once
  * the import proof (condition 2): loading the player in a GUI process pulls no core module but sound.*, starts
    no thread and opens no port
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import subprocess
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import sound_access as sa

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')


class FakePlayer:
    def __init__(self, sound_on=True, sprech_on=True):
        self.master_sound_on, self.master_sprech_on = sound_on, sprech_on
        self.played, self.said, self._speech_q = [], [], []

    def _speech_busy(self):
        return False

    def sprech(self, text, wait=True):
        if not (self.master_sound_on and self.master_sprech_on):
            return False
        self.said.append((text, wait))
        self._speech_q.append(text)
        return True

    def _cue(name):
        def play(self):
            self.played.append(name)
            return self.master_sound_on
        return play
    bell_sound = _cue('bell')
    rx_beep_sound = _cue('rx_beep')
    new_aprs_mail_sound = _cue('aprs_mail')
    new_bbs_mail_sound = _cue('bbs_mail')


class Base(unittest.TestCase):
    REMOTE = False

    def setUp(self):
        self.owner = SimpleNamespace()
        self.calls = []
        self.player = FakePlayer()
        self.loaded = []
        for patch in (
                mock.patch.object(sa, 'remote', side_effect=lambda owner: self.REMOTE),
                mock.patch.object(sa, 'results_ready', return_value=True),
                mock.patch.object(sa, 'core_call_result',
                                  side_effect=lambda owner, cmd, done, **a: self.calls.append((cmd, a)) or 5),
                mock.patch.object(sa, 'local_player', side_effect=lambda: self.loaded.append(1) or self.player)):
            patch.start()
            self.addCleanup(patch.stop)


class TestLocalGuiUnchanged(Base):
    def test_cue_and_speak_go_to_the_core(self):
        self.assertTrue(sa.cue(self.owner, sa.CUE_BELL))
        self.assertTrue(sa.speak(self.owner, 'Kanal 1'))
        self.assertEqual([n for n, _a in self.calls], ['sound.cue', 'sound.speak'])
        self.assertEqual(self.loaded, [])                   # the local player is never loaded here
        self.assertTrue(sa.speaking(self.owner))


class TestRemoteGuiPlaysHere(Base):
    REMOTE = True

    def test_cues_play_here_without_a_core_call(self):
        for name in sa.CUES:
            self.assertTrue(sa.cue(self.owner, name))
        self.assertEqual(self.player.played, ['bell', 'rx_beep', 'aprs_mail', 'bbs_mail'])
        self.assertEqual(self.calls, [])

    def test_speech_here_done_at_once(self):
        got = []
        self.assertTrue(sa.speak(self.owner, 'Kanal 2 . MD1ABC .', wait=False, done=got.append))
        self.assertEqual(got, [True])
        self.assertEqual(self.player.said, [('Kanal 2 . MD1ABC .', False)])
        self.assertTrue(sa.speaking(self.owner))
        self.assertEqual(self.calls, [])

    def test_own_switches_decide(self):
        self.assertTrue(sa.sound_on(self.owner))
        self.assertTrue(sa.speech_on(self.owner))
        self.player.master_sprech_on = False
        self.assertFalse(sa.speech_on(self.owner))
        got = []
        self.assertFalse(sa.speak(self.owner, 'x', done=got.append))
        self.assertEqual(got, [False])
        self.player.master_sound_on = False
        self.assertFalse(sa.sound_on(self.owner))
        self.assertFalse(sa.cue(self.owner, sa.CUE_BELL))
        self.assertEqual(self.calls, [])

    def test_no_player_silent(self):
        self.player = None
        got = []
        self.assertFalse(sa.cue(self.owner, sa.CUE_BELL))
        self.assertFalse(sa.speak(self.owner, 'x', done=got.append))
        self.assertEqual(got, [False])
        self.assertFalse(sa.speaking(self.owner))
        self.assertFalse(sa.speech_on(self.owner))
        self.assertEqual(self.calls, [])

    def test_unknown_cue_still_refused(self):
        with self.assertRaises(ValueError):
            sa.cue(self.owner, 'nope')


class TestRemoteFlag(unittest.TestCase):
    def test_remote_from_the_mirror_fail_closed(self):
        from gui.guiMain import ui_access
        with mock.patch.object(ui_access, 'mirror_of', return_value=SimpleNamespace(remote=True)):
            self.assertTrue(sa.remote(object()))
        with mock.patch.object(ui_access, 'mirror_of', return_value=SimpleNamespace(remote='yes')):
            self.assertFalse(sa.remote(object()))
        with mock.patch.object(ui_access, 'mirror_of', side_effect=RuntimeError('no window')):
            self.assertFalse(sa.remote(object()))

    def test_player_load_failure_logged_once(self):
        with mock.patch.dict(sa._LOCAL, {'player': None, 'failed': False}), \
                mock.patch.dict(sys.modules, {'sound.popt_sound': None}), \
                mock.patch.object(sa.logger, 'warning') as warn:
            self.assertIsNone(sa.local_player())
            self.assertIsNone(sa.local_player())
            self.assertEqual(warn.call_count, 1)


PROOF = r"""
import sys, threading, socket
# R82 (KOORDINATION): counted is network use - connect, connect_ex, bind, sendto - not the creation of a socket:
# urllib3 (gTTS -> requests, installed on some hosts) creates one at import, binds it to ('::1', 0) and closes it
# to probe IPv6 (util.connection._has_ipv6), which never reaches the network: a loopback bind to port 0 is left out
used = []
def _spy(name):
    orig = getattr(socket.socket, name)
    def spy(self, *a, **k):
        addr = a[0] if a else None
        probe_bind = name == 'bind' and isinstance(addr, tuple) and addr[:2] in (('::1', 0), ('127.0.0.1', 0))
        if not probe_bind:              # urllib3's _has_ipv6: bind to loopback, port 0, closed - no traffic
            used.append((name, a))
        return orig(self, *a, **k)
    setattr(socket.socket, name, spy)
for _name in ('connect', 'connect_ex', 'bind', 'sendto'):
    _spy(_name)
import cli
from gui.guiMain import sound_access
import cfg.popt_config, fnc.os_fnc, cfg.logger_config   # a running GUI has them
core = {'cfg', 'core', 'ax25', 'ax25aprs', 'bbs', 'UserDB', 'prp', 'schedule', 'automation', 'cli', 'fnc',
        'converse', 'sound', 'mesh', 'netrom'}
before, threads, n_used = set(sys.modules), threading.active_count(), len(used)
player = sound_access.local_player()
new = sorted(m for m in set(sys.modules) - before if m.split('.')[0] in core and m.split('.')[0] != 'sound')
print('PLAYER', player is not None)
print('NEW', new)
print('THREADS', threading.active_count() - threads)
print('SOCKETS', len(used) - n_used)
print('USED', used[n_used:])
probe, n_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM), len(used)
try:
    probe.connect_ex(('127.0.0.1', 9))          # counter-check: the spy sees a real network use
finally:
    probe.close()
print('PROBE', len(used) - n_probe)
"""


class TestImportProof(unittest.TestCase):
    def test_player_pulls_only_sound(self):
        """ condition 2: in a fresh process (the GUI's modules loaded) the player brings no core module but sound.*,
            no thread, no network use (a socket created and closed at import, as urllib3's IPv6 probe, is none) """
        env = dict(os.environ, PYTHONPATH=ROOT + os.pathsep + os.path.join(ROOT, 'tests'))
        out = subprocess.run([sys.executable, '-c', PROOF], cwd=ROOT, env=env, capture_output=True, text=True,
                             timeout=120)
        lines = dict(line.split(' ', 1) for line in out.stdout.splitlines() if ' ' in line and line.split(' ', 1)[0]
                     in ('PLAYER', 'NEW', 'THREADS', 'SOCKETS', 'PROBE'))
        self.assertEqual(lines.get('PLAYER'), 'True', out.stderr[-2000:])
        self.assertEqual(lines.get('NEW'), '[]', out.stdout)
        self.assertEqual(lines.get('THREADS'), '0')
        self.assertEqual(lines.get('PROBE'), '1', out.stdout)            # the spy is not blind
        self.assertEqual(lines.get('SOCKETS'), '0', out.stdout)          # no connect/bind/sendto (R82: not creation)


if __name__ == '__main__':
    unittest.main()
