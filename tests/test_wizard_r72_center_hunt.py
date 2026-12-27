"""
R72 center hunt (KOORDINATION): the setup center on a station far away and right after a fix.

  1. A remote window (PoPT --remote, RemoteBoot.closes_station False) checks the station's config: the rows come
     from the core (wizard.setup_check), never from the local POPT_CFG; no answer gives one finding that says so.
  2. The window a fix opened checks again when it closes - the fixed finding goes also when the focus then goes to
     the main window and not back to the center.
  3. Every text of the center and the check has its 11 languages.
"""
import unittest
from unittest import mock

from core.wizard import setup_check as sc


def _destroy(root):
    try:
        root.destroy()
    except Exception:
        pass


class _Boot:
    def __init__(self, closes):
        self.closes_station = closes


class _Gui:
    def __init__(self, closes=True):
        self.core_boot = _Boot(closes)


class TestCoreQuery(unittest.TestCase):
    def test_registered_admin_local_only(self):
        from core.ui_port.queries import QUERIES
        import core.wizard.wizard_ui_port  # noqa: F401 - registers
        q = QUERIES['wizard.setup_check']
        self.assertEqual(q.role, 'admin')
        self.assertFalse(q.slow)            # core_query (sync) asks it

    def test_rows_are_the_check_of_the_core_config(self):
        from core.wizard import wizard_ui_port as w
        found = [sc.Finding(sc.LEVEL_ERROR, 'wz_ck_no_port', (), sc.FIX_PORT, ''),
                 sc.Finding(sc.LEVEL_INFO, 'wz_ck_rxq_not_read', (3, b'x'), sc.FIX_SETTINGS, 'port')]
        with mock.patch.object(sc, 'check_popt_cfg', return_value=found) as chk, \
                mock.patch.object(w, '_peer_query', return_value=None):
            rows = w._wizard_setup_check(object())
        self.assertEqual(rows, [['error', 'wz_ck_no_port', [], 'port', ''],
                                ['info', 'wz_ck_rxq_not_read', [3, "b'x'"], 'settings', 'port']])
        kw = chk.call_args.kwargs
        self.assertIsNone(kw['uds_partners'])           # no answer of the partner query: that finding is silent
        self.assertIsNone(kw['gpio_pairs'])
        self.assertIsNone(kw['gpio_has_read']('MD1ABC'))
        self.assertNotIn('shell_pairs', kw)             # prp.shell_state is core only: never asked from here

    def test_peer_queries_are_used(self):
        from cfg.popt_config import POPT_CFG
        from core.wizard import wizard_ui_port as w
        answers = {'udbsync.partners': [{'call': 'MD2ABC'}],
                   'prp.ui_keys': {'usable': True, 'pairs': [['MD1ABC', 'MD2ABC', 'x']], 'more': False},
                   'rights.function_right': True}
        prp = {'ui_gpio_enabled': True}
        with mock.patch.object(sc, 'check_popt_cfg', return_value=[]) as chk, \
                mock.patch.object(w, '_peer_query', side_effect=lambda core, query, **a: answers[query]), \
                mock.patch.object(type(POPT_CFG), 'prp_cfg', new_callable=mock.PropertyMock, return_value=prp):
            w._wizard_setup_check(object())
            kw = chk.call_args.kwargs
            self.assertIs(kw['gpio_has_read']('MD1ABC'), True)
        self.assertEqual(kw['uds_partners'], [{'call': 'MD2ABC'}])
        self.assertEqual(kw['gpio_pairs'], [('MD1ABC', 'MD2ABC')])

    def test_peer_query_unknown_or_failing(self):
        from core.wizard import wizard_ui_port as w
        self.assertIsNone(w._peer_query(object(), 'no.such.query'))
        from core.ui_port import queries
        bad = mock.Mock(fnc=mock.Mock(side_effect=RuntimeError('x')))
        with mock.patch.dict(queries.QUERIES, {'x.bad': bad}):
            self.assertIsNone(w._peer_query(object(), 'x.bad'))

    def test_runs_on_a_real_config(self):
        """ the query itself on the test copy's config: plain rows, every key with a text """
        from core.wizard import wizard_ui_port as w
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        rows = w._wizard_setup_check(object())
        self.assertIsInstance(rows, list)
        for row in rows:
            self.assertEqual(len(row), 5)
            self.assertIn(row[0], sc.LEVELS)
            self.assertIn(row[1], STR_TABLE_WIZARD)
            for a in row[2]:
                self.assertIsInstance(a, (type(None), bool, int, float, str))


class TestRemoteCenter(unittest.TestCase):
    def test_remote_window(self):
        from gui.wizard.center_app import remote_window
        self.assertTrue(remote_window(_Gui(closes=False)))
        self.assertFalse(remote_window(_Gui(closes=True)))
        self.assertFalse(remote_window(object()))          # the GUI in the core's process (no core_boot yet)

    def test_remote_check_rows(self):
        from gui.wizard import center_app
        rows = [['error', 'wz_ck_no_port', [], 'port', ''], ['warn', 'wz_ck_rxq_not_read', [3], 'settings', 'port'],
                ['bogus', 'x', [], '', ''], 'junk', ['info', 'wz_ck_no_locator']]
        with mock.patch('gui.guiMain.ui_access.core_query', return_value=rows) as q:
            out = center_app.remote_check(_Gui(closes=False))
        q.assert_called_once()
        self.assertEqual(q.call_args.args[1], 'wizard.setup_check')
        self.assertEqual([(f.level, f.text_key, f.args, f.fix, f.area) for f in out],
                         [('error', 'wz_ck_no_port', (), 'port', ''),
                          ('warn', 'wz_ck_rxq_not_read', (3,), 'settings', 'port')])
        self.assertEqual(center_app.fix_target(out[1]), 'settings:port')

    def test_remote_check_without_answer(self):
        from gui.wizard import center_app
        for answer in (None, {'x': 1}):
            with mock.patch('gui.guiMain.ui_access.core_query', return_value=answer):
                out = center_app.remote_check(_Gui(closes=False))
            self.assertEqual([(f.level, f.text_key, f.fix) for f in out], [('warn', 'wz_sc_remote_no_check', '')])
        with mock.patch('gui.guiMain.ui_access.core_query', side_effect=RuntimeError('gone')):
            self.assertEqual(center_app.remote_check(_Gui(closes=False))[0].text_key, 'wz_sc_remote_no_check')

    def _check_of(self, gui):
        from gui.wizard import center_app
        got = {}

        def fake(master, **kw):
            got.update(kw)
            return mock.Mock(_closed=False)
        gui.main_win = None
        with mock.patch.object(center_app, 'SetupCenter', side_effect=fake), \
                mock.patch.dict(center_app._OPEN, {}, clear=True):
            center_app.open_setup_center(gui)
        return got['check']

    def test_open_setup_center_remote_uses_the_core(self):
        from gui.wizard import center_app
        check = self._check_of(_Gui(closes=False))
        with mock.patch.object(center_app, 'remote_check', return_value=['R']) as rc, \
                mock.patch.object(sc, 'check_popt_cfg') as local:
            self.assertEqual(check(), ['R'])
        rc.assert_called_once()
        local.assert_not_called()                   # counter-check: the local config is not read

    def test_open_setup_center_local_reads_the_config(self):
        from gui.wizard import center_app
        check = self._check_of(_Gui(closes=True))
        with mock.patch.object(center_app, 'remote_check') as rc, \
                mock.patch.object(sc, 'check_popt_cfg', return_value=['L']):
            self.assertEqual(check(), ['L'])
        rc.assert_not_called()


class TestFixedFindingGoes(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.tk = tk
        self.addCleanup(_destroy, self.root)
        self.root.withdraw()
        self.findings = [sc.Finding(sc.LEVEL_ERROR, 'wz_ck_no_port', (), sc.FIX_PORT, '')]
        self.opened = []
        from gui.wizard.center_app import SetupCenter
        self.win = SetupCenter(self.root, lang=0, check=lambda: list(self.findings), opener=self._open,
                               modules=lambda: 'all', core_missing=lambda: False, core_reset=lambda: None)
        self.win.REFRESH_AFTER_MS = 1
        self.win.win.unbind('<FocusIn>')         # only the watch checks again here (the focus way: r67 tests)
        self.addCleanup(self.win.close)

    def _open(self, name):
        top = self.tk.Toplevel(self.root)
        self.tk.Label(top, text=name).pack()
        self.opened.append(top)
        return top

    def _counting(self):
        """ refresh replaced by a plain function that counts (not a Mock: tkinter's after() of Python 3.8 copies
        func.__name__, a Mock has none - the callback failed inside Tk and nothing was counted) """
        calls = []

        def counted():
            calls.append(1)
        patch = mock.patch.object(self.win, 'refresh', new=counted)

        class _Ctx:
            def __enter__(self_):
                patch.start()
                return calls

            def __exit__(self_, *exc):
                patch.stop()
        return _Ctx()

    def _settle(self):
        for _ in range(5):
            self.root.update()
            self.root.after(5)
        self.root.update()

    def _rows(self):
        return [self.win.tree.item(i, 'values')[0] for i in self.win.tree.get_children()]

    def test_closing_the_fix_window_checks_again(self):
        self.win.refresh()
        self.assertEqual(len(self.win.findings), 1)
        self.win.tree.selection_set('0')
        self.win.fix()
        self.assertEqual(len(self.opened), 1)
        self.findings = []                       # the user saved the fix in the window ...
        self.opened[0].destroy()                 # ... and closed it; the focus goes elsewhere
        self._settle()
        self.assertEqual(self.win.findings, [])
        self.assertEqual(self._rows(), [self.win._t('wz_sc_all_ok')])

    def test_a_child_going_does_not_check(self):
        self.win.refresh()
        self.win.tree.selection_set('0')
        self.win.fix()
        with self._counting() as ref:
            self.opened[0].winfo_children()[0].destroy()
            self._settle()
            self.assertEqual(ref, [])

    def test_wizard_object_with_win(self):
        holder = mock.Mock()
        holder.win = self.tk.Toplevel(self.root)
        self.win._watch(holder)
        with self._counting() as ref:
            holder.win.destroy()
            self._settle()
            self.assertEqual(ref, [1])

    def test_watched_once_and_not_self(self):
        top = self.tk.Toplevel(self.root)
        self.win._watch(top)
        self.win._watch(top)                     # a reused settings window: one watch
        self.win._watch(self.win.win)
        self.win._watch(None)
        self.win._watch('x')
        self.assertEqual(self.win._watched, {str(top)})
        with self._counting() as ref:
            top.destroy()
            self._settle()
            self.assertEqual(ref, [1])
        self.assertEqual(self.win._watched, set())

    def test_closed_center_does_not_check(self):
        top = self.tk.Toplevel(self.root)
        self.win._watch(top)
        self.win.close()
        with self._counting() as ref:
            top.destroy()
            self._settle()
            self.assertEqual(ref, [])


class TestTexts(unittest.TestCase):
    LANGS = 11
    SAME_AS_EN = {'wz_sc_fix_routing',      # 'Routing › IP': the routing window is called 'Routing' in pl (string_tab)
                  'wz_sc_assistants'}       # 'Assistants' is the French word as well

    def test_remote_text(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        texts = STR_TABLE_WIZARD['wz_sc_remote_no_check']
        self.assertEqual(len(texts), self.LANGS)
        again = STR_TABLE_WIZARD['wz_sc_again']
        for nr, text in enumerate(texts):           # names the button the way it reads in that language
            self.assertIn(again[nr].replace('↻', '').strip(), text)

    def test_center_and_check_translated(self):
        """ no text of the check or the center left in English in fr..es (de, en, nl were written first) """
        import re
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        bad = []
        for key, texts in STR_TABLE_WIZARD.items():
            if not key.startswith(('wz_ck_', 'wz_sc_')) or key in self.SAME_AS_EN:
                continue
            self.assertEqual(len(texts), self.LANGS, key)
            if not re.search('[A-Za-z]{4}', texts[1]):
                continue
            same = [nr for nr in range(3, self.LANGS) if texts[nr] == texts[1]]
            if same:
                bad.append((key, same))
        self.assertEqual(bad, [])

    def test_placeholders_match_english(self):
        from cfg.string_tab_wizard import STR_TABLE_WIZARD
        for key, texts in STR_TABLE_WIZARD.items():
            if key.startswith(('wz_ck_', 'wz_sc_')):
                for nr, text in enumerate(texts):
                    self.assertEqual(text.count('{}'), texts[1].count('{}'), (key, nr))


if __name__ == '__main__':
    unittest.main()
