"""
Security window (DEV-Security S5): Tk-free model (gui/security/model.py), string table and –
with a display (xvfb-run) – the window itself: tabs fill, a ban from the form, close/gc.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import shutil
import tempfile
import time
import unittest

from core.security.admin import SecurityAdmin
from core.security.api import SecurityAPI
from core.security.config import getNew_security_cfg
from core.security.engine import SecurityEngine
from gui.security import model
import core.security.security_ui_window  # noqa: F401,E402  (registers security.window, security.cfg ...)
from tests.display_ok import display_ok

S = (lambda key: key)                   # string table stand-in: key stays visible
NOW = 1_800_000_000.0                   # fixed clock (full hour + some minutes below)


class Clock:
    def __init__(self, ts):
        self.ts = ts

    def __call__(self):
        return self.ts


WAIT_MAX = 60.0            # wall clock limit of TestWindow.wait (only a hanging test reaches it)
WAIT_STEP = 0.02           # simulated seconds per wait round


def window_now() -> float:
    """ Frozen clock of the window tests: now, but at least 10 min away from the next full hour (the engine
        keeps hour buckets; a test that ran across a full hour saw two of them - the flaky R39 run). """
    now = time.time()
    to_hour = 3600 - now % 3600
    return now - 1200 if to_hour < 600 else now


def make_engine(path, clock, calls=None):
    calls = {} if calls is None else calls
    eng = SecurityEngine(getNew_security_cfg(), path, call_cfg_get=lambda: calls,
                         call_cfg_set=lambda c: (calls.clear(), calls.update(c)), port_ids=lambda: [0, 1],
                         clock=clock)
    eng.protect.replace([])
    eng._running = True
    holder = {'cfg': getNew_security_cfg()}
    admin = SecurityAdmin(eng, cfg_get=lambda: holder['cfg'], cfg_set=lambda c: holder.update(cfg=c))
    return eng, SecurityAPI(eng, admin)


class TestModel(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_sec_gui_')
        self.clock = Clock(NOW - 3 * 3600)
        self.eng, self.sec = make_engine(self.dir, self.clock)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def run_to(self, ts):
        while self.clock.ts + 60 <= ts:
            self.clock.ts += 60
            self.eng.pump()
            self.eng.tick()
        self.clock.ts = ts
        self.eng.pump()
        self.eng.tick()
        return self.eng.publish_snapshot()

    def test_state_sentence(self):
        snap = self.run_to(NOW)
        text, state = model.state_sentence(snap, NOW, S)
        self.assertEqual(state, 'ok')
        self.assertTrue(text.startswith('sec_state_on sec_state_calm'))
        for _ in range(model.BUSY_EVENTS_HOUR + 1):
            self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        snap = self.run_to(NOW + 1)
        self.assertEqual(model.state_sentence(snap, NOW + 1, S)[1], 'busy')
        self.assertEqual(model.state_sentence({}, NOW, S), ('sec_state_down', 'down'))
        snap['status'] = dict(snap['status'], enabled=False)
        self.assertEqual(model.state_sentence(snap, NOW, S)[1], 'off')

    def test_strip_hours_groups_and_current_hour(self):
        self.run_to(NOW - 2 * 3600 + 30)
        self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        self.eng.report('telnet', '203.0.113.9', 'login_fail', 1)
        self.run_to(NOW - 2 * 3600 + 90)
        self.eng.allow_tx('axip', '203.0.113.9')            # not banned: no knock
        self.sec.ban('203.0.113.9', 600)
        self.eng.allow('axip', '203.0.113.9')               # banned: knock
        snap = self.run_to(NOW)
        hours = model.strip_hours(snap, NOW)
        self.assertEqual(len(hours), 24)
        self.assertTrue(hours[-1]['current'])
        self.assertFalse(any(h['current'] for h in hours[:-1]))
        two_ago = hours[-3]
        self.assertEqual(two_ago['groups']['garbage'], 1)
        self.assertEqual(two_ago['groups']['login'], 1)
        self.assertEqual(two_ago['groups']['knock'], 1)
        self.assertEqual(two_ago['bans'], 1)
        tip = model.strip_tooltip(two_ago, S)
        self.assertIn('sec_group_garbage: 1', tip)
        self.assertIn('◆', tip)
        self.assertEqual(model.strip_tooltip(hours[0], S).split('\n')[1], 'sec_strip_quiet')

    def test_ban_rows_and_detail(self):
        self.eng.report('tnc_emu', '198.51.100.7', 'protocol_probe', 3, probe='http')
        snap = self.run_to(self.clock.ts + 1)
        self.sec.ban('203.0.113.0/24', 0, reason='scanner net')
        snap = self.run_to(self.clock.ts + 1)
        rows = {iid: (values, tags) for iid, values, tags in model.ban_rows(snap['bans'], self.clock.ts, S)}
        self.assertEqual(set(rows), {'198.51.100.7', '203.0.113.0/24'})
        self.assertEqual(rows['203.0.113.0/24'][0][1], 'sec_permanent')
        self.assertEqual(rows['203.0.113.0/24'][1], ('login',))
        self.assertEqual(rows['198.51.100.7'][0][3], 'sec_ban_auto')
        auto = next(b for b in snap['bans'] if b['key'] == '198.51.100.7')
        lines = [t for t, _tag in model.ban_detail(auto, self.clock.ts, S)]
        self.assertEqual(lines[0], '198.51.100.7')
        self.assertIn('sec_detail_evidence', lines)
        self.assertEqual(model.ban_detail(None, s=S), [('sec_select_ban', '')])

    def test_parse_duration(self):
        self.assertIsNone(model.parse_duration(''))
        self.assertEqual(model.parse_duration('P'), 0)
        self.assertEqual(model.parse_duration('30'), 1800)
        self.assertEqual(model.parse_duration('2h'), 7200)
        self.assertEqual(model.parse_duration(' 7 d'), 7 * 86400)
        for bad in ('x', '-5', '0m', '1y'):
            with self.assertRaises(ValueError, msg=bad):
                model.parse_duration(bad)

    def test_event_rows_filter_and_stable_ids(self):
        self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        self.eng.report('pipe', '198.51.100.7', 'protocol_probe', 5, probe='ssh')
        self.eng.report('sys_login', '', 'login_fail', 1, call='XX9ZZZ')
        snap = self.run_to(self.clock.ts + 1)
        rows = model.event_rows(snap['events'], self.clock.ts, S)
        self.assertEqual([r[1][1] for r in rows], ['sys_login', 'pipe', 'axip'])     # newest first
        self.assertEqual(rows[0][1][3], '–')                                         # no IP
        self.assertEqual(rows[1][1][6], 'ssh')
        self.assertEqual(len(model.event_rows(snap['events'], s=S, service='axip')), 1)
        self.assertEqual(len(model.event_rows(snap['events'], s=S, group='probe')), 1)
        self.assertEqual(len(model.event_rows(snap['events'], s=S, text='xx9z')), 1)
        self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        snap2 = self.run_to(self.clock.ts + 1)
        ids2 = {r[0] for r in model.event_rows(snap2['events'], s=S)}
        self.assertTrue({r[0] for r in rows} <= ids2)                                # no flicker
        self.assertEqual(len(model.event_rows(snap2['events'], s=S, limit=2)), 2)

    def test_hour_buckets_days_and_dedup(self):
        hours = [{'t': NOW - 3600 * k - NOW % 3600, 'events': {'axip:crc_error': 2, 'tnc_emu:tcp_connect': 1},
                  'bans': 1, 'alerts': 0} for k in range(72)]
        buckets = model.hour_buckets(hours + hours[:5], NOW - 3 * 86400, NOW, 86400)
        self.assertIn(len(buckets), (4, 5))
        self.assertEqual(sum(b['groups']['garbage'] for b in buckets), 144)          # duplicates ignored
        self.assertEqual(sum(b['connects'] for b in buckets), 72)
        self.assertEqual(sum(b['bans'] for b in buckets), 72)

    def test_merge_cfg_keeps_changes_made_elsewhere(self):
        base = getNew_security_cfg()
        edited = getNew_security_cfg()
        edited['ban_base_min'] = 30
        edited['rules']['login_fail']['mode'] = 'ban'
        current = getNew_security_cfg()
        current['retention_days'] = 90                        # changed by the CLI meanwhile
        current['rules']['flood']['pps'] = 99
        merged, over = model.merge_cfg(base, edited, current)
        self.assertEqual(merged['ban_base_min'], 30)
        self.assertEqual(merged['rules']['login_fail']['mode'], 'ban')
        self.assertEqual(merged['retention_days'], 90)
        self.assertEqual(merged['rules']['flood']['pps'], 99)
        self.assertEqual(over, [])
        current['ban_base_min'] = 45                          # both changed: the window wins, reported
        merged, over = model.merge_cfg(base, edited, current)
        self.assertEqual((merged['ban_base_min'], over), (30, ['ban_base_min']))

    def test_protect_rows_normalise_host_nets(self):
        cfg = {'protect': [{'net': '192.0.2.10/32', 'note': 'partner'}]}
        snap = {'protect': [{'net': '127.0.0.0/8', 'note': 'localhost'}, {'net': '192.0.2.10', 'note': 'partner'}]}
        rows = model.protect_rows(snap, cfg, S)
        self.assertEqual(rows[0][0], '192.0.2.10/32')
        self.assertEqual(rows[0][1][1], 'sec_protect_manual')
        self.assertEqual(rows[1][1][1:], ('sec_protect_auto', 'sec_protect_localhost'))

    def test_traffic_series_without_running_minute(self):
        self.eng.register_service('axip', 'udp', 1, ('0.0.0.0', 10093))
        for _ in range(3):
            self.eng.count('axip', '192.0.2.10', rx=600, tx=60, port_id=1)
            self.run_to(self.clock.ts + 60)
        self.eng.count('axip', '192.0.2.10', rx=99999, port_id=1)          # running minute
        snap = self.run_to(self.clock.ts + 1)
        series = model.minute_series(snap)
        self.assertEqual(len(series), 60)
        self.assertNotIn(99999, [rx for rx, _tx in series])
        self.assertIn((600, 60), series)
        self.assertEqual(model.minute_series(snap, ('pipe', 5)), [(0, 0)] * 60)
        rows = model.traffic_rows(snap, S)
        self.assertEqual(rows[0][0], 'axip|1')
        self.assertEqual(rows[0][1][2], 'UDP')

    def test_calls(self):
        self.sec.block_call('XX9ZZZ', 2, [1], None, 'flood')
        self.eng.report('ax25', '203.0.113.45', 'call_blocked', 1, call='XX9ZZZ', action='reject')
        snap = self.run_to(self.clock.ts + 1)
        rows = model.call_rows(snap['calls'], self.clock.ts, S)
        self.assertEqual(rows[0][0], '1|XX9ZZZ')
        self.assertEqual(rows[0][2], ('login',))
        lines = [t for t, _ in model.call_detail(snap['calls'][0], self.clock.ts, S, bans=[])]
        self.assertIn('sec_call_sentence_2', lines)

    def test_load_stats(self):
        self.eng.store.start()
        self.eng.report('tnc_emu', '198.51.100.7', 'protocol_probe', 3, probe='http')
        snap = self.run_to(self.clock.ts + 120)
        self.eng.store.stop()
        data = model.load_stats(self.sec, '7d', snap['hours'], now=self.clock.ts)
        self.assertEqual(data['size'], 6 * 3600)
        self.assertEqual(data['bans'], 1)
        self.assertEqual(data['top_ips'], [('198.51.100.7', 1)])
        self.assertEqual(data['events'], 1)


class TestStringTable(unittest.TestCase):
    def test_complete_rows_and_placeholders(self):
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_security import STR_TABLE_SECURITY, _DE_EN
        for key, row in STR_TABLE_SECURITY.items():
            self.assertEqual(len(row), 11, key)
            self.assertIs(STR_TABLE[key], row)
            count = row[1].count('{}')
            for text in row:
                self.assertEqual(text.count('{}'), count, (key, text))

    def test_every_kind_rule_and_group_has_a_text(self):
        from cfg.string_tab_security import _DE_EN
        from core.security.rules import EVENT_KINDS, RULE_DEFS, MODES
        for kind in EVENT_KINDS:
            self.assertIn(f'sec_kind_{kind}', _DE_EN)
        for rule in RULE_DEFS:
            self.assertIn(f'sec_rule_{rule}', _DE_EN)
            self.assertIn(f'sec_rule_help_{rule}', _DE_EN)
        for mode in MODES:
            self.assertIn(f'sec_mode_{mode}', _DE_EN)
        for group in model.GROUP_IDS + ('other',):
            self.assertIn(f'sec_group_{group}', _DE_EN)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestWindow(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        self.tk = tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.dir = tempfile.mkdtemp(prefix='popt_sec_win_')
        self.clock = Clock(window_now())            # frozen: no hour change and no load effect inside a test
        self.eng, self.sec = make_engine(self.dir, self.clock)
        self.eng.report('axip', '203.0.113.9', 'crc_error', 1)
        self.eng.pump()
        self.eng.tick()
        self.eng.publish_snapshot()

        class TM:
            security_win = None

        test = self
        # R63: the window reads over the facade - a real LocalClient of a fake core whose security system is the
        # test's (frozen snapshots, slow jobs in the job thread, job_done to the window's subscription)
        from core.ui_port import LocalClient
        from tests.test_ui_port_s2_facade import fake_core, tasker_round
        from core.ui_port import areas
        # PoPTCore loads every area module at its start; a single test run has to load the window's own (R63 C)
        self.assertEqual(areas.load(['core.security.security_ui_window', 'core.security.security_ui_cmd']).get(
            'core.security.security_ui_cmd', ''), '')
        self.core = fake_core()
        self.core.get_security = lambda: self.sec
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self._tasker_round = tasker_round
        tasker_round(self.core)
        client = LocalClient(self.core)
        self.addCleanup(client.close)

        class Root:
            main_win = self.root
            toplevel_manager = TM()
            gc = []
            ui_client = client

            def add_win_gc(self, win):
                self.gc.append(win)

        self.groot = Root()
        from gui.security.security_window import SecurityWindow
        self.win = SecurityWindow(self.groot)
        test.assertIs(self.groot.toplevel_manager.security_win, self.win)

    def tearDown(self):
        try:
            self.win.close()
            self.wait(lambda: self.win.is_destroyed)
            self.root.destroy()
        except self.tk.TclError:
            pass
        shutil.rmtree(self.dir, ignore_errors=True)

    def wait(self, cond, sec=WAIT_MAX):
        """ Runs the engine and the window until cond() holds. The engine clock moves WAIT_STEP per round
            (simulated time, never across an hour); sec is only the wall-clock limit for a broken test - a
            loaded test machine just takes more rounds. """
        end = time.monotonic() + sec
        while time.monotonic() < end:
            self.clock.ts += WAIT_STEP
            self.eng.pump()
            self.eng.tick()
            self.eng.publish_snapshot()
            self._tasker_round(self.core)
            self.win.refresh()
            self.win.tasker()
            self.root.update()
            if cond():
                return True
            time.sleep(0.02)
        return False

    def test_open_events_filters_service(self):
        self.win.show('overview')
        self.win.open_events('axip')
        tab = self.win.tabs['events']
        self.assertIs(self.win.visible_tab(), tab)
        self.assertEqual(tab._service.get(), 'axip')
        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children()) >= 1))
        self.win.open_events('')
        self.assertEqual(tab._service.get(), '')

    def test_tab_order(self):
        from gui.security.security_window import TAB_ORDER
        self.assertEqual(TAB_ORDER[:2], ('overview', 'schema'))
        keys = list(self.win.tabs)
        self.assertEqual(keys, [k for k in TAB_ORDER if k in keys])
        self.assertEqual(len(keys), len(TAB_ORDER) - (0 if 'schema' in keys else 1))

    def test_schema_tab_left_out_if_frame_fails(self):
        from unittest import mock
        from gui.security import security_window
        with mock.patch('gui.schema.frame.SystemSchemaFrame', side_effect=TypeError('old signature')):
            self.assertIsNone(security_window._schema_tab(self.win._book, self.win))

    def test_schema_tab_after_overview(self):
        from unittest import mock
        from tkinter import ttk
        seen = {}

        class FakeSchema(ttk.Frame):
            def __init__(self, master, gui_root, theme=None, win=None):
                super().__init__(master)
                seen.update(gui_root=gui_root, theme=theme, win=win, snaps=0)

            def update_snapshot(self, _snap):
                seen['snaps'] += 1

        self.win.close()
        self.wait(lambda: self.win.is_destroyed)
        self.groot.toplevel_manager.security_win = None
        from gui.security.security_window import SecurityWindow
        with mock.patch('gui.schema.frame.SystemSchemaFrame', FakeSchema):
            self.win = SecurityWindow(self.groot)
        self.assertIsInstance(self.win.tabs['schema'], FakeSchema)
        self.assertEqual(list(self.win.tabs)[:2], ['overview', 'schema'])
        self.assertEqual(self.win._book.tab(1, 'text'), model.tr('sec_tab_schema'))
        self.assertEqual((seen['gui_root'], seen['theme'], seen['win']), (self.groot, 'window', self.win))
        self.win.show('schema')
        self.assertTrue(self.wait(lambda: seen['snaps'] >= 1))
        self.win.open_events('axip')
        self.assertIs(self.win.visible_tab(), self.win.tabs['events'])

    def test_every_tab_fills(self):
        for key in ('overview', 'notices', 'bans', 'calls', 'events', 'stats', 'traffic', 'audit', 'rules'):
            self.win.show(key)
            self.assertTrue(self.wait(lambda: self.win.visible_tab() is self.win.tabs[key]), key)
        self.win.show('events')
        tab = self.win.tabs['events']
        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children()) == 1))

    def test_c2_notice_tab_acknowledge_and_cause(self):
        nid = self.sec.notice('bbs', 'login_fail', text='3 failed logins of MD1ABC', ref='call:MD1ABC')
        self.win.show('notices')
        tab = self.win.tabs['notices']
        self.assertTrue(self.wait(lambda: tab._tree.tree.exists(str(nid))))

        def title_count():
            # the translated title, not the English word: an earlier test of a large run may leave another
            # language active (then the title never ended with 'Notices' once the count was 0)
            open_n = self.eng.notices.count('open')
            want = model.tr('sec_tab_notices') + (f' ({open_n})' if open_n else '')
            return self.win._book.tab(tab, 'text') == want

        self.assertTrue(self.wait(title_count))
        before = self.eng.notices.count('open')
        tab._tree.tree.selection_set(str(nid))
        tab._set('seen')
        self.assertTrue(self.wait(lambda: self.eng.notices.get(nid)['state'] == 'seen'))
        self.assertEqual(self.eng.notices.count('open'), before - 1)
        self.assertTrue(self.wait(title_count))
        tab._tree.tree.selection_set(str(nid))
        tab._cause()
        self.assertIs(self.win.visible_tab(), self.win.tabs['calls'])

    def test_c1_gui_changes_in_the_audit_tab(self):
        bans = self.win.tabs['bans']
        self.win.show('bans', target='198.51.100.79', reason='scan')
        bans._duration.set('30m')
        bans._ban()
        self.assertTrue(self.wait(lambda: self.sec.is_banned('198.51.100.79')))
        self.win.show('audit')
        tab = self.win.tabs['audit']
        self.assertTrue(self.wait(lambda: len(tab._tree.tree.get_children()) >= 1))
        row = tab._tree.tree.item(tab._tree.tree.get_children()[0], 'values')
        self.assertEqual(row[1:3], ('gui', 'sec_ban'))
        self.assertIn('198.51.100.79', row[5])
        tab._search.set('nothing-like-this')
        self.assertEqual(tab._tree.tree.get_children(), ())

    def test_ban_from_form_and_unban(self):
        tab = self.win.tabs['bans']
        self.win.show('bans', target='198.51.100.77', reason='test')
        tab._duration.set('30m')
        tab._ban()
        self.assertTrue(self.wait(lambda: tab._tree.tree.exists('198.51.100.77')))
        self.assertTrue(self.sec.is_banned('198.51.100.77'))
        self.assertTrue(self.wait(lambda: tab._tree.selected() == '198.51.100.77'))
        tab._unban()
        self.assertTrue(self.wait(lambda: not tab._tree.tree.exists('198.51.100.77')))

    def test_r3_pending_select_waits_for_row(self):
        """ Round 3 (flaky test): the row of a ban may come with a later snapshot; the window keeps
            the pending selection instead of dropping it at the first miss. """
        tab = self.win.tabs['bans']
        self.win.show('bans', select='198.51.100.78')
        self.wait(lambda: False, 0.3)                      # several tasker rounds without the row
        self.assertEqual(tab.pending_select, '198.51.100.78')
        self.sec.ban('198.51.100.78', 30, reason='test')
        self.assertTrue(self.wait(lambda: tab._tree.selected() == '198.51.100.78'))
        self.assertEqual(tab.pending_select, '')

    def test_protected_ban_needs_typed_confirmation(self):
        from gui.security import tab_lists
        self.eng.protect.replace([{'net': '192.0.2.0/24', 'note': 'lan'}])
        tab = self.win.tabs['bans']
        answers = ['wrong', '192.0.2.5']
        orig = tab_lists.ask_string
        tab_lists.ask_string = lambda *a, **k: answers.pop(0)
        try:
            for expect in (False, True):
                self.win.show('bans', target='192.0.2.5')
                tab._ban()
                self.wait(lambda: not self.win.link.pending('security.ban') and self.sec.is_banned('192.0.2.5') == expect, 2)
                self.assertEqual(self.sec.is_banned('192.0.2.5'), expect)
        finally:
            tab_lists.ask_string = orig

    def test_rules_save(self):
        self.win.show('rules')
        tab = self.win.tabs['rules']
        self.assertTrue(self.wait(lambda: tab._loaded))
        tab._general['ban_base_min'].set('25')
        tab._rules.tree.selection_set('login_fail')
        self.root.update()
        tab._rule_selected()
        tab._mode.set('ban')
        tab._apply_rule()
        tab._save()
        self.assertTrue(self.wait(lambda: self.sec.admin.get_cfg()['ban_base_min'] == 25))
        self.assertEqual(self.sec.admin.get_cfg()['rules']['login_fail']['mode'], 'ban')
        self.assertEqual(self.eng.rules['login_fail'].mode, 'ban')

    def test_close_hands_window_to_gc(self):
        self.win.close()
        self.assertTrue(self.wait(lambda: self.win.is_destroyed))
        self.assertIn(self.win, self.groot.gc)
        self.assertIsNone(self.groot.toplevel_manager.security_win)
        self.assertFalse(hasattr(self.win, 'runner'))         # R63 C: no thread of its own
        self.assertFalse(hasattr(self.win, 'sec'))            # and no reference to the security system


if __name__ == '__main__':
    unittest.main()
