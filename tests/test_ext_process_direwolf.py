"""DEV-Direwolf S2: Dire Wolf profile (conf check, argv, spec) and loading of instances.

Only fake files in a temp dir; Dire Wolf itself is never started.
"""
import os
import stat
import sys
import tempfile
import unittest

from core.ext_process import direwolf as dw
from core.ext_process.manager import ExtProcessManager
from core.ext_process.profiles import check_cfg, load_instances

CONF = """\
# direwolf.conf for tests (made up)
ADEVICE plughw:1,0
ACHANNELS 1
CHANNEL 0
MYCALL MD1ABC
MODEM 1200
PTT GPIO 25
kissport 10093
AGWPORT 0
#DIGIPEAT 0 0 ^WIDE[3-7]-[1-7]$ ^WIDE[12]-[12]$
PBEACON delay=1 every=30 overlay=S symbol="digi" lat=42^37.14N long=071^20.83W
IGSERVER noam.aprs2.net
CHANNEL 1
PTT GPIOD gpiochip0 -24
"""


class TestParseConf(unittest.TestCase):
    def test_parse(self):
        info = dw.parse_conf(CONF)
        self.assertEqual(info.kiss_port, 10093)
        self.assertEqual(info.agw_port, 0)
        self.assertEqual(info.mycalls, ['MD1ABC'])
        self.assertEqual([k for k, _ in info.tx_keywords], ['PBEACON', 'IGSERVER'])
        self.assertEqual([(c, p) for c, p, _ in info.gpio_pins], [(0, 25), (1, 24)])
        self.assertEqual(info.channels, [0, 1])

    def test_commented_digipeat_ignored(self):
        info = dw.parse_conf("# DIGIPEAT 0 0 x y\n  #DIGIPEAT\n")
        self.assertEqual(info.tx_keywords, [])

    def test_defaults(self):
        info = dw.parse_conf("")
        self.assertEqual(info.kiss_port, dw.DW_DEFAULT_KISSPORT)
        self.assertEqual(info.agw_port, dw.DW_DEFAULT_AGWPORT)

    def test_kissport_zero(self):
        info = dw.parse_conf("KISSPORT 0\n")
        self.assertIsNone(info.kiss_port)
        self.assertTrue(any('KISSPORT 0' in w for w in info.warnings()))

    def test_multiple_kissports_with_channel(self):
        info = dw.parse_conf("KISSPORT 10094 1\nKISSPORT 10095 0\n")
        self.assertEqual(info.kiss_ports, [(10094, 1), (10095, 0)])
        self.assertEqual(info.kiss_port, 10094)

    def test_garbage_does_not_raise(self):
        info = dw.parse_conf("KISSPORT abc\nPTT GPIO\nCHANNEL x\n\x00\x01\nPTT GPIOD\n")
        self.assertEqual(info.kiss_port, dw.DW_DEFAULT_KISSPORT)
        self.assertEqual(info.gpio_pins, [])

    def test_warnings_name_line(self):
        w = dw.parse_conf("DIGIPEAT 0 0 a b\n").warnings()
        self.assertEqual(len(w), 1)
        self.assertIn('line 1', w[0])
        self.assertIn('DIGIPEAT', w[0])


class _Files(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        d = self.tmp.name
        # Windows starts a program by its ending (dw.WIN_EXE_ENDINGS): the fake program is a '.exe' there
        self.exe = os.path.join(d, 'direwolf.exe' if os.name == 'nt' else 'direwolf')
        with open(self.exe, 'w') as f:
            f.write('#!/bin/sh\nexit 0\n')
        os.chmod(self.exe, os.stat(self.exe).st_mode | stat.S_IXUSR)
        self.conf = os.path.join(d, 'direwolf.conf')
        with open(self.conf, 'w') as f:
            f.write(CONF)

    def tearDown(self):
        self.tmp.cleanup()

    def cfg(self, **kw):
        d = dict(name='dw1', exe=self.exe, conf=self.conf)
        d.update(kw)
        return dw.new_instance_cfg(**d)


class TestCheckCfg(_Files):
    @unittest.skipIf(os.name == 'nt', 'POSIX mode bits')
    def test_world_writable_program_refused(self):
        """ SECURITY>DIREWOLF-3: with autostart PoPT would start whatever a local user put there """
        self.assertEqual(dw.check_instance_cfg(self.cfg())[0], [])
        os.chmod(self.exe, 0o777)
        errors = dw.check_instance_cfg(self.cfg())[0]
        self.assertTrue(any('world writable' in e for e in errors), errors)

    @unittest.skipIf(os.name == 'nt', 'POSIX mode bits')
    def test_world_writable_folder_warned(self):
        folder = os.path.dirname(self.exe)
        try:
            os.chmod(folder, 0o777)
            errors, warnings, _info = dw.check_instance_cfg(self.cfg())
            self.assertEqual(errors, [])
            self.assertTrue(any('folder of the program' in w for w in warnings), warnings)
            os.chmod(folder, 0o1777)            # sticky like /tmp: others cannot swap the file
            warnings = dw.check_instance_cfg(self.cfg())[1]
            self.assertFalse(any('folder of the program' in w for w in warnings), warnings)
        finally:
            os.chmod(folder, 0o700)

    @unittest.skipIf(os.name == 'nt', 'POSIX mode bits')
    def test_world_writable_link_target_folder_warned(self):
        target_dir = os.path.join(os.path.dirname(self.exe), 'open')
        os.mkdir(target_dir)
        os.chmod(target_dir, 0o777)
        target = os.path.join(target_dir, 'direwolf')
        with open(target, 'w') as f:
            f.write('#!/bin/sh\nexit 0\n')
        os.chmod(target, 0o755)
        link = os.path.join(os.path.dirname(self.exe), 'dw-link')
        os.symlink(target, link)
        warnings = dw.check_instance_cfg(self.cfg(exe=link))[1]
        self.assertTrue(any(target_dir in w for w in warnings), warnings)

    def test_system_program_no_write_risk(self):
        """ Gegenprobe: a program from the system folders is neither refused nor warned """
        for exe in ('/usr/bin/env', '/bin/sh'):
            if os.path.isfile(exe):
                self.assertEqual(dw.exe_write_risk(exe), ([], []), exe)
        self.assertEqual(dw.exe_write_risk('/no/such/dir/x', name='nt'), ([], []))     # Windows: no check

    def test_name_with_trailing_newline(self):
        errors = dw.check_instance_cfg(self.cfg(name='dw1\n'))[0]
        self.assertTrue(any(e.startswith('name:') for e in errors), errors)

    def test_own_conf_kissport_dire_wolf_rejects(self):
        for port, bad in ((49151, False), (49152, True), (50000, True)):
            with open(self.conf, 'w') as f:
                f.write(f'MYCALL MD1ABC\nKISSPORT 0\nKISSPORT {port}\n')
            errors = dw.check_instance_cfg(self.cfg())[0]
            self.assertEqual(any(f'KISSPORT {port}' in e for e in errors), bad, (port, errors))

    def test_ok_with_warnings(self):
        errors, warnings, info = dw.check_instance_cfg(self.cfg())
        self.assertEqual(errors, [])
        self.assertTrue(any('PBEACON' in w for w in warnings))
        self.assertTrue(any('IGSERVER' in w for w in warnings))
        self.assertEqual(info.kiss_port, 10093)

    def test_relative_paths_rejected(self):
        errors, _, _ = dw.check_instance_cfg(self.cfg(exe='direwolf', conf='direwolf.conf'))
        self.assertTrue(any(e.startswith('exe: absolute') for e in errors))
        self.assertTrue(any(e.startswith('conf: absolute') for e in errors))

    def test_forbidden_programs(self):
        for bad in ('/usr/bin/sudo', '/bin/sh', '/bin/bash', 'C:\\Windows\\System32\\cmd.exe'):
            cfg = self.cfg(exe=bad)
            errors, _, _ = dw.check_instance_cfg(cfg, check_files=False)
            if os.path.isabs(bad):
                self.assertTrue(any('not allowed' in e for e in errors), bad)

    def test_symlink_to_shell_rejected(self):
        if os.name == 'nt' or not os.path.exists('/bin/sh'):
            self.skipTest('POSIX shell')
        link = os.path.join(self.tmp.name, 'dw-link')
        os.symlink('/bin/sh', link)
        errors, _, _ = dw.check_instance_cfg(self.cfg(exe=link))
        self.assertTrue(any('not allowed' in e for e in errors))

    def test_missing_and_not_executable(self):
        errors, _, _ = dw.check_instance_cfg(self.cfg(exe=self.exe + '_x'))
        self.assertTrue(any('not found' in e for e in errors))
        if os.name != 'nt':
            os.chmod(self.exe, 0o644)
            errors, _, _ = dw.check_instance_cfg(self.cfg())
            self.assertTrue(any('not executable' in e for e in errors))
        else:
            other = os.path.join(self.tmp.name, 'direwolf')        # no ending: Windows cannot start it
            with open(other, 'w') as f:
                f.write('x')
            errors, _, _ = dw.check_instance_cfg(self.cfg(exe=other))
            self.assertTrue(any('not executable' in e for e in errors), errors)

    def test_conf_missing(self):
        errors, _, info = dw.check_instance_cfg(self.cfg(conf=self.conf + '.nope'))
        self.assertTrue(any('not readable' in e for e in errors))
        self.assertIsNone(info)

    def test_bad_values(self):
        cases = [
            dict(name='bad name'), dict(name=''), dict(name='x' * 33),
            dict(extra_args='-q d'), dict(extra_args=['-c', '/etc/x']), dict(extra_args=['a\nb']),
            dict(kiss_port=70000), dict(kiss_port=True), dict(kiss_port='8001'),
            dict(ready_timeout=0), dict(ready_timeout='x'), dict(profile='soundmodem'),
            dict(ready_timeout=float('nan')), dict(ready_timeout=float('inf')), dict(ready_timeout=500),
            dict(extra_args=['-c/etc/other.conf']),
            dict(restart_backoff=[0.5]), dict(restart_max=0), dict(stop_timeout=60),
        ]
        for kw in cases:
            errors, _, _ = dw.check_instance_cfg(self.cfg(**kw))
            self.assertTrue(errors, kw)

    def test_kiss_port_mismatch_warns(self):
        _, warnings, _ = dw.check_instance_cfg(self.cfg(kiss_port=10099))
        self.assertTrue(any('differs' in w for w in warnings))

    def test_conf_never_written(self):
        def state():
            with open(self.conf) as f:
                return os.stat(self.conf).st_mtime_ns, f.read()
        before = state()
        dw.check_instance_cfg(self.cfg())
        dw.build_spec(self.cfg(), dw.read_conf(self.conf)[0])
        self.assertEqual(before, state())


class TestSpec(_Files):
    def test_argv(self):
        argv = dw.build_argv(self.cfg(extra_args=['-q', 'd', '; rm -rf /']))
        # R42: a new instance has '-d o -q d' (TX confirmation)
        self.assertEqual(argv, [self.exe, '-c', self.conf, '-t', '0', '-d', 'o', '-q', 'd', '-q', 'd', '; rm -rf /'])

    def test_argv_tx_confirm(self):
        """ R41: PTT lines only with the instance switch, only a real bool switches it on.
            R42: on for a new instance """
        self.assertIs(dw.new_instance_cfg()['tx_confirm'], True)      # R42: a new instance has it on
        self.assertEqual(dw.build_argv(dw.new_instance_cfg(exe='dw', conf='c'))[5:9], ['-d', 'o', '-q', 'd'])
        self.assertEqual(dw.build_argv(self.cfg(tx_confirm=True))[5:9], ['-d', 'o', '-q', 'd'])
        self.assertNotIn('-d', dw.build_argv(self.cfg(tx_confirm='True')))

    def test_argv_extra_d_o_gets_quiet_decode(self):
        """ SECURITY>DIREWOLF-1: '-d o' in the extra arguments (the port reads its PTT lines too) gets '-q d'
            before the extra arguments; other extra arguments get nothing """
        argv = dw.build_argv(self.cfg(tx_confirm=False, extra_args=['-d', 'o']))
        self.assertEqual(argv[5:], ['-q', 'd', '-d', 'o'])
        self.assertEqual(dw.build_argv(self.cfg(tx_confirm=False, extra_args=['-dxo']))[5:], ['-q', 'd', '-dxo'])
        self.assertEqual(dw.build_argv(self.cfg(tx_confirm=False, extra_args=['-d', 'x']))[5:], ['-d', 'x'])

    def test_spec_port_from_conf(self):
        info = dw.read_conf(self.conf)[0]
        spec = dw.build_spec(self.cfg(autostart=True), info)
        self.assertEqual(spec.ready_port, 10093)
        self.assertEqual(spec.ready_host, '127.0.0.1')
        self.assertEqual(spec.cwd, os.path.dirname(self.conf))
        self.assertTrue(spec.autostart)
        self.assertEqual(spec.profile, 'direwolf')
        self.assertEqual(spec.need_files, (self.conf,))     # no start without the conf (default sound card)
        self.assertEqual(spec.start_fail_lines,
                         ('Some other application is probably already using port 10093.',))

    def test_spec_restart_params(self):
        spec = dw.build_spec(self.cfg(restart_backoff=[3, 9], restart_max=7, restart_window=120,
                                      stop_timeout=8), None)
        self.assertEqual((spec.restart_backoff, spec.restart_max, spec.restart_window, spec.stop_timeout),
                         ((3.0, 9.0), 7, 120.0, 8.0))
        spec = dw.build_spec(self.cfg(), None)
        self.assertEqual(spec.restart_backoff, (5.0, 10.0, 30.0, 60.0))

    def test_spec_port_override(self):
        spec = dw.build_spec(self.cfg(kiss_port=10096), None)
        self.assertEqual(spec.ready_port, 10096)
        spec = dw.build_spec(self.cfg(), None)
        self.assertEqual(spec.ready_port, dw.DW_DEFAULT_KISSPORT)


class TestLoadInstances(_Files):
    def test_load(self):
        mgr = ExtProcessManager()
        rep = load_instances(mgr, [
            self.cfg(name='a'),
            self.cfg(name='a'),
            self.cfg(name='b', exe='relative'),
            dict(name='c', profile='unknown'),
            'garbage',
        ])
        self.assertEqual(mgr.get_names(), ['a'])
        self.assertTrue(rep['a']['loaded'])
        self.assertTrue(rep['a']['warnings'])
        self.assertIn('name: used twice', rep['a#1']['errors'])
        self.assertFalse(rep['b']['loaded'])
        self.assertFalse(rep['c']['loaded'])
        self.assertIn('#4', rep)

    def test_empty(self):
        self.assertEqual(load_instances(ExtProcessManager(), None), {})

    def test_check_cfg_unknown_profile(self):
        errors, _, _ = check_cfg(dict(profile='x'))
        self.assertTrue(errors)


class TestFakeDirewolfRun(_Files):
    """ Manager + profile with the Python fake program as 'direwolf' (POSIX only) """
    def test_run_fake_as_direwolf(self):
        if os.name == 'nt':
            self.skipTest('shebang script')
        fake = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'ext_process_fake.py')
        with open(self.exe, 'w') as f:
            f.write(f'#!{sys.executable}\n'
                    f'import runpy, sys\n'
                    f'sys.argv = [{fake!r}, "--argv-dump"] + sys.argv[1:]\n'
                    f'runpy.run_path({fake!r}, run_name="__main__")\n')
        os.chmod(self.exe, 0o755)
        from test_ext_process_manager import _free_port
        port = _free_port(10493)
        with open(self.conf, 'w') as f:
            f.write(f'MYCALL MD1ABC\nKISSPORT {port}\n')
        mgr = ExtProcessManager()
        rep = load_instances(mgr, [self.cfg(kiss_port=0)])
        self.assertTrue(rep['dw1']['loaded'], rep)
        inst = mgr.get_instance('dw1')
        self.assertEqual(inst.spec.ready_port, port)
        # the fake does not listen on the port -> not foreign, starting
        inst.start()
        try:
            import time
            t0 = time.monotonic()
            while time.monotonic() - t0 < 10 and not any(l.startswith('ARGV') for l in inst.get_log()):
                time.sleep(0.05)
            line = [l for l in inst.get_log() if l.startswith('ARGV')][0]
            self.assertEqual(line, f'ARGV --argv-dump|-c|{self.conf}|-t|0|-d|o|-q|d')     # R42: new instance -d o -q d
        finally:
            mgr.shutdown(timeout=3)


if __name__ == '__main__':
    unittest.main()
