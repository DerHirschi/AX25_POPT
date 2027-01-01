"""PRIO 87 R7 (DEV-GUI-2): button 'Take over …' of the route audit suggestions. Active only for a suggestion with
a BBS draft (apply owner 'bbs'), with the role admin of the UI client and when the BBS side can take it
(settings_draft.can_take); greyed otherwise with the reason as tooltip. The click opens the BBS settings with
the draft (open_bbs_settings_draft), a refusal goes to the status line. Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.statistics.hub import StatisticsHub
from tests.test_route_audit import FakeMH, provider
from tests.test_route_audit_window import facade_calls
from tests.stats_facade_fake import stats_facade

PAUSE = {'owner': 'bbs', 'action': 'pause_partner', 'args': {'partner': 'MD2BBS'}, 'undo_hint_key': 'ra_s_b_undo'}


def make_sug(sid, apply):
    from core.route_audit.rules import Suggestion
    return Suggestion(sid, 'bbs', 'B4', 'ra_s_a3', {'digi': 'MD2BBS'}, 'ra_s_a3_reason',
                      {'digi': 'MD2BBS', 'days': 3, 'n': 1}, 'ra_s_a3_benefit', 'medium', basis=('B4', sid),
                      apply=apply)


class TakeTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        core = SimpleNamespace(get_statistics=lambda: self.hub)
        self.client = stats_facade(core)
        self.client.role = 'admin'
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(),
                                        get_ui_client=lambda: self.client, ui_client=self.client)
        self.can = mock.patch('gui.route_audit.window.can_take', return_value=(True, ''))
        self.can_mock = self.can.start()
        self.addCleanup(self.can.stop)
        self.open = mock.patch('gui.route_audit.window.open_bbs_settings_draft', return_value=(True, ''))
        self.open_mock = self.open.start()
        self.addCleanup(self.open.stop)
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)
        sugs = [make_sug('B4|bbs|MD2BBS', PAUSE), make_sug('B5|bbs|MD3BBS', None)]

        class Engine:
            def suggestions(self, force=False, with_hidden=False, with_resolved=False):
                return {'time': 0.0, 'open': list(sugs), 'hidden': [], 'counts': {}}
        self.hub.route_audit = Engine()
        facade_calls(self, self.hub)
        self.hub.run_job = lambda kind, pid, args, orig=self.hub.run_job: (
            self.hub.route_audit.suggestions() if kind == 'suggestions' else orig(kind, pid, args))
        self.win._nav.selection_set('suggestions')
        self.root.update()
        self.assertTrue(self.pump(lambda: len(self.win._sug_tree.tree.get_children()) == 2))

    def tearDown(self):
        if hasattr(self, 'win'):
            self.win.destroy_win()
            self.hub.stop(timeout=2.0)
            self.root.destroy()

    def pump(self, until, timeout=8.0):
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            self.root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def choose(self, idx):
        self.win._sug_tree.tree.selection_set(str(idx))
        self.root.update()

    def state(self):
        return str(self.win._take_btn.cget('state'))

    def tr(self, key):
        return self.win._getTabStr(key)

    def test_greyed_without_choice(self):
        self.assertEqual(self.state(), 'disabled')

    def test_active_with_draft_and_admin(self):
        self.choose(0)
        self.assertEqual(self.state(), 'normal')
        self.assertEqual(self.win._take_why, '')
        self.assertEqual(self.win._take_hint.cget('text'), self.tr('ra_s_b_undo'))
        self.assertIs(self.can_mock.call_args[0][0], self.root_win)
        self.assertEqual(self.can_mock.call_args[0][1], PAUSE)

    def test_greyed_without_draft(self):
        self.choose(1)
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('ra_s_take_none'))
        self.assertEqual(self.win._take_hint.cget('text'), '')

    def test_greyed_without_admin(self):
        self.client.role = 'operator'
        self.choose(0)
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('ra_s_take_admin'))
        self.can_mock.assert_not_called()

    def test_greyed_when_bbs_cannot_take(self):
        self.can_mock.return_value = (False, 'bbs_draft_partner_unknown')
        self.choose(0)
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('bbs_draft_partner_unknown'))

    def test_bbs_side_raising_greys_only(self):
        self.can_mock.side_effect = RuntimeError('x')
        self.choose(0)
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('bbs_draft_bad'))

    def test_click_opens_draft(self):
        self.choose(0)
        self.win._take_btn.invoke()
        self.open_mock.assert_called_once_with(self.root_win, PAUSE)

    def test_click_checks_role_again(self):
        self.choose(0)
        self.client.role = 'operator'                   # role lost while the window was open
        self.win._take()
        self.open_mock.assert_not_called()
        self.assertEqual(self.win._status.cget('text'), self.tr('ra_s_take_admin'))
        self.assertEqual(self.state(), 'disabled')

    def test_refusal_and_already_in_status(self):
        self.choose(0)
        for reason in ('bbs_draft_other_window', 'bbs_draft_already'):
            self.open_mock.return_value = (reason == 'bbs_draft_already', reason)
            self.win._take()
            self.assertEqual(self.win._status.cget('text'), self.tr(reason))

    def test_keyboard_enter_invokes(self):
        self.choose(0)
        self.root.deiconify()
        self.win.update()
        self.win._take_btn.focus_force()
        self.win.update()
        self.win._take_btn.event_generate('<Return>')
        self.win.update()
        self.open_mock.assert_called_once()

    def test_texts_in_all_languages(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        for key in ('ra_s_take', 'ra_s_take_none', 'ra_s_take_admin'):
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            self.assertEqual(len(set(texts)), 11, key)          # every language its own text


class UndoHintListTest(TakeTest):
    """ Security-364 KANN: undo_hint_key only from window.UNDO_HINT_KEYS """
    def test_unknown_hint_key_not_shown(self):
        for key in ('ra_s_take_admin', 'cfg_bad', '', None, 123):
            PAUSE_X = dict(PAUSE, undo_hint_key=key)
            sug = make_sug('B4|bbs|MD4BBS', PAUSE_X)
            self.win._update_take(sug)
            self.assertEqual(self.win._take_hint.cget('text'), '', repr(key))
            self.assertEqual(self.state(), 'normal')       # the button itself is not affected

    def test_known_hint_key_shown(self):
        from gui.route_audit.window import UNDO_HINT_KEYS
        self.assertIn('ra_s_b_undo', UNDO_HINT_KEYS)
        self.win._update_take(make_sug('B4|bbs|MD4BBS', PAUSE))
        self.assertEqual(self.win._take_hint.cget('text'), self.tr('ra_s_b_undo'))

    def test_rules_use_only_listed_keys(self):
        """ every undo_hint_key the route audit rules hand out is in the list (else the hint would vanish) """
        import re
        import core.route_audit.rules as rl
        from gui.route_audit.window import UNDO_HINT_KEYS
        with open(rl.__file__, encoding='utf-8') as f:
            keys = set(re.findall(r"'undo_hint_key':\s*'([a-z0-9_]+)'", f.read()))
        self.assertTrue(keys)
        self.assertLessEqual(keys, UNDO_HINT_KEYS)

    # the parent's tests run in TakeTest already
    for _n in [n for n in dir(TakeTest) if n.startswith('test_')]:
        locals()[_n] = None
    del _n


class RealCanTakeTest(TakeTest):
    """ the real settings_draft.can_take (no stand-in): a partner the BBS config does not know greys the button """
    def setUp(self):
        super().setUp()
        from gui.bbs_gui.bbs_settings.settings_draft import can_take
        self.can_mock.side_effect = can_take            # the stand-in passes on to the real BBS side

    def test_unknown_partner_greyed_by_bbs_side(self):
        self.choose(0)
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('bbs_draft_partner_unknown'))

    # the stand-in tests of the parent class do not apply here
    test_active_with_draft_and_admin = test_greyed_when_bbs_cannot_take = test_bbs_side_raising_greys_only = None
    test_click_opens_draft = test_click_checks_role_again = test_refusal_and_already_in_status = None
    test_keyboard_enter_invokes = None


class ApplyOverFacadeTest(unittest.TestCase):
    def test_apply_survives_plain_round_trip(self):
        """ the window gets the suggestions over the facade as SimpleNamespace: apply stays a plain dict """
        from core.statistics.stats_ui_port import to_plain
        from gui.plots.statistic.facade_hub import from_plain
        got = from_plain('suggestions', to_plain({'time': 1.0, 'open': [make_sug('x', PAUSE)], 'hidden': []}))
        self.assertEqual(got['open'][0].apply, PAUSE)


if __name__ == '__main__':
    unittest.main()
