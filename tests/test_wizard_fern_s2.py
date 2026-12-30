"""
Fern-GUI S2 of the mailbox and forward wizards (KOORDINATION>PLAN-WIZARD-23): the windows reach the core only through
the UI client; the save runs in the core as command wizard.apply (core/wizard/wizard_ui_port.py), the window asks
wizard.apply_result (core/wizard/remote.py) and shows the rows like before.
"""
import ast
import os
import unittest
from unittest import mock

from ui_port_area_check import AreaContract
from test_ui_port_s2_facade import fake_core
from core.wizard import remote, wizard_ui_port
from core.wizard.model import ApplyResult, PendingResult
from tests.display_ok import display_ok

WINDOWS = ['gui/wizard/bbs_app.py', 'gui/wizard/fwd_app.py', 'gui/wizard/beacon_app.py', 'gui/wizard/converse_app.py',
           'gui/wizard/netrom_app.py', 'gui/wizard/node_app.py', 'gui/wizard/tnn_app.py',
           'gui/wizard/aprs_app.py', 'gui/wizard/access_app.py',
           'gui/wizard/port_app.py']
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKEN = '0123456789abcdef'


class _Core:
    def __init__(self, bbs=None):
        self._bbs = bbs

    def get_bbs(self):
        return self._bbs


class TestFacade(unittest.TestCase):

    def setUp(self):
        wizard_ui_port._results.clear()

    def test_registered_admin_local_only(self):
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        from core.ui_port.areas import AREA_MODULES
        self.assertIn('core.wizard.wizard_ui_port', AREA_MODULES)
        cmd, qry = COMMANDS['wizard.apply'], QUERIES['wizard.apply_result']
        for item in (cmd, qry):
            self.assertEqual(item.role, 'admin')
            self.assertTrue(item.local_only)
        self.assertTrue(cmd.slow)

    def test_apply_runs_the_wizard_in_the_core_with_the_running_bbs(self):
        bbs = object()
        with mock.patch('core.wizard.bbs_wizard.apply',
                        return_value=[ApplyResult(True, 'wz_res_bb_saved', ('MD1BOX',))]) as app:
            wizard_ui_port._wizard_apply(_Core(bbs), 'bbs', {'call': 'MD1BOX'}, 1, TOKEN)
        state, kwargs = app.call_args[0][0], app.call_args[1]
        self.assertEqual(state, {'call': 'MD1BOX'})
        self.assertEqual(kwargs['ctx'], {'bbs': bbs, 'lang': 1})
        self.assertEqual(wizard_ui_port._wizard_apply_result(None, TOKEN),
                         [[True, 'wz_res_bb_saved', ['MD1BOX'], False]])
        self.assertIsNone(wizard_ui_port._wizard_apply_result(None, TOKEN))       # read once

    def test_fwd_without_running_bbs(self):
        with mock.patch('core.wizard.fwd_wizard.apply', return_value=[]) as app:
            wizard_ui_port._wizard_apply(_Core(None), 'fwd', {}, 0, TOKEN)
        self.assertIsNone(app.call_args[1]['ctx']['bbs'])
        self.assertEqual(wizard_ui_port._wizard_apply_result(None, TOKEN), [])

    def test_failure_reaches_the_window(self):
        with self.assertRaises(ValueError):
            wizard_ui_port._wizard_apply(_Core(), 'nope', {}, 0, TOKEN)
        rows = wizard_ui_port._wizard_apply_result(None, TOKEN)
        self.assertEqual(rows[0][:2], [False, 'wz_apply_error'])
        self.assertIn('nope', rows[0][2][0])

    def test_port_cfgs_without_bytes(self):
        cfgs = {0: {'parm_PortName': 'TNC', 'parm_kiss_init_cmd': b'\xc0', 'parm_list': [1, b'x'], 'n': (1, 2)}}
        with mock.patch('cfg.popt_config.POPT_CFG.get_port_CFGs', return_value=cfgs):
            got = wizard_ui_port._wizard_port_cfgs(None)
        self.assertEqual(got, {0: {'parm_PortName': 'TNC', 'n': [1, 2]}})
        from core.ui_port.queries import QUERIES
        self.assertEqual((QUERIES['wizard.port_cfgs'].role, QUERIES['wizard.port_cfgs'].local_only), ('admin', True))

    def test_poll_stays_in_the_core(self):
        answers = [None, (True, 'wz_res_port_running', (1,))]
        res = ApplyResult(True, 'wz_res_port_starting', (1,), poll=lambda: answers.pop(0))
        with mock.patch('core.wizard.port_wizard.apply', return_value=[ApplyResult(True, 'x'), res]):
            wizard_ui_port.APPLY['probe'] = wizard_ui_port._apply_of('port_wizard', lambda core, lang: {})
            try:
                wizard_ui_port._wizard_apply(_Core(), 'probe', {}, 0, TOKEN)
            finally:
                wizard_ui_port.APPLY.pop('probe')
        rows = wizard_ui_port._wizard_apply_result(None, TOKEN)
        self.assertEqual([r[3] for r in rows], [False, True])
        client = _Client([rows])
        client.query = lambda name, /, **args: (wizard_ui_port._wizard_apply_result(None, args['token'])
                                                if name == 'wizard.apply_result' else
                                                wizard_ui_port._wizard_apply_poll(None, **args))
        wizard_ui_port._keep(TOKEN, rows, {1: res.poll})
        with mock.patch('core.wizard.remote.secrets.token_hex', return_value=TOKEN):
            got = remote.remote_apply('port')({}, {'client': client})[0]
        client.calls.clear()
        out = got.poll()
        self.assertIsNone(out[0].poll)
        self.assertIsNone(out[1].poll())
        self.assertEqual(out[1].poll(), (True, 'wz_res_port_running', (1,)))
        self.assertEqual(wizard_ui_port._wizard_apply_poll(None, TOKEN, 1)[:2], [False, 'wz_apply_error'])

    def test_live_parts_like_the_windows_gave(self):
        core = _Core('BBS')
        seen = {}
        for wid, module in (('bbs', 'bbs_wizard'), ('fwd', 'fwd_wizard'), ('beacon', 'beacon_wizard'),
                            ('aprs', 'aprs_wizard'), ('access', 'access_wizard')):
            with mock.patch(f'core.wizard.{module}.apply', return_value=[]) as app:
                wizard_ui_port.APPLY[wid](core, {}, 2)
            seen[wid] = app.call_args[1]['ctx']
        self.assertEqual(seen['bbs'], {'bbs': 'BBS', 'lang': 2})
        self.assertEqual(seen['fwd'], {'bbs': 'BBS', 'lang': 2})
        self.assertIs(seen['beacon']['popt_handler'], core)
        self.assertEqual(seen['aprs'], {'ais': None})
        self.assertEqual(seen['access'], {'lang': 2})
        with mock.patch('core.wizard.port_wizard.apply', return_value=[]) as app:
            wizard_ui_port.APPLY['port'](mock.Mock(port_manager='PM'), {}, 0)
        self.assertEqual(app.call_args[1]['ctx'], {'port_manager': 'PM'})

    def test_build_args_from_the_core(self):
        cfg = mock.Mock()
        cfg.get_routing_cfg.return_value = {'node': {'alias': 'NODE'}}
        cfg.get_port_CFGs.return_value = {1: {'parm_kiss_init_cmd': b'\x00', 'parm_PortName': 'P1'}}
        cfg.get_stat_CFGs.return_value = {'MD1ABC': {'stat_parm_cli': 'NODE'}}
        cfg.get_converse_cfg.return_value = {'enabled': True}
        with mock.patch('cfg.popt_config.POPT_CFG', cfg), \
                mock.patch('core.routing.config.resolve_node_call', return_value='MD1NOD'):
            got = wizard_ui_port._wizard_build_args(None, 'tnn')
            self.assertEqual(got, {'routing': {'node': {'alias': 'NODE'}}, 'ports': {1: {'parm_PortName': 'P1'}},
                                   'stations': {'MD1ABC': {'stat_parm_cli': 'NODE'}}, 'converse': {'enabled': True}})
            self.assertEqual(wizard_ui_port._wizard_build_args(None, 'converse')['node_call'], 'MD1NOD')
        with self.assertRaises(ValueError):
            wizard_ui_port._wizard_build_args(None, 'nope')
        windows = {os.path.basename(f)[:-len('_app.py')] for f in WINDOWS} - {'bbs', 'fwd'}
        self.assertEqual(set(wizard_ui_port.BUILD_ARGS), windows)

    def test_window_does_not_open_without_config(self):
        from cfg import log_helpers
        from gui.wizard import core_link
        # R67 (GUI-2 reading): a closed core is a throttled WARNING, no ERROR (tests/test_wizard_center_r67)
        with self.assertLogs('PoPT', 'WARNING'), mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle()):
            self.assertIsNone(core_link.build_args(None, 'port'))

    def test_access_info_from_the_core(self):
        with mock.patch('core.wizard.access_wizard.access_info', return_value={'level': 'admin'}) as info:
            self.assertEqual(wizard_ui_port._wizard_access_info(None, 'MD1ABC'), {'level': 'admin'})
        self.assertEqual(info.call_args[0][1], 'MD1ABC')
        with self.assertRaises(ValueError):
            wizard_ui_port._wizard_access_info(None, 'X' * 17)
        from core.wizard import access_wizard
        asked = []
        wizard = access_wizard.build({}, info_of=lambda call: asked.append(call) or access_wizard.access_info(None, ''))
        from core.wizard.model import WizardRun
        run = WizardRun(wizard, state={'call': 'MD1ABC'})
        run.current_step()
        [f.choices(run.state) for s in wizard.steps for f in s.fields if callable(f.choices)]
        self.assertIn('MD1ABC', asked)

    def test_routing_and_converse_parts(self):
        engine = mock.Mock(admin='ADMIN')
        core = mock.Mock(get_routing_engine=lambda: engine, get_loConverse=lambda: 'CONV')
        seen = {}
        with mock.patch.object(wizard_ui_port, '_netrom_node', return_value='MD1NOD'):
            for wid, module in (('converse', 'converse_wizard'), ('netrom', 'netrom_wizard'),
                                ('node', 'node_wizard')):
                with mock.patch(f'core.wizard.{module}.apply', return_value=[]) as app:
                    wizard_ui_port.APPLY[wid](core, {}, 1)
                seen[wid] = app.call_args[1]['ctx']
            tnn = mock.Mock()
            tnn.apply.return_value = []
            with mock.patch.object(wizard_ui_port, '_tnn_wizard', return_value=tnn):
                wizard_ui_port.APPLY['tnn'](core, {'a': 1}, 1)
            self.assertEqual(tnn.apply.call_args[0][0], {'a': 1})
            seen['tnn'] = tnn.apply.call_args[0][1]
        self.assertEqual(seen['converse'], {'converse': 'CONV'})
        self.assertEqual(seen['netrom'], {'admin': 'ADMIN', 'node': 'MD1NOD', 'lang': 1})
        self.assertEqual(seen['node'], {'admin': 'ADMIN', 'lang': 1})
        self.assertEqual(seen['tnn'], {'admin': 'ADMIN', 'converse': 'CONV', 'lang': 1})
        conv = mock.Mock()
        conv.l4_available.return_value = True
        self.assertTrue(wizard_ui_port._wizard_converse_l4(mock.Mock(get_loConverse=lambda: conv)))
        conv.l4_available.side_effect = RuntimeError
        self.assertFalse(wizard_ui_port._wizard_converse_l4(mock.Mock(get_loConverse=lambda: conv)))
        self.assertFalse(wizard_ui_port._wizard_converse_l4(mock.Mock(get_loConverse=lambda: None)))

    def test_rows_are_plain(self):
        rows = wizard_ui_port._rows([ApplyResult(True, 'k', (1, 'a', None, object))])
        self.assertEqual(rows[0][2][:3], [1, 'a', None])
        self.assertIsInstance(rows[0][2][3], str)

    def test_token_checked_and_results_bounded(self):
        for bad in ('', 'XYZ', 'a' * 65):
            with self.assertRaises(ValueError):
                wizard_ui_port._wizard_apply_result(None, bad)
        for n in range(wizard_ui_port.KEEP + 3):
            wizard_ui_port._keep(f'{n:x}', [])
        self.assertEqual(len(wizard_ui_port._results), wizard_ui_port.KEEP)


class _Client:
    def __init__(self, answers=()):
        self.calls = []
        self.answers = list(answers)

    def call(self, name, /, **args):
        self.calls.append((name, args))
        return 1

    def query(self, name, /, **args):
        assert name == 'wizard.apply_result'
        return self.answers.pop(0) if self.answers else None


class TestRemoteApply(unittest.TestCase):

    def test_sends_and_polls(self):
        client = _Client([None, [[True, 'wz_res_bb_saved', ['MD1BOX']], [False, 'wz_res_bb_fail', []]]])
        res = remote.remote_apply('bbs')({'a': 1}, {'client': client, 'lang': 2})
        self.assertEqual(len(res), 1)
        self.assertIsInstance(res[0], PendingResult)
        self.assertTrue(res[0].ok)
        name, args = client.calls[0]
        self.assertEqual(name, 'wizard.apply')
        self.assertEqual((args['wizard'], args['state'], args['lang']), ('bbs', {'a': 1}, 2))
        self.assertIsNone(res[0].poll())
        rows = res[0].poll()
        self.assertEqual([(r.ok, r.text_key, r.args) for r in rows],
                         [(True, 'wz_res_bb_saved', ('MD1BOX',)), (False, 'wz_res_bb_fail', ())])

    def test_no_client_or_refused(self):
        self.assertEqual(remote.remote_apply('bbs')({}, {})[0].text_key, 'wz_apply_error')
        client = _Client()
        client.call = mock.Mock(side_effect=ValueError('refused'))
        res = remote.remote_apply('bbs')({}, {'client': client})
        self.assertFalse(res[0].ok)

    def test_no_answer_ends(self):
        with mock.patch.object(remote, 'WAIT_S', -1):
            res = remote.remote_apply('bbs')({}, {'client': _Client()})
        rows = res[0].poll()
        self.assertFalse(rows[0].ok)


class TestNoCoreAccessInWindows(unittest.TestCase):
    """ what the S2 architecture guard counts (get_PH_mainGUI, the handler, USER_DB) and the live parts are gone;
    reading POPT_CFG is allowed (the guard counts writes only) """

    def test_sources(self):
        for rel in WINDOWS:
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            names = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
                    {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            for bad in ('get_PH_mainGUI', 'popt_handler', 'port_handler', 'get_bbs', 'get_aprs_ais', 'get_loConverse',
                        'get_routing_engine', 'port_manager', 'USER_DB'):
                self.assertNotIn(bad, names, (rel, bad))

    def test_open_uses_the_client(self):
        from gui.wizard import access_app, aprs_app, port_app, beacon_app, bbs_app, converse_app, fwd_app, netrom_app, node_app, tnn_app

        class Gui:
            main_win = None

            def __init__(self, client):
                self.client = client

            def get_ui_client(self):
                return self.client

        class Client:
            def query(self, name, /, **args):
                if name == 'wizard.port_cfgs':
                    return {}
                if name == 'wizard.converse_l4':
                    return True
                if name == 'wizard.build_args':
                    parts = wizard_ui_port.BUILD_ARGS[args['wizard']]
                    return {p: ('' if p == 'node_call' else [] if p == 'station_keys' else {}) for p in parts}
                return {'area': args['area'], 'version': 1, 'value': {'bbs_main': {}, 'stat_cfgs': {}}[args['area']]}

        made = []
        for mod, opener in ((bbs_app, bbs_app.open_bbs_wizard), (fwd_app, fwd_app.open_fwd_wizard),
                            (beacon_app, beacon_app.open_beacon_wizard),
                            (converse_app, converse_app.open_converse_wizard),
                            (netrom_app, netrom_app.open_netrom_wizard), (node_app, node_app.open_node_wizard),
                            (tnn_app, tnn_app.open_tnn_wizard), (aprs_app, aprs_app.open_aprs_wizard),
                            (access_app, access_app.open_access_wizard), (port_app, port_app.open_port_wizard)):
            mod._OPEN.clear()
            with mock.patch.object(mod, 'WizardWindow', side_effect=lambda run, **kw: made.append(run) or
                                   mock.Mock(_closed=False, run=run)):
                client = Client()
                self.assertIsNotNone(opener(Gui(client)))
                self.assertIs(made[-1].ctx['client'], client)
                self.assertEqual(made[-1].wizard.apply.__qualname__, 'remote_apply.<locals>.apply')
            mod._OPEN.clear()
            self.assertIsNone(opener(Gui(None)))         # no client: no window that can not save


class _Converse:
    def l4_available(self):
        return True


class TestWizardUiPortContract(AreaContract, unittest.TestCase):
    """ core/ui_port/REGISTRIEREN.md 3: names, roles, docs, local_only, argument types and plain answers (also
        over the JSON wire) of core.wizard.wizard_ui_port; the round-trip contract test takes these samples """
    MODULE = 'core.wizard.wizard_ui_port'
    AREA = 'wizard'
    SAMPLE_ARGS = {'wizard': 'beacon', 'state': {}, 'lang': 0, 'token': '0123456789abcdef', 'call': 'MD2ABC',
                   'index': 0}

    def make_core(self):
        core = fake_core()
        core.get_loConverse = lambda: _Converse()        # wizard.converse_l4
        return core


class TestDonePage(unittest.TestCase):

    def test_pending_rows_replace_saving(self):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        from core.wizard.model import Wizard, WizardRun
        from gui.wizard.tk_wizard import WizardWindow
        answers = [None, [ApplyResult(True, 'wz_res_bb_saved', ('MD1BOX',))]]
        wizard = Wizard('t', 'wz_bb_title', [], plan=lambda s: [],
                        apply=lambda s, c: [PendingResult('wz_res_applying', lambda: answers.pop(0) if answers else None)])
        root = tk.Tk()
        root.withdraw()
        try:
            run = WizardRun(wizard)
            opened = []
            win = WizardWindow(run, master=root, lang=0, lang_key='', followups=[('wz_fw_next_settings',
                                                                                lambda: opened.append(1))])
            win._finish()
            root.update()
            texts = self._texts(win)
            self.assertTrue(any('PoPT speichert' in t for t in texts), texts)
            self.assertFalse(any(t.startswith('BBS-Einstellungen') for t in texts))    # no follow-up yet
            win._poll_result(0, run.results[0])         # still running
            self.assertIsInstance(run.results[0], PendingResult)
            win._poll_result(0, run.results[0])
            root.update()
            self.assertEqual([r.text_key for r in run.results], ['wz_res_bb_saved'])
            texts = self._texts(win)
            self.assertTrue(any('MD1BOX' in t for t in texts), texts)
            self.assertTrue(any(t.startswith('BBS-Einstellungen') for t in texts), texts)
            win.close()
        finally:
            root.destroy()

    @staticmethod
    def _texts(win):
        out = []
        stack = [win.win]
        while stack:
            w = stack.pop()
            stack.extend(w.winfo_children())
            try:
                out.append(str(w.cget('text')))
            except Exception:
                pass
        return out


if __name__ == '__main__':
    unittest.main()
