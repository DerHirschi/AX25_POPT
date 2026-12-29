"""
PRIO 104 K1b: the local ways to switch the console on (spec prp.md D.2, D.3; KOORDINATION>PRP-71) - the facade
prp.shell_* for the settings page (no command line, N190). Tests S26 (no key over the net, CORE_ONLY also
with remote_system, audit '***') and S29 (key paste) of D.14.
"""
import io
import json
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order, circular imports in PoPT)
from core.ui_port import COMMANDS, QUERIES
from core.ui_port import net_admin as na
from core.ui_port.commands import CommandRefused, check
from core.ui_port.jobs import JobFailed
from prp.prp_shell import host, keys, switch
from prp.prp_shell import ui_port as up
from prp.prp_shell.keys import ShellKeyStore
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

OWN, ADMIN = 'MD2XYZ', 'MD1ABC-2'
KEY = bytes(range(0x30, 0x40))
NAMES_CMD = ('prp.shell_check', 'prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove',
             'prp.shell_brake_lift')
SAMPLE = {'own': OWN, 'peer': ADMIN, 'secret': keys.key_texts(KEY)['hex'], 'ch_id': 1, 'uid': 'u'}


class _Cfg:
    def __init__(self, value=None):
        self.value = dict(value or {'admin_shell': False, 'admin_shell_calls': []})
        self.version = 1

    def get_area(self, area):
        assert area == 'prp_cfg'
        return self.version, json.loads(json.dumps(self.value))


def _needles(key=KEY):
    texts = keys.key_texts(key)
    return (key.hex(), key.hex().upper(), texts['hex'], texts['b32'], texts['b32'].replace(' ', ''), repr(key))


class PasteTest(unittest.TestCase):
    def test_s29_formats(self):
        texts = keys.key_texts(KEY)
        self.assertEqual(keys.parse_pasted(texts['hex']), KEY)
        self.assertEqual(keys.parse_pasted(texts['b32']), KEY)
        self.assertEqual(keys.parse_pasted(texts['b32'].lower()), KEY)
        self.assertEqual(keys.parse_pasted(' ' + KEY.hex().upper() + '\n'), KEY)
        b32 = texts['b32'].replace(' ', '')
        for bad in (KEY.hex()[:31], KEY.hex() + 'a', '', ' ', b32[:25], b32 + 'A', b32[:25] + '1', 'g' * 32,
                    b32[:25] + 'B', None, 123, 'x' * 200):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError) as ctx:
                    keys.parse_pasted(bad)
                self.assertNotIn(KEY.hex()[:8], str(ctx.exception))

    def test_new_keys_differ(self):
        self.assertNotEqual(keys.new_key(), keys.new_key())
        self.assertEqual(len(keys.new_key()), 16)


class SwitchTest(unittest.TestCase):
    def test_calls(self):
        self.assertEqual(switch.check_calls([' md1abc-2', 'MD1ABC-2', 'MD3QQQ']), ['MD1ABC-2', 'MD3QQQ'])
        for bad in (['*'], ['all'], ['NOCALL!'], ['MD1ABCDEFGH'], 'MD1ABC', [1], ['MD1A%d' % i for i in range(40)]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                switch.check_calls(bad)

    def test_changed_keeps_the_rest(self):
        old = {'admin_shell': False, 'admin_run_cmd': True, 'admin_shell_calls': ['MD1ABC']}
        new = switch.changed(old, on=True)
        self.assertEqual(new, dict(old, admin_shell=True))
        self.assertFalse(old['admin_shell'])
        with self.assertRaises(ValueError):
            switch.changed(old, on=1)
        self.assertEqual(switch.audit_detail(new), {'state': 'on', 'calls': 1, 'root_ok': 0, 'transcript': 0,
                                                    'idle_min': 60, 'session_h': 8, 'out_kb': 16, 'rate_pct': 30})

    def test_limits(self):
        """ KOORDINATION D5 (R72): the four limits of D.2, each a whole number in its range, else nothing changes """
        old = {'admin_shell': False, 'admin_shell_rate_pct': 30}
        new = switch.changed(old, limits={'admin_shell_idle_min': 10, 'admin_shell_session_h': 24,
                                          'admin_shell_out_kb': 256, 'admin_shell_rate_pct': 50})
        self.assertEqual(new, dict(old, admin_shell_idle_min=10, admin_shell_session_h=24, admin_shell_out_kb=256,
                                   admin_shell_rate_pct=50))
        self.assertEqual(old['admin_shell_rate_pct'], 30)
        self.assertEqual(switch.audit_detail(new)['rate_pct'], 50)
        for bad in ({'admin_shell_rate_pct': 51}, {'admin_shell_rate_pct': 9}, {'admin_shell_idle_min': 481},
                    {'admin_shell_session_h': 0}, {'admin_shell_out_kb': 257}, {'admin_shell_out_kb': '16'},
                    {'admin_shell_out_kb': 16.0}, {'admin_shell_out_kb': True}, {'admin_shell_root_ok': 1},
                    {'admin_shell': 1}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                switch.changed(old, on=True, limits=bad)


class HostTest(unittest.TestCase):
    def test_macos_untested_warning(self):
        with mock.patch.object(host, 'is_linux', return_value=False), \
                mock.patch.object(host, 'is_macos', return_value=True), \
                mock.patch.object(host, 'is_root', return_value=False), \
                mock.patch.object(host, 'root_like_groups', return_value=[]):
            self.assertEqual(host.privilege_warnings(check_sudo=False), [('prp_sh_warn_macos', '')])


class RegistrationTest(unittest.TestCase):
    def test_admin_local_only_remote_system(self):
        """ S26 since R80 (prp.md D.11): from the net only with gui.remote_system on (REMOTE_SYSTEM), a key
        into the core only over a safe transport (SECRET_ARGS); shell_state readable """
        for name in NAMES_CMD:
            self.assertEqual(COMMANDS[name].role, 'admin', name)
            self.assertTrue(COMMANDS[name].local_only, name)
            self.assertNotIn(name, na.CORE_ONLY, name)
            self.assertIn(name, na.REMOTE_SYSTEM, name)
        self.assertTrue(QUERIES['prp.shell_state'].local_only)
        self.assertNotIn('prp.shell_state', na.CORE_ONLY)
        self.assertTrue(COMMANDS['prp.shell_key_new'].secret_result)
        for name in NAMES_CMD:
            args = {k: v for k, v in SAMPLE.items() if k in COMMANDS[name].args}
            with self.subTest(name=name):
                with mock.patch.object(na, 'remote_system_on', return_value=False), \
                        self.assertRaises(CommandRefused) as ctx:
                    check('net', 'admin', name, args)
                for needle in _needles():
                    self.assertNotIn(needle, str(ctx.exception))
                with mock.patch.object(na, 'remote_system_on', return_value=True), \
                        mock.patch('core.security.get_security'):
                    want = na.SECRET_ARG_TEXT if name in na.SECRET_ARGS else ''
                    self.assertEqual(na.refusal(COMMANDS[name], 'net', 'admin', args), want)

    def test_secret_redacted(self):
        from core.ui_port import leaks
        self.assertNotIn(SAMPLE['secret'], json.dumps(leaks.redact(dict(SAMPLE))))


class _Facade(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.store = ShellKeyStore(os.path.join(self.dir, 'k.json'))
        self.cfg = _Cfg()
        self.sec = mock.Mock()
        for name, new in (('_store', lambda: self.store), ('_cfg', lambda: self.cfg)):
            p = mock.patch.object(up, name, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def audits(self):
        return [c.args[1:2] + (c.kwargs,) for c in self.sec.audit.call_args_list]


class FacadeTest(_Facade):
    def test_state_never_a_key(self):
        self.store.set_key(OWN, ADMIN, KEY)
        out = up.shell_state(None)
        self.assertEqual(out['pairs'], [sorted([OWN, ADMIN])])
        self.assertFalse(out['on'])
        for needle in _needles():
            self.assertNotIn(needle, json.dumps(out))

    def test_set_writes_and_audits(self):
        with mock.patch('core.ui_port.cfg_port._cfg_set') as cfg_set:
            out = up.shell_set(None, on=True, calls=['md1abc-2'])
        area, value, version = cfg_set.call_args[0][1:]
        self.assertEqual((area, version), ('prp_cfg', 1))
        self.assertIs(value['admin_shell'], True)
        self.assertEqual(value['admin_shell_calls'], ['MD1ABC-2'])
        self.assertTrue(out['on'])
        self.assertEqual(self.audits()[0][0], 'prp_shell')
        self.assertEqual(self.audits()[0][1]['state'], 'on')
        with mock.patch('core.ui_port.cfg_port._cfg_set') as cfg_set:
            with self.assertRaises(JobFailed):
                up.shell_set(None, calls=['*'])
        cfg_set.assert_not_called()

    def test_set_limits(self):
        """ KOORDINATION D5: the limits through the facade (local only), in the audit; out of range nothing written """
        self.assertEqual(up.shell_state(None)['limits'], {'admin_shell_idle_min': 60, 'admin_shell_session_h': 8,
                                                          'admin_shell_out_kb': 16, 'admin_shell_rate_pct': 30})
        with mock.patch('core.ui_port.cfg_port._cfg_set') as cfg_set:
            up.shell_set(None, idle_min=20, session_h=2, out_kb=4, rate_pct=10)
        value = cfg_set.call_args[0][2]
        self.assertEqual([value[k] for k in ('admin_shell_idle_min', 'admin_shell_session_h', 'admin_shell_out_kb',
                                             'admin_shell_rate_pct')], [20, 2, 4, 10])
        self.assertIs(value['admin_shell'], False)                  # the switch is not touched
        self.assertEqual({k: self.audits()[0][1][k] for k in ('idle_min', 'session_h', 'out_kb', 'rate_pct')},
                         {'idle_min': 20, 'session_h': 2, 'out_kb': 4, 'rate_pct': 10})
        for kw in ({'rate_pct': 60}, {'idle_min': 5}, {'session_h': 25}, {'out_kb': 0}):
            with self.subTest(kw=kw), mock.patch('core.ui_port.cfg_port._cfg_set') as cfg_set:
                with self.assertRaises(JobFailed):
                    up.shell_set(None, **kw)
                cfg_set.assert_not_called()
        self.assertIn('rate_pct', COMMANDS['prp.shell_set'].args)

    def test_key_new_once_and_pasteable(self):
        out = up.shell_key_new(None, OWN, ADMIN)
        key = self.store.key(ADMIN, OWN)
        self.assertEqual(keys.parse_pasted(out['hex']), key)
        self.assertEqual(keys.parse_pasted(out['b32']), key)
        self.assertEqual(self.audits()[0][1]['value'], '***')
        for needle in _needles(key):
            self.assertNotIn(needle, repr(self.sec.mock_calls))

    def test_key_set_s29(self):
        for bad in (KEY.hex()[:31], KEY.hex() + '0', '', 'Z' * 26 + '1'):
            with self.subTest(bad=bad), self.assertRaises(ValueError) as ctx:
                up.shell_key_set(None, OWN, ADMIN, bad)
            self.assertNotIn(bad or '-', str(ctx.exception) if bad else '')
        self.assertEqual(self.store.pairs(), [])
        up.shell_key_set(None, OWN, ADMIN, keys.key_texts(KEY)['b32'])
        self.assertEqual(self.store.key(OWN, ADMIN), KEY)
        for needle in _needles():
            self.assertNotIn(needle, repr(self.sec.mock_calls))

    def test_brake_shown_and_lifted(self):
        from prp.prp_shell.brake import ShellBrake
        brake = ShellBrake(clock=lambda: 1000.0)
        for _ in range(3):
            brake.refused(ADMIN)
        with mock.patch('prp.prp_shell.brake.get_brake', return_value=brake):
            self.assertEqual(up.shell_state(None)['brake'], [['MD1ABC', 1800]])
            self.assertEqual(up.shell_brake_lift(None), {'lifted': 1})
            self.assertEqual(up.shell_state(None)['brake'], [])
        self.assertEqual(self.audits()[-1][0], 'shell_brake_lift')

    def test_key_remove(self):
        self.assertFalse(up.shell_key_remove(None, OWN, ADMIN)['removed'])
        self.store.set_key(OWN, ADMIN, KEY)
        self.assertTrue(up.shell_key_remove(None, OWN, ADMIN)['removed'])
        self.assertIsNone(self.store.key(OWN, ADMIN))
        self.assertEqual(self.audits()[-1][0], 'shell_key_remove')


class ContractTest(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_shell.ui_port'
    AREA = 'prp'
    SAMPLE_ARGS = dict(SAMPLE)

    def make_core(self):
        self._dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self._dir, True)
        store = ShellKeyStore(os.path.join(self._dir, 'k.json'))
        for name, new in (('_store', lambda: store), ('_cfg', lambda: _Cfg())):
            p = mock.patch.object(up, name, new)
            p.start()
            self.addCleanup(p.stop)
        return fake_core()


class NoCommandLineTest(unittest.TestCase):
    def test_n190_no_start_argument(self):
        """ user decision N190: the console is switched only on the settings page, no --prp-shell """
        import PoPT
        self.assertNotIn('--prp-shell', [opt for _name, opt in PoPT.TOOLS])
        with mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            PoPT.parse_args(['--prp-shell', 'on'])
        self.assertFalse(os.path.exists(os.path.join(os.path.dirname(switch.__file__), 'console.py')))


if __name__ == '__main__':
    unittest.main()
