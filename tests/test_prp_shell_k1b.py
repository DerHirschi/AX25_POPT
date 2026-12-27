"""
PRIO 104 K1b: the local ways to switch the console on (spec prp.md D.2, D.3; KOORDINATION>PRP-71) - the facade
prp.shell_* for the settings page and PoPT.py --prp-shell on|off. Tests S26 (no key over the net, CORE_ONLY also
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
from prp.prp_shell import console, host, keys, switch
from prp.prp_shell import ui_port as up
from prp.prp_shell.keys import ShellKeyStore
from test_ui_port_s2_facade import fake_core
from ui_port_area_check import AreaContract

OWN, ADMIN = 'MD2XYZ', 'MD1ABC-2'
KEY = bytes(range(0x30, 0x40))
NAMES_CMD = ('prp.shell_check', 'prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove',
             'prp.shell_brake_lift')
SAMPLE = {'own': OWN, 'peer': ADMIN, 'secret': keys.key_texts(KEY)['hex']}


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
        self.assertEqual(switch.audit_detail(new), {'state': 'on', 'calls': 1, 'root_ok': 0, 'transcript': 0})


class HostTest(unittest.TestCase):
    def test_macos_untested_warning(self):
        with mock.patch.object(host, 'is_linux', return_value=False), \
                mock.patch.object(host, 'is_macos', return_value=True), \
                mock.patch.object(host, 'is_root', return_value=False), \
                mock.patch.object(host, 'root_like_groups', return_value=[]):
            self.assertEqual(host.privilege_warnings(check_sudo=False), [('prp_sh_warn_macos', '')])


class RegistrationTest(unittest.TestCase):
    def test_admin_local_only_core_only(self):
        """ S26: never from the net, whatever the role, also with gui.remote_system on """
        for name in NAMES_CMD:
            self.assertEqual(COMMANDS[name].role, 'admin', name)
            self.assertTrue(COMMANDS[name].local_only, name)
            self.assertIn(name, na.CORE_ONLY, name)
        self.assertTrue(QUERIES['prp.shell_state'].local_only)
        self.assertIn('prp.shell_state', na.CORE_ONLY)
        self.assertTrue(COMMANDS['prp.shell_key_new'].secret_result)
        for name in NAMES_CMD:
            args = {k: v for k, v in SAMPLE.items() if k in COMMANDS[name].args}
            with self.subTest(name=name):
                with self.assertRaises(CommandRefused) as ctx:
                    check('net', 'admin', name, args)
                for needle in _needles():
                    self.assertNotIn(needle, str(ctx.exception))
                with mock.patch.object(na, 'remote_system_on', return_value=True):
                    self.assertEqual(na.refusal(COMMANDS[name], 'net', 'admin', args), na.CORE_ONLY_TEXT)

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


class _ConsoleCfg:
    def __init__(self, on=False):
        self.prp = {'admin_shell': on, 'admin_shell_calls': ['MD1ABC-2']}
        self.saved = 0

    def get_CFG_by_key(self, key):
        return self.prp

    def set_CFG_by_key(self, key, value):
        self.prp = value

    def save_MAIN_CFG_to_file(self):
        self.saved += 1

    def flush_saves(self, _wait):
        return True


class ConsoleTest(unittest.TestCase):
    def setUp(self):
        self.out = []
        for target, kw in (('core.console_files.check_writable', {'return_value': ''}),
                           ('core.console_files.FileWatch', {}),
                           ('core.security.audit_file.audit_offline', {'return_value': True})):
            p = mock.patch(target, **kw)
            setattr(self, target.rsplit('.', 1)[1], p.start())
            self.addCleanup(p.stop)
        self.FileWatch.return_value.not_written.return_value = []
        p = mock.patch.object(host, 'privilege_warnings', return_value=[])
        p.start()
        self.addCleanup(p.stop)

    def run_tool(self, cfg, on_off, **kw):
        return console.run_prp_shell(cfg, on_off, out=self.out.append, **kw)

    def test_on_needs_terminal_or_yes(self):
        cfg = _ConsoleCfg()
        self.assertEqual(self.run_tool(cfg, 'on', stdin=io.StringIO('')), console.EXIT_ERROR)
        self.assertFalse(cfg.prp['admin_shell'])
        self.assertTrue(any('WARNING' in line for line in self.out))
        self.assertEqual(self.run_tool(cfg, 'on', yes=True), console.EXIT_OK)
        self.assertIs(cfg.prp['admin_shell'], True)
        self.assertEqual(cfg.saved, 1)
        self.assertEqual(self.audit_offline.call_args[0][:2], ('prp', 'prp_shell'))
        self.assertEqual(self.audit_offline.call_args[1]['state'], 'on')

    def test_on_asks_at_the_terminal(self):
        tty = SimpleNamespace(isatty=lambda: True)
        cfg = _ConsoleCfg()
        self.assertEqual(self.run_tool(cfg, 'on', stdin=tty, ask=lambda _q: 'n'), console.EXIT_ERROR)
        self.assertFalse(cfg.prp['admin_shell'])
        self.assertEqual(self.run_tool(cfg, 'on', stdin=tty, ask=lambda _q: 'j'), console.EXIT_OK)
        self.assertIs(cfg.prp['admin_shell'], True)

    def test_off_never_asks_dry_run_and_same(self):
        cfg = _ConsoleCfg(on=True)
        self.assertEqual(self.run_tool(cfg, 'off', dry_run=True), console.EXIT_OK)
        self.assertIs(cfg.prp['admin_shell'], True)
        self.assertEqual(self.run_tool(cfg, 'off', stdin=io.StringIO('')), console.EXIT_OK)
        self.assertIs(cfg.prp['admin_shell'], False)
        self.assertEqual(self.audit_offline.call_args[1]['state'], 'off')
        self.assertEqual(self.run_tool(cfg, 'off'), console.EXIT_OK)
        self.assertEqual(cfg.saved, 1)
        self.assertEqual(self.run_tool(cfg, 'maybe'), console.EXIT_ERROR)

    def test_not_written(self):
        self.FileWatch.return_value.not_written.return_value = ['x']
        cfg = _ConsoleCfg()
        with mock.patch.object(console.logger, 'error') as err:
            self.assertEqual(self.run_tool(cfg, 'on', yes=True), console.EXIT_ERROR)
        self.assertTrue(err.called)
        self.audit_offline.assert_not_called()

    def test_popt_cli_wired(self):
        import PoPT
        self.assertIn(('prp_shell', '--prp-shell'), PoPT.TOOLS)


if __name__ == '__main__':
    unittest.main()
