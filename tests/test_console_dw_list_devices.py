"""
K14 (Pi node audit, R43, KOORDINATION 22.12.): '--dw-list-devices' lists the sound cards for --dw-adevice from
'arecord -l' and the playback devices from 'aplay -l' (DEV-Direwolf's
list_audio_devices). Reads only: no audit, no data folder, no instance lock.
"""
import os
import sys
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order)
import core.console_extproc as ce
from tests.test_core_console_access import MAIN, _run

ARECORD_OUT = ("**** List of CAPTURE Hardware Devices ****\n"
               "card 1: CODEC [USB Audio CODEC], device 0: USB Audio [USB Audio]\n"
               "  Subdevices: 1/1\n"
               "card 2: Device [USB PnP Sound Device], device 0: USB Audio [USB Audio]\n")
APLAY_OUT = ("**** List of PLAYBACK Hardware Devices ****\n"
             "card 0: PCH [HDA Intel PCH], device 0: ALC [ALC Analog]\n")
CODEC = ('plughw:1,0', 'USB Audio CODEC - USB Audio (CODEC)')


class TestUnits(unittest.TestCase):
    def setUp(self):
        self.out = []

    def run_list(self, devices, error='', playback=None, play_error=''):
        self.tools = []

        def lister(tool):
            self.tools.append(tool)
            if tool == 'arecord':
                return devices, error
            return (list(devices) if playback is None else playback), play_error
        return ce.run_list_devices(out=self.out.append, lister=lister)

    def test_devices(self):
        rc = self.run_list([CODEC, ('plughw:2,0', 'PnP')])
        self.assertEqual(rc, 0)
        self.assertEqual(self.tools, ['arecord', 'aplay'])
        self.assertEqual(self.out[0], 'Capture (receive) - value for --dw-adevice:')
        self.assertEqual(self.out[1], '  plughw:1,0  USB Audio CODEC - USB Audio (CODEC)')
        self.assertIn('Playback (transmit)', self.out[3])
        self.assertIn('--extproc PORT --dw-adevice plughw:1,0', self.out[-1])     # same card: no pair

    def test_pi_headphones_first_no_pair(self):
        # DIREWOLF-7: aplay lists card 0 (bcm2835 headphones) before the USB card 1: no pair is suggested
        self.assertEqual(self.run_list([CODEC], playback=[('plughw:0,0', 'bcm2835'), ('plughw:1,0', 'USB')]), 0)
        self.assertIn('--extproc PORT --dw-adevice plughw:1,0', self.out[-1])
        self.assertFalse(any('plughw:X,Y' in line or 'plughw:1,0 plughw:0,0' in line for line in self.out))

    def test_capture_card_without_playback_gets_placeholder(self):
        self.assertEqual(self.run_list([CODEC], playback=[('plughw:0,0', 'HDA')]), 0)
        self.assertIn("--dw-adevice 'plughw:1,0 plughw:X,Y'", self.out[-1])
        self.assertFalse(any('plughw:1,0 plughw:0,0' in line for line in self.out))

    def test_playback_missing_is_only_a_note(self):
        for play_error in ('not_found', 'failed'):
            with self.subTest(play_error=play_error):
                self.out.clear()
                self.assertEqual(self.run_list([CODEC], play_error=play_error, playback=[]), 0)
                self.assertTrue(any(line.startswith("note: playback devices not listed") for line in self.out))
                self.assertIn('--dw-adevice plughw:1,0', self.out[-1])

    def test_none(self):
        self.assertEqual(self.run_list([]), 0)
        self.assertIn('lists none', self.out[0])

    def test_no_arecord(self):
        for platform, text in (('linux', ce.LIST_NO_ARECORD), ('win32', ce.LIST_NOT_LINUX),
                               ('darwin', ce.LIST_NOT_LINUX)):
            with self.subTest(platform=platform), mock.patch.object(ce.sys, 'platform', platform):
                self.out.clear()
                self.assertEqual(self.run_list([], 'not_found'), 2)
                self.assertEqual(self.out, [text])

    def test_failed(self):
        self.assertEqual(self.run_list([], 'failed'), 2)
        self.assertIn('failed', self.out[0])

    def test_default_lister_is_direwolfs(self):
        from core.ext_process import direwolf_conf
        calls = []
        orig = direwolf_conf.list_audio_devices
        direwolf_conf.list_audio_devices = lambda tool: calls.append(tool) or ([], '')
        try:
            self.assertEqual(ce.run_list_devices(out=self.out.append), 0)
        finally:
            direwolf_conf.list_audio_devices = orig
        self.assertEqual(calls, ['arecord'])


class TestEndToEnd(unittest.TestCase):
    """ PoPT.py in an empty folder with a fake arecord (and aplay) in PATH """
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = self._tmp.name
        self.bin = os.path.join(self.dir, 'bin')
        os.mkdir(self.bin)

    def fake(self, name, text):
        exe = os.path.join(self.bin, name)
        with open(exe, 'w') as f:
            # only shell builtins: PATH holds nothing but this folder
            f.write("#!/bin/sh\n[ \"$1\" = -l ] || exit 1\nprintf '%s' '" + text + "'\n")
        os.chmod(exe, 0o755)

    def run_popt(self, *argv, arecord=True, aplay=False):
        if arecord:
            self.fake('arecord', ARECORD_OUT)
        if aplay:
            self.fake('aplay', APLAY_OUT)
        env_path = os.environ.get('PATH', '')
        os.environ['PATH'] = self.bin           # _run copies os.environ: only the fake (or nothing) in PATH
        try:
            return _run(MAIN, self.dir, list(argv))
        finally:
            os.environ['PATH'] = env_path

    @unittest.skipUnless(os.name == 'posix', 'shell script as fake arecord')
    def test_lists_while_popt_runs(self):
        # a running PoPT holds the instance lock of the data folder: the list still works (it only reads)
        from core.instance_lock import InstanceLock, LOCK_FILE
        os.makedirs(os.path.join(self.dir, 'data'))
        lock = InstanceLock(os.path.join(self.dir, 'data', LOCK_FILE))
        self.assertTrue(lock.acquire(wait=0.0))
        self.addCleanup(lock.release)
        res = self.run_popt('--dw-list-devices', aplay=True)
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn('plughw:1,0', res.stdout)
        self.assertIn('plughw:2,0', res.stdout)
        self.assertIn("--dw-adevice 'plughw:1,0 plughw:X,Y'", res.stdout)     # card 1 has no playback device
        self.assertFalse(os.path.exists(os.path.join(self.dir, 'data', 'popt_cfg.popt')))   # nothing set up
        res = self.run_popt('--node', 'on')                     # a writing tool is refused next to it
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)

    @unittest.skipUnless(os.name == 'posix', 'shell script as fake arecord')
    def test_without_aplay(self):
        res = self.run_popt('--dw-list-devices')
        self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
        self.assertIn("note: playback devices not listed", res.stdout)

    def test_no_arecord(self):
        res = self.run_popt('--dw-list-devices', arecord=False, aplay=True)
        self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
        if os.name == 'posix' and sys.platform != 'darwin':
            self.assertIn('alsa-utils', res.stdout)
        else:                       # Windows/macOS: no arecord there, the hint names --dw-adevice instead
            self.assertIn('--dw-adevice', res.stdout)

    def test_one_tool_only(self):
        for argv in (['--dw-list-devices', '--extproc', '0'], ['--dw-list-devices', '--dw-adevice', 'plughw:1,0'],
                     ['--dw-list-devices', '--dry-run']):
            with self.subTest(argv=argv):
                res = self.run_popt(*argv)
                self.assertEqual(res.returncode, 2, res.stdout + res.stderr)
