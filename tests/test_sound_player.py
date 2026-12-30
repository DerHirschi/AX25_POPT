import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

from cfg import log_helpers
from log_capture import LogCapture
from sound import player as player_mod
from sound.player import Player


class _Proc:
    """ subprocess.Popen stand-in """
    def __init__(self, argv, **kwargs):
        self.argv, self.kwargs = argv, kwargs
        self.returncode = None
        self.terminated = False

    def poll(self):
        return self.returncode

    def terminate(self):
        self.terminated = True
        self.returncode = -15

    def wait(self, timeout=None):
        return self.returncode

    def kill(self):
        self.returncode = -9


class TestPlayer(unittest.TestCase):
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, 'data', 'sound'))
        self.wav = os.path.join(self.root, 'data', 'sound', 'bell.wav')
        open(self.wav, 'wb').close()
        self.outside = os.path.join(self.root, 'evil.wav')
        open(self.outside, 'wb').close()
        self.procs = []

    def tearDown(self):
        shutil.rmtree(self.root, ignore_errors=True)

    def _popen(self, argv, **kwargs):
        p = _Proc(argv, **kwargs)
        self.procs.append(p)
        return p

    def _which(self, *available):
        return lambda prog: f'/usr/bin/{prog}' if prog in available else None

    def test_no_temp_folder_on_start(self):
        with mock.patch.object(player_mod.tempfile, 'gettempdir', lambda: self.root):
            Player(self.root, platform='linux')
        self.assertFalse([d for d in os.listdir(self.root) if d.startswith('popt_speech_')])

    def test_argument_list_no_shell(self):
        pl = Player(self.root, platform='linux')
        with mock.patch.object(player_mod.shutil, 'which', self._which('aplay')), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen):
            handle = pl.play(self.root + '//data//sound//bell.wav')     # PoPT's own path style
        self.assertIsNotNone(handle)
        self.assertEqual(self.procs[0].argv, ['/usr/bin/aplay', '-q', self.root + '//data//sound//bell.wav'])
        self.assertNotIn('shell', self.procs[0].kwargs)
        self.assertTrue(handle.is_alive())
        handle.stop()
        self.assertTrue(self.procs[0].terminated)
        self.assertFalse(handle.is_alive())

    def test_order_and_mp3(self):
        pl = Player(self.root, platform='linux')
        mp3 = os.path.join(self.root, 'data', 'sound', 'x.mp3')
        open(mp3, 'wb').close()
        with mock.patch.object(player_mod.shutil, 'which', self._which('aplay', 'mpg123', 'pw-play')), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen):
            pl.play(self.wav)
            pl.play(mp3)
        self.assertEqual(self.procs[0].argv[0], '/usr/bin/pw-play')
        self.assertEqual(self.procs[1].argv[0], '/usr/bin/pw-play')
        with mock.patch.object(player_mod.shutil, 'which', self._which('aplay', 'mpg123')), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen):
            pl.play(mp3)
        self.assertEqual(self.procs[2].argv[0], '/usr/bin/mpg123')      # aplay plays no MP3

    def test_outside_refused(self):
        pl = Player(self.root, platform='linux')
        traversal = os.path.join(self.root, 'data', 'sound', '..', '..', 'evil.wav')
        with mock.patch.object(player_mod.subprocess, 'Popen', self._popen), LogCapture('PoPT') as cap:
            self.assertIsNone(pl.play(self.outside))
            self.assertIsNone(pl.play(traversal))
            self.assertIsNone(pl.play(os.path.join(self.root, 'data', 'sound', 'missing.wav')))
        self.assertEqual(self.procs, [])
        self.assertEqual(len(cap.messages(logging.WARNING)), 3)

    def test_no_player_one_warning(self):
        pl = Player(self.root, platform='linux')
        with mock.patch.object(player_mod.shutil, 'which', self._which()), \
                mock.patch.object(player_mod, '_playsound3', None), LogCapture('PoPT') as cap:
            for _ in range(3):
                self.assertIsNone(pl.play(self.wav))
            self.assertFalse(pl.available())
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)

    def test_start_error_tries_next(self):
        pl = Player(self.root, platform='linux')

        def popen(argv, **kwargs):
            if 'pw-play' in argv[0]:
                raise OSError('broken')
            return self._popen(argv, **kwargs)
        with mock.patch.object(player_mod.shutil, 'which', self._which('pw-play', 'aplay')), \
                mock.patch.object(player_mod.subprocess, 'Popen', popen):
            self.assertIsNotNone(pl.play(self.wav))
            pl.play(self.wav)
        self.assertEqual([p.argv[0] for p in self.procs], ['/usr/bin/aplay', '/usr/bin/aplay'])

    def test_stop_kill_reaps(self):
        """ F4: player ignores SIGTERM -> kill, then wait again (no zombie) """
        calls = []

        class _Stubborn(_Proc):
            def terminate(self):
                calls.append('terminate')

            def wait(self, timeout=None):
                calls.append('wait')
                if self.returncode is None:
                    raise subprocess.TimeoutExpired('x', timeout)
                return self.returncode

            def kill(self):
                calls.append('kill')
                self.returncode = -9
        player_mod._ProcHandle(_Stubborn(['x'])).stop()
        self.assertEqual(calls, ['terminate', 'wait', 'kill', 'wait'])

    def test_timeout_kills(self):
        pl = Player(self.root, platform='linux')
        with mock.patch.object(player_mod.shutil, 'which', self._which('aplay')), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen), \
                mock.patch.object(player_mod, 'MAX_PLAY_TIME', 0.05):
            handle = pl.play(self.wav)
            time.sleep(0.1)
            with LogCapture('PoPT') as cap:
                self.assertFalse(handle.is_alive())
        self.assertTrue(self.procs[0].terminated)
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)

    def test_macos_afplay(self):
        pl = Player(self.root, platform='darwin')
        with mock.patch.object(player_mod.shutil, 'which', self._which('afplay', 'aplay')), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen):
            pl.play(self.wav)
        self.assertEqual(self.procs[0].argv[0], '/usr/bin/afplay')

    def test_windows_winsound(self):
        fake = mock.MagicMock(SND_FILENAME=0x20000, SND_ASYNC=1, SND_NODEFAULT=2)
        pl = Player(self.root, platform='win32')
        with mock.patch.object(player_mod, 'winsound', fake), \
                mock.patch.object(player_mod.subprocess, 'Popen', self._popen):
            handle = pl.play(self.wav)
            self.assertIsNotNone(handle)
            fake.PlaySound.assert_called_once_with(self.wav, 0x20000 | 1 | 2)
            handle.stop()
            fake.PlaySound.assert_called_with(None, 0)
        self.assertEqual(self.procs, [])

    def test_real_process(self):
        # a real process on every system: the running Python instead of 'true' (Windows has no 'true'; TW 30.12.,
        # the skip 'needs a real process' hid that it runs there too)
        pl = Player(self.root, platform='linux')
        with mock.patch.object(player_mod, '_LINUX_PLAYERS', ((sys.executable, ('-c', 'pass'), ('.wav',)),)):
            handle = pl.play(self.wav)
            self.assertIsNotNone(handle)
            for _ in range(50):
                if not handle.is_alive():
                    break
                time.sleep(0.02)
            self.assertFalse(handle.is_alive())
        self.assertIs(subprocess, player_mod.subprocess)


class TestSoundFolders(unittest.TestCase):
    """ R1 (ANALYSE_LIBS_SOUND 6.3): sounds found also when PoPT is started from another folder;
    'file not found' once a minute per file, not with every call """
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.cwd = tempfile.mkdtemp()           # working folder without data/sound
        self.prog = tempfile.mkdtemp()          # program folder with data/sound
        os.makedirs(os.path.join(self.prog, 'data', 'sound'))
        self.wav = os.path.join(self.prog, 'data', 'sound', 'bell.wav')
        open(self.wav, 'wb').close()
        patch = mock.patch.object(player_mod, 'PROGRAM_DIR', self.prog)
        patch.start()
        self.addCleanup(patch.stop)

    def tearDown(self):
        shutil.rmtree(self.cwd, ignore_errors=True)
        shutil.rmtree(self.prog, ignore_errors=True)

    def test_program_folder_fallback(self):
        path = player_mod.sound_file(self.cwd, '//data//sound//bell.wav')     # sound_const style
        self.assertEqual(path, os.path.realpath(self.wav))
        procs = []
        with mock.patch.object(player_mod.shutil, 'which', lambda prog: '/usr/bin/aplay' if prog == 'aplay' else None), \
                mock.patch.object(player_mod.subprocess, 'Popen', lambda argv, **kw: procs.append(argv) or _Proc(argv)):
            self.assertIsNotNone(Player(self.cwd, platform='linux').play(path))     # program folder is allowed
        self.assertEqual(procs[0][-1], path)

    def test_working_folder_first(self):
        os.makedirs(os.path.join(self.cwd, 'data', 'sound'))
        own = os.path.join(self.cwd, 'data', 'sound', 'bell.wav')
        open(own, 'wb').close()
        self.assertEqual(player_mod.sound_file(self.cwd, 'bell.wav'), os.path.realpath(own))

    def test_missing_once_per_minute(self):
        path = player_mod.sound_file(self.cwd, 'rx_beep.wav')               # in no folder
        self.assertEqual(path, os.path.join(os.path.realpath(os.path.join(self.cwd, 'data', 'sound')), 'rx_beep.wav'))
        pl = Player(self.cwd, platform='linux')
        with LogCapture('PoPT') as cap:
            for _ in range(10):
                self.assertIsNone(pl.play(path))
        self.assertEqual(len(cap.messages(logging.WARNING)), 1)



class _Mci:
    """ winmm.mciSendStringW stand-in: records commands, the device plays until 'done' is set """
    def __init__(self, open_err=0):
        self.cmds = []
        self.open_err = open_err
        self.done = False

    def __call__(self, cmd):
        self.cmds.append(cmd)
        if cmd.startswith('open'):
            return self.open_err, ''
        if cmd.startswith('status'):
            return 0, 'stopped' if self.done else 'playing'
        return 0, ''


class TestWindowsMp3(unittest.TestCase):
    """ P12 (platform audit R42): gTTS gives MP3, winsound plays WAV only - the Google voice was silent on Windows
        without playsound3. MP3 now through MCI (winmm, part of Windows). Windows simulated. """
    def setUp(self):
        log_helpers._THROTTLE.reset()
        self.root = tempfile.mkdtemp()
        os.makedirs(os.path.join(self.root, 'data', 'sound'))
        self.mp3 = os.path.join(self.root, 'data', 'sound', 'speech.mp3')
        open(self.mp3, 'wb').close()
        self.addCleanup(shutil.rmtree, self.root, True)

    def play(self, mci, playsound3=None):
        pl = Player(self.root, platform='win32')
        fake = mock.MagicMock(SND_FILENAME=0x20000, SND_ASYNC=1, SND_NODEFAULT=2)
        with mock.patch.object(player_mod, 'winsound', fake), mock.patch.object(player_mod, '_mci_send', mci),                 mock.patch.object(player_mod, '_playsound3', playsound3),                 mock.patch.object(player_mod.shutil, 'which', lambda _p: None):
            return pl.play(self.mp3), fake

    def test_mp3_through_mci_and_closed_at_the_end(self):
        mci = _Mci()
        handle, fake = self.play(mci)
        self.assertIsNotNone(handle)
        fake.PlaySound.assert_not_called()                  # winsound plays WAV only
        alias = mci.cmds[0].split()[-1]
        self.assertEqual(mci.cmds[0], f'open "{self.mp3}" type mpegvideo alias {alias}')
        self.assertEqual(mci.cmds[1], f'play {alias}')
        self.assertTrue(handle.is_alive())
        mci.done = True
        self.assertFalse(handle.is_alive())
        self.assertEqual(mci.cmds[-1], f'close {alias}')    # no device stays open
        self.assertFalse(handle.is_alive())
        self.assertEqual(mci.cmds.count(f'close {alias}'), 1)

    def test_stop_closes(self):
        mci = _Mci()
        handle, _fake = self.play(mci)
        handle.stop()
        self.assertEqual([c.split()[0] for c in mci.cmds[-2:]], ['stop', 'close'])

    def test_mci_fails_playsound3_next_else_windows_hint(self):
        ps3 = mock.Mock(return_value='ps3-handle')
        handle, _fake = self.play(_Mci(open_err=263), ps3)
        self.assertEqual(handle, 'ps3-handle')
        with LogCapture('PoPT') as cap:
            handle, _fake = self.play(lambda _cmd: None)    # no winmm at all
        self.assertIsNone(handle)
        warnings = cap.messages(logging.WARNING)
        self.assertEqual(len(warnings), 1)
        self.assertIn('Windows', warnings[0])
        self.assertNotIn('pulseaudio', warnings[0])


if __name__ == '__main__':
    unittest.main()
