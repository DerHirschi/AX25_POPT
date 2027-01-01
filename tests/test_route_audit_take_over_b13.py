"""R83 B13 (gap audit, PLAN ROUTEN_AUDIT 5.3, N73, N146): "take over …" of the route audit for AX.25 and NET/ROM, as
a draft in the owner's window - nothing is applied by the audit:

  * the rules A1/A2 hand out a connect draft (target, port id, way), N1/N3 a lock draft (dest, neighbour);
  * gui/route_audit/take_over: roles (connect: operator/admin, routing: admin), routing only locally
    (routing.check_block is local_only), a frozen apply (remote GUI) taken as plain data, texts of the draft;
  * the window: the connect dialog prefilled (gui.netmap.open.connect_dialog), the routing window on Network/Check
    with the way chosen and the hint to press "Block way", greyed with the reason otherwise; the row menu
    (take over, the responsible window, hide, copy the reason);
  * the routing window's check tab chooses the way and gives "Block way" the focus (select_item), it locks nothing.
Invented calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from core.route_audit import rules as rl
from gui.route_audit import take_over as to
from tests.test_route_audit_rules import NOW, DAY, ax, row

CONNECT = {'owner': 'connect', 'action': 'connect_draft', 'args': {'target': 'MD2ABC', 'port': 1, 'via': ['MD3DIG']},
           'undo_hint_key': 'ra_s_ax_undo'}
LOCK = {'owner': 'routing', 'action': 'lock_draft', 'args': {'dest': 'MD5NOD', 'nbr': 'MD6NBR'},
        'undo_hint_key': 'ra_s_nr_undo'}


class TestRules(unittest.TestCase):
    def test_a1_direct_draft_with_port_id(self):
        found = rl.rule_a1(ax(row('MD1AAA', port='1 AXIP', heard=NOW - DAY),
                              row('MD1AAA', ('MD2DIG',), port='1 AXIP', connects=4, ok=3, last=NOW - 2 * DAY)),
                           NOW, None)
        self.assertEqual(found[0].apply['args'], {'target': 'MD1AAA', 'port': 1, 'via': []})

    def test_a2_the_better_way(self):
        found = rl.rule_a2(ax(row('MD1AAA', ('MD2DIG',), port='3 VHF', connects=10, ok=2),
                              row('MD1AAA', ('MD3DIG', 'MD4DIG'), port='3 VHF', connects=4, ok=4)), NOW, None)
        self.assertEqual(found[0].apply['args'], {'target': 'MD1AAA', 'port': 3, 'via': ['MD3DIG', 'MD4DIG']})
        found = rl.rule_a2(ax(row('MD1AAA', ('MD2DIG',), connects=10, ok=2),
                              row('MD1AAA', (), connects=4, ok=4)), NOW, None)
        self.assertEqual(found[0].apply['args']['via'], [])                 # the better way is direct ('-')

    def test_n1_and_n3_lock_drafts(self):
        n1 = rl.rule_n1({'netrom': {'facts': {'best_changes_24h': {'MD1NOD': 9}}}}, NOW, None)
        self.assertEqual(n1[0].apply['args'], {'dest': 'MD1NOD', 'nbr': ''})
        check = {'MD1NOD|MD5NBR': {'state': 'dead', 'since': NOW - 30 * 3600, 'blocked': False}}
        n3 = rl.rule_n3({'netrom': {'facts': {'check': check}}}, NOW, None)
        self.assertEqual((n3[0].apply['owner'], n3[0].apply['args']), ('routing', {'dest': 'MD1NOD', 'nbr': 'MD5NBR'}))

    def test_high_risk_and_hint_rules_stay_without(self):
        a3 = rl.rule_a3(ax(row('MD1AAA', ('MD2DIG',), connects=3), last_heard={'MD2DIG': NOW - 40 * DAY}), NOW, None)
        self.assertTrue(a3)
        self.assertIsNone(a3[0].apply)


class TestTakeOverModel(unittest.TestCase):
    def sug(self, apply, target=()):
        return SimpleNamespace(apply=apply, target=target, risk='low')

    def test_roles_and_local_only(self):
        con, lock = to.apply_of(self.sug(CONNECT)), to.apply_of(self.sug(LOCK))
        self.assertEqual(to.state(con, 'operator', False), (True, ''))
        self.assertEqual(to.state(con, 'admin', True), (True, ''))          # connect: remote as before
        self.assertEqual(to.state(con, 'viewer', False), (False, 'ra_s_take_operator'))
        self.assertEqual(to.state(lock, 'admin', False), (True, ''))
        self.assertEqual(to.state(lock, 'operator', False), (False, 'ra_s_take_admin'))
        self.assertEqual(to.state(lock, 'admin', True), (False, 'ra_s_take_local'))
        self.assertEqual(to.state(None, 'admin', False), (False, 'ra_s_take_none'))

    def test_foreign_or_broken_apply_is_none(self):
        for apply in ({'owner': 'userdb', 'args': {}}, {'owner': 'connect'}, {'owner': 'routing', 'args': 'x'}, 'x'):
            self.assertIsNone(to.apply_of(self.sug(apply)), apply)
        self.assertEqual(to.state(to.apply_of(self.sug(dict(CONNECT, args={'target': ''}))), 'admin', False),
                         (False, 'ra_s_take_none'))

    def test_frozen_apply_from_the_remote_gui(self):
        from core.ui_port.plain import freeze
        got = to.apply_of(self.sug(freeze(CONNECT)))
        self.assertEqual(got, CONNECT)
        self.assertIsInstance(got['args']['via'], list)

    def test_texts_of_the_draft(self):
        self.assertEqual(to.connect_text(CONNECT['args']), 'MD2ABC MD3DIG')
        self.assertEqual(to.connect_text({'target': 'md2abc', 'via': ['-']}), 'MD2ABC')
        self.assertEqual(to.connect_port(CONNECT['args']), 1)
        self.assertEqual(to.connect_port({'port': None}), -1)
        self.assertEqual(to.connect_port({'port': True}), -1)
        self.assertEqual(to.routing_select(LOCK['args']), 'MD5NOD|MD6NBR')
        self.assertEqual(to.routing_select({'dest': 'MD5NOD', 'nbr': ''}), 'MD5NOD')

    def test_jumps(self):
        self.assertEqual(to.jump_of(self.sug(None, ('mh', 'MD2DIG'))), ('mh', 'MD2DIG'))
        self.assertIsNone(to.jump_of(self.sug(None, ('route_audit', 'x'))))
        self.assertIsNone(to.jump_of(self.sug(None, ())))


def make_sug(sid, rule, risk, apply, target=()):
    from core.route_audit.rules import Suggestion
    return Suggestion(sid, 'ax25', rule, 'ra_s_a3', {'digi': 'MD2DIG'}, 'ra_s_a3_reason',
                      {'digi': 'MD2DIG', 'days': 3, 'n': 1}, 'ra_s_a3_benefit', risk, target=target,
                      basis=(rule, sid), apply=apply)


class WindowTest(unittest.TestCase):
    def setUp(self):
        from core.statistics.hub import StatisticsHub
        from tests.test_route_audit import FakeMH, provider
        from tests.test_route_audit_window import facade_calls
        from tests.stats_facade_fake import stats_facade
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.hub = StatisticsHub(None, factories=())
        self.hub.register(provider(FakeMH()))
        self.client = stats_facade(SimpleNamespace(get_statistics=lambda: self.hub))
        self.client.role = 'admin'
        self.routing_win = SimpleNamespace(status=[], set_status=lambda text, tag='': self.routing_win.status.append(text))
        self.manager = mock.Mock()
        self.manager.routingTab_win = self.routing_win
        self.root_win = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager,
                                        get_ui_client=lambda: self.client, ui_client=self.client)
        self.dialog = mock.patch('gui.netmap.open.connect_dialog', return_value=True)
        self.dialog_mock = self.dialog.start()
        self.addCleanup(self.dialog.stop)
        self.remote = mock.patch('gui.route_audit.window.ui_access.remote', return_value=False)
        self.remote_mock = self.remote.start()
        self.addCleanup(self.remote.stop)
        from gui.route_audit.window import RouteAuditWindow
        self.win = RouteAuditWindow(self.root_win)
        sugs = [make_sug('A2|ax25|MD2ABC|1|MD9DIG', 'A2', 'low', CONNECT, ('connect', 'MD2ABC')),
                make_sug('N3|netrom|MD5NOD|MD6NBR', 'N3', 'medium', LOCK, ('routing', 'MD5NOD')),
                make_sug('N1|netrom|MD7NOD', 'N1', 'medium', dict(LOCK, args={'dest': 'MD7NOD', 'nbr': ''})),
                make_sug('A3|ax25|MD2DIG', 'A3', 'low', None, ('mh', 'MD2DIG')),
                make_sug('X|ax25|MD2ABC', 'A2', 'high', CONNECT)]

        class Engine:
            def suggestions(self, force=False, with_hidden=False, with_resolved=False):
                return {'time': 0.0, 'open': list(sugs), 'hidden': [], 'counts': {}}
        self.hub.route_audit = Engine()
        facade_calls(self, self.hub)
        self.hub.run_job = lambda kind, pid, args, orig=self.hub.run_job: (
            self.hub.route_audit.suggestions() if kind == 'suggestions' else orig(kind, pid, args))
        self.win._nav.selection_set('suggestions')
        self.root.update()
        self.assertTrue(self.pump(lambda: len(self.win._sug_tree.tree.get_children()) == 5))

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

    def iid_of(self, sid):
        return next(str(i) for i, (sug, _h) in enumerate(self.win._sug_rows) if sug.id == sid)

    def choose(self, sid):
        self.win._sug_tree.tree.selection_set(self.iid_of(sid))
        self.root.update()

    def state(self):
        return str(self.win._take_btn.cget('state'))

    def tr(self, key):
        return self.win._getTabStr(key)

    def test_connect_draft_opens_the_dialog_prefilled(self):
        self.client.role = 'operator'
        self.choose('A2|ax25|MD2ABC|1|MD9DIG')
        self.assertEqual(self.state(), 'normal')
        self.assertEqual(self.win._take_hint.cget('text'), self.tr('ra_s_ax_undo'))
        self.win._take_btn.invoke()
        self.dialog_mock.assert_called_once_with(self.root_win, 'MD2ABC MD3DIG', 1)

    def test_connect_draft_greyed_for_a_viewer(self):
        self.client.role = 'viewer'
        self.choose('A2|ax25|MD2ABC|1|MD9DIG')
        self.assertEqual(self.state(), 'disabled')
        self.assertEqual(self.win._take_why, self.tr('ra_s_take_operator'))

    def test_lock_draft_opens_routing_check_with_the_way(self):
        self.choose('N3|netrom|MD5NOD|MD6NBR')
        self.assertEqual(self.state(), 'normal')
        self.assertEqual(self.win._take_hint.cget('text'), self.tr('ra_s_nr_undo'))
        self.win._take()
        self.manager.open_RoutingTab_win.assert_called_once_with('network', 'check', select='MD5NOD|MD6NBR')
        self.assertEqual(len(self.routing_win.status), 1)
        self.assertIn('MD6NBR', self.routing_win.status[0])
        self.assertIn(self.tr('rt_btn_block'), self.routing_win.status[0])
        self.client_calls = [c for c in getattr(self.client, 'calls', []) if 'check_block' in str(c)]
        self.assertEqual(self.client_calls, [])                 # nothing locked by the audit

    def test_n1_without_neighbour_asks_to_choose(self):
        self.choose('N1|netrom|MD7NOD')
        self.win._take()
        self.manager.open_RoutingTab_win.assert_called_once_with('network', 'check', select='MD7NOD')
        self.assertEqual(self.routing_win.status, [self.tr('ra_s_nr_draft_dest').format(
            dest='MD7NOD', nbr='', btn=self.tr('rt_btn_block'))])

    def test_lock_draft_not_for_operator_nor_remote(self):
        self.client.role = 'operator'
        self.choose('N3|netrom|MD5NOD|MD6NBR')
        self.assertEqual((self.state(), self.win._take_why), ('disabled', self.tr('ra_s_take_admin')))
        self.client.role = 'admin'
        self.remote_mock.return_value = True
        self.win._update_take(self.win._chosen_suggestion()[0])
        self.assertEqual((self.state(), self.win._take_why), ('disabled', self.tr('ra_s_take_local')))
        self.win._take()
        self.manager.open_RoutingTab_win.assert_not_called()

    def test_row_menu_entries(self):
        ok = self.win._row_take_ok
        self.assertTrue(ok(self.iid_of('A2|ax25|MD2ABC|1|MD9DIG')))
        self.assertTrue(ok(self.iid_of('N3|netrom|MD5NOD|MD6NBR')))
        self.assertFalse(ok(self.iid_of('A3|ax25|MD2DIG')))               # no draft
        self.assertFalse(ok(self.iid_of('X|ax25|MD2ABC')))                # high risk: never "take over"
        self.assertFalse(self.win._row_jump_ok(self.iid_of('N1|netrom|MD7NOD')))
        self.assertTrue(self.win._row_jump_ok(self.iid_of('A3|ax25|MD2DIG')))

    def test_menu_take_acts_on_its_row(self):
        iid = self.iid_of('A2|ax25|MD2ABC|1|MD9DIG')
        self.win._sug_tree._act_on(iid, self.win._take_row)
        self.dialog_mock.assert_called_once_with(self.root_win, 'MD2ABC MD3DIG', 1)

    def test_owner_window_and_copy_reason(self):
        self.win._owner_row(self.iid_of('A3|ax25|MD2DIG'))
        self.manager.open_MH_win.assert_called_once_with()
        self.win._owner_row(self.iid_of('N3|netrom|MD5NOD|MD6NBR'))
        self.manager.open_RoutingTab_win.assert_called_once_with('network', 'check', select='MD5NOD')
        self.win._copy_reason_row(self.iid_of('A3|ax25|MD2DIG'))
        self.assertEqual(self.root.clipboard_get(), self.win._sug_text('ra_s_a3_reason',
                                                                      {'digi': 'MD2DIG', 'days': 3, 'n': 1}))

    def test_menu_has_the_plan_entries(self):
        from cfg.string_tab_stat import STR_TABLE_STAT
        for key in ('rm_ra_take', 'rm_ra_owner', 'rm_ra_hide', 'rm_ra_copy_reason', 'ra_s_take_operator',
                    'ra_s_take_local', 'ra_s_take_failed', 'ra_s_ax_undo', 'ra_s_nr_undo', 'ra_s_nr_draft',
                    'ra_s_nr_draft_dest'):
            texts = STR_TABLE_STAT[key]
            self.assertEqual(len(texts), 11, key)
            self.assertEqual(len(set(texts)), 11, key)


class CheckTabSelectTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        from gui.routing.tab_check import CheckTab
        from fnc.str_fnc import get_strTab
        window = mock.Mock()
        window._getTabStr = lambda key: get_strTab(key, 1)
        window.getTabStr = window._getTabStr
        try:
            self.tab = CheckTab(self.root, window)
        except Exception as ex:          # noqa: BLE001
            self.root.destroy()
            raise ex
        self.tab.pack()
        self.tab.pairs.set_rows([('MD5NOD|MD6NBR', ('MD5NOD', 'MD6NBR', 'dead', '', 3, '1 d', '-', ''), ()),
                                 ('MD5NOD|MD8NBR', ('MD5NOD', 'MD8NBR', 'ok', '', '', '', '-', ''), ()),
                                 ('MD7NOD|MD6NBR', ('MD7NOD', 'MD6NBR', 'suspect', '', 1, '', '-', ''), ())])
        self.root.update()

    def tearDown(self):
        if hasattr(self, 'tab'):
            self.root.destroy()

    def test_the_way_chosen_lock_focused_nothing_sent(self):
        self.assertTrue(self.tab.select_item('MD5NOD|MD6NBR'))
        self.assertEqual(self.tab.pairs.tree.selection(), ('MD5NOD|MD6NBR',))
        self.assertNotIn('disabled', self.tab._btn_block.state())     # "Block way" ready, not pressed
        self.tab._win.command.assert_not_called()

    def test_destination_alone_and_unknown(self):
        self.assertTrue(self.tab.select_item('MD7NOD'))
        self.assertEqual(self.tab.pairs.tree.selection(), ('MD7NOD|MD6NBR',))
        self.assertFalse(self.tab.select_item('MD9NOD|MD6NBR'))


if __name__ == '__main__':
    unittest.main()
