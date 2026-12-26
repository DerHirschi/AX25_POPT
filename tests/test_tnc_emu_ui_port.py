import cli  # noqa: F401  (import order: avoids circular imports)
"""R58 (KOORDINATION>CONFIG-87, plan C 4): what the TNC2 emulator settings know of the core's computer -
port.tnc_env (core/tnc_emu_ui_port.py: pty, whitelist; admin, local only) - and the ports of the window's
mirror for the clash check, both handed to tnc2emu_model in the form (CORE_KEY) by the port tab.

Counter-checks: a failing check gives False, an operator and a network client are refused, without the ports
in the form there is no clash check (no read of POPT_CFG), the pty choice follows the core's answer, a remote
tab does not ask the own core. No Tk."""
import unittest
from types import SimpleNamespace
from unittest import mock

import core.tnc_emu_ui_port as TE
from core.ui_port import LocalClient, NetSession, QUERIES, QueryRefused
from cfg.log_helpers import Throttle
from gui.settings.port_settings import tnc2emu_model as m
from test_tnc_emu_gui import good_form
from test_ui_port_s2_facade import fake_core
from log_assert import assert_no_logs
from ui_port_area_check import AreaContract

OTHER = {'parm_PortTyp': 'TNC2-EMU', 'parm_PortName': 'TF2',
         'parm_tnc2emu': {'transport': 'tcp', 'tcp_bind': '127.0.0.1', 'tcp_port': 10093}}


class TestTncEmuUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'core.tnc_emu_ui_port'
    AREA = 'port'

    def make_core(self):
        return fake_core()


class TncEnvTest(unittest.TestCase):
    def test_answer_and_fail_closed(self):
        tr = 'ax25.ax25_ports.tnc_emu.transport.'
        with mock.patch(tr + 'pty_available', return_value=True), mock.patch(tr + 'whitelist_active', return_value=True):
            self.assertEqual(QUERIES['port.tnc_env'].fnc(fake_core()), {'pty_available': True, 'whitelist_active': True})
        with mock.patch(tr + 'pty_available', side_effect=OSError('x')), \
                mock.patch(tr + 'whitelist_active', side_effect=RuntimeError('security down')), \
                mock.patch('cfg.log_helpers._THROTTLE', Throttle(60)), self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(TE.tnc_env(), {'pty_available': False, 'whitelist_active': False})
            self.assertEqual(TE.tnc_env(), {'pty_available': False, 'whitelist_active': False})   # throttled
        self.assertEqual(len(logs.output), 2)                   # one line per check, the second call adds none
        self.assertIn('check pty_available failed, not offered: OSError', logs.output[0])
        self.assertIn('whitelist_active failed, not offered: RuntimeError: security down', logs.output[1])

    def test_working_checks_log_nothing(self):
        tr = 'ax25.ax25_ports.tnc_emu.transport.'
        with mock.patch(tr + 'pty_available', return_value=False), mock.patch(tr + 'whitelist_active', return_value=False):
            with assert_no_logs(self, 'PoPT', 'WARNING'):
                self.assertEqual(TE.tnc_env(), {'pty_available': False, 'whitelist_active': False})

    def test_admin_local_only(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        q = QUERIES['port.tnc_env']
        self.assertEqual((q.role, q.local_only, dict(q.args or {})), ('admin', True, {}))
        with self.assertRaises(QueryRefused):
            LocalClient(core, role='operator').query('port.tnc_env')
        with self.assertRaises(QueryRefused):
            NetSession(core, 'operator').query('port.tnc_env')


class ModelUsesTheFormEnvTest(unittest.TestCase):
    def form(self, **env):
        form = good_form(tcp_bind='127.0.0.1', tcp_port='10093')
        if env:
            form[m.CORE_KEY] = env
        return form

    def test_clash_check_with_the_mirror_ports(self):
        _cfg, errors = m.collect(self.form(port_cfgs={7: OTHER}, whitelist_active=False), [1], 9)
        self.assertEqual([e[0] for e in errors], ['tcp_port'])
        _cfg, errors = m.collect(self.form(port_cfgs={}, whitelist_active=False), [1], 9)
        self.assertEqual(errors, [])                    # counter-check: no other port, no clash

    def test_no_env_no_config_read(self):
        from cfg.popt_config import POPT_CFG
        with mock.patch.object(POPT_CFG, 'get_port_CFGs', side_effect=AssertionError('read')) as read:
            _cfg, errors = m.collect(self.form(), [1], 9, whitelist_active=False)
        read.assert_not_called()
        self.assertEqual(errors, [])

    def test_whitelist_from_the_core(self):
        form = good_form(tcp_bind='0.0.0.0')
        form[m.CORE_KEY] = {'whitelist_active': True, 'port_cfgs': {}}
        self.assertEqual(m.collect(form, [1], 9)[1], [])
        form[m.CORE_KEY] = {'whitelist_active': False, 'port_cfgs': {}}
        self.assertIn('tcp_bind', [e[0] for e in m.collect(form, [1], 9)[1]])   # counter-check
        self.assertEqual(m.core_env({'transport': 'tcp'}), {})
        self.assertEqual(m.core_env({m.CORE_KEY: 'x'}), {})


class TabEnvTest(unittest.TestCase):
    def tab(self, remote=False, kind='tnc2emu'):
        from gui.settings.port_settings.tab import PortSetTab
        tab = SimpleNamespace(_form={'tnc2emu': good_form()}, _remote=remote, _main_cl=object(),
                              _src=SimpleNamespace(port_cfgs=lambda: {7: OTHER}), _kind=lambda: kind)
        return PortSetTab, tab

    def test_asks_the_core_once(self):
        cls, tab = self.tab()
        with mock.patch('gui.settings.core_link.query',
                        return_value={'pty_available': False, 'whitelist_active': True}) as query:
            cls._tnc_env_into_form(tab)
            cls._tnc_env_into_form(tab)
        query.assert_called_once_with(tab._main_cl, 'port.tnc_env')
        env = tab._form['tnc2emu'][m.CORE_KEY]
        self.assertEqual(env, {'port_cfgs': {7: OTHER}, 'pty_available': False, 'whitelist_active': True})
        self.assertEqual(m.transports_offered('tcp', m.core_env(tab._form['tnc2emu']).get('pty_available')),
                         ('tcp', 'serial'))

    def test_remote_and_other_kinds_do_not_ask(self):
        for remote, kind in ((True, 'tnc2emu'), (False, 'kiss')):
            with self.subTest(remote=remote, kind=kind):
                cls, tab = self.tab(remote=remote, kind=kind)
                with mock.patch('gui.settings.core_link.query') as query:
                    cls._tnc_env_into_form(tab)
                query.assert_not_called()
        cls, tab = self.tab()
        with mock.patch('gui.settings.core_link.query', return_value=None):       # no core: ports only
            cls._tnc_env_into_form(tab)
        self.assertEqual(tab._form['tnc2emu'][m.CORE_KEY], {'port_cfgs': {7: OTHER}})


if __name__ == '__main__':
    unittest.main()
