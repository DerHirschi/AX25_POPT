"""NETMAP-LEER (R73, user: no data of the core must never fail to reach the GUI; push blocker): a slow query
without answer - a timeout (the local wait of query_async), a refusal, a lost connection, done(ok False) - is
'unknown'. It is asked again with a growing wait (gui/guiMain/ask_again.py), never 'off', 'empty' or 'not there'
for good; only a real answer ends that.

  * AskAgain / after_again: the wait 2, 4, 8, 16, 30, 30 s; one ask waiting at a time; a destroyed window asks
    nothing; a stand-in whose after() runs at once does not recurse without end
  * the inventory: every file of gui/ that asks the core without waiting is listed here with how it gets the
    data after an ask without answer - a new one fails this test until it is looked at (the static check of
    'no done callback sets a state that stops the asks', per file; the windows below by behaviour)
  * per window (Tk-free, the objects by __new__ with stand-ins): without answer asked again after the wait, the
    answer then shows
Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import re
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import ask_again as aa

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..')
ASKS = re.compile(r'core_query_async\(|core_query_then\(|query_then\(|aprs_ui\.ask\(|query_async\(')

AGAIN = 'again'     # asks again over gui/guiMain/ask_again (NETMAP-LEER R73)
TICK = 'tick'       # a timer / tasker / refresh asks again anyway, the old value kept meanwhile
USER = 'user'       # one-shot user action or per selection: the error is shown, the next click / choice asks
WRAP = 'wrapper'    # a wrapper of ui_access: keeps no failure
OWN = 'own'         # an own retry of its own (with its own test)

# file -> (how, note). Looked at in R73 (two audits of every call site and their done callbacks).
INVENTORY = {
    'gui/aprs/aprs_ui.py': (WRAP, 'ask/query_async/call_then: show(None) without answer, nothing kept'),
    'gui/aprs/guiAPRS_Monitor/guiAPRSmon.py': (TICK, 'aprs.mon_text: the next batch goes out'),
    'gui/aprs/guiAPRS_Monitor/guiAPRSmon_DIGI_Tab.py': (AGAIN, 'aprs.digi_mon: the first fill (A15 R83)'),
    'gui/aprs/guiAPRS_Monitor/guiAPRSmon_IGate_Tab.py': (AGAIN, 'aprs.igates: the first fill (A15 R83)'),
    'gui/aprs/guiAPRS_Monitor/guiAPRSmon_ownIGate_Mon.py': (AGAIN, 'aprs.igate_mon: the first fill (A15 R83)'),
    'gui/aprs/guiAPRS_Settings/guiAPRS_Settings_AIS.py': (USER, 'aprs.filter_limited: asked on each input'),
    'gui/aprs/guiAPRS_Settings/guiAPRS_Settings_BlnTx.py': (AGAIN, 'aprs.bln_tx_list'),
    'gui/aprs/guiAPRS_Settings/guiAPRS_Settings_Server.py': (AGAIN, 'aprs.srv_status'),
    'gui/aprs/guiAPRS_wx_win.py': (USER, 'aprs.wx_export: one-shot, error box'),
    'gui/aprs/wx_stats_client.py': (OWN, 'its own ask_again of the statistics client'),
    'gui/automation/guiRemoteGpio.py': (TICK, 'facade rows asked on each refresh'),
    'gui/bbs_gui/bbs_async_snap.py': (TICK, 'asked on each round, the last answer kept'),
    'gui/bbs_gui/bbs_settings/bbs_link.py': (WRAP, 'query_then/when_done: a Request, nothing kept'),
    'gui/bbs_gui/bbs_settings/footer_group.py': (AGAIN, 'cfg.get pms_footer, bbs.footer_info'),
    'gui/bbs_gui/bbs_settings/guiBBS_AutoChanges.py': (AGAIN, 'bbs.netx_state (auto changes, R83 A6)'),
    'gui/bbs_gui/bbs_settings/guiBBS_General_Settings.py': (AGAIN, 'bbs.mid'),
    'gui/bbs_gui/bbs_settings/guiBBS_Netx.py': (AGAIN, 'bbs.netx_state (the partner\'s SID, KOORDINATION>BBS-265)'),
    'gui/bbs_gui/bbs_settings/guiBBS_MailAccess_Settings.py': (AGAIN, 'bbs.mailsrv_users'),
    'gui/bbs_gui/bbs_settings/guiBBS_Passive_Settings.py': (AGAIN, 'bbs.passive_stats'),
    'gui/bbs_gui/bbs_settings/guiBBS_Suggest.py': (AGAIN, 'bbs.suggestions'),
    'gui/bbs_gui/bbs_settings/import_line.py': (AGAIN, 'bbs.import_state'),
    'gui/bbs_gui/bbs_window/man_route_dlg.py': (USER, 'bbs.man_routes on open and after each set/delete (B39): no answer - said in the status line, the next action asks'),
    'gui/bbs_gui/bbs_window/window.py': (TICK, 'every tab asked again on each refresh (REFRESH_MS), PRIO 120'),
    'gui/bbs_gui/guiBBS_fwd_q.py': (TICK, 'the connect history asked on each refresh'),
    'gui/bbs_gui/guiBBS_fwd_start.py': (AGAIN, 'bbs.fwd_partners of the start dialog; fwd all: one-shot'),
    'gui/bbs_gui/guiBBS_newMSG.py': (AGAIN, 'bbs.compose_cfg, addressbook.list, userdb.prmail_all; footer'),
    'gui/boxmail/view.py': (TICK, 'boxmail.boxes/list on the tasker, read per selection'),
    'gui/cmdlog/window.py': (USER, 'cmdlog.page: error in the status line, Reload / Load older ask again '
                                   '(PRIO 184 rest c)'),
    'gui/converse_win/user_store.py': (AGAIN, 'converse.user_store: a read without answer asked again'),
    'gui/converse_win/window.py': (TICK, 'converse.trace each tick, win_state on each get()'),
    'gui/ft/guiFT_Manager.py': (TICK, 'ft.uploads every SLOW_EVERY_S'),
    'gui/guiMain/ask_again.py': (WRAP, 'the helper (named in its docstring)'),
    'gui/guiMain/chan_mine.py': (OWN, 'chan.mine: AskAgain on the tick, fail closed (test_gui_operator_qso_r74)'),
    'gui/guiMain/core_cfg_area.py': (AGAIN, 'cfg.get of the small dialogs (AreaDialog)'),
    'gui/guiMain/frames/guiMain_AlarmFrame.py': (TICK, 'sched.plan on the alarm frame refresh; routing.health in '
                                                       'the second tick (GUI-269), asked again after 10 s'),
    'gui/guiMain/frames/guiMain_ConnStatusFrame.py': (OWN, 'channel_detail (GUI-269): no answer - asked again '
                                                           'after 2 s (test_gui_mainwin_async_gui269)'),
    'gui/guiMain/frames/guiMain_DwMonitor.py': (TICK, 'remote GUI ext.instance (R80, gui/guiMain/dw_monitor_remote): '
                                                      'no answer - old state kept, asked again after STATE_S from the '
                                                      'same seq (test_dw_monitor_remote_p180)'),
    'gui/guiMain/frames/guiMain_TabbedSideFrame.py': (TICK, 'routing.status (Audit 122): the next tasker round '
                                                           'asks again, the view stays'),
    'gui/guiMain/frames/side_global.py': (TICK, 'text.variants: asked again on the 10 s round of sync() (P184 b1)'),
    'gui/guiMain/gpio_status_view.py': (TICK, 'ext.gpio_status (P182): no answer - the rows stay grey and "stale", '
                                              'the next POLL_MS tick asks again (test_gpio_status_view_p182)'),
    'gui/guiMain/qso_comp_menu.py': (USER, 'conn.comp_state: each time the menu opens'),
    'gui/guiMain/ui_round.py': (WRAP, 'the round query helper'),
    'gui/guiMain/ui_streams_tk.py': (OWN, 'qso / monitor pages (A3): a failed page keeps the position, asked again '
                                          'the next round - a qso channel after its ask_again wait (GCV-79, '
                                          'test_gui_streams_async_a3, test_qso_large_gcv79)'),
    'gui/UserDB/guiUserDB_ftpcode.py': (USER, 'userdb.ftp_code_state per entry: unknown shown, the next entry asks'),
    'gui/guiMH/guiMH.py': (USER, 'PRIO 162 row tooltip Signal: mh.rxq + ext.rx_quality per hover, without answer '
                                 'asked again at the next hover after RXQ_TIP_S (test_gui_mh_signal_p162)'),
    'gui/guiMH/gui_ConnPath_plot.py': (AGAIN, 'mh.by_port pages of the first graph draw (R76): after_again'),
    'gui/guiMH/mh_facade.py': (AGAIN, 'mh.conn_hist_page (ConnHistPager); mh.alarm_cfg (TW-176/2 R82: AskAgain, '
                               'alarm_cfg_ready from the MH tasker, saving locked until loaded)'),
    'gui/guiMH/rx_cells.py': (AGAIN, 'ext.rx_cells'),
    'gui/msgcenter/attach_model.py': (USER, 'files folder/get: button, error shown'),
    'gui/msgcenter/center_win.py': (USER, 'bbs.template_save: row menu one-shot, failure in the status line'),
    'gui/msgcenter/port_model.py': (TICK, 'tree every REFRESH_MS, lists per selection'),
    'gui/netmap/frames.py': (AGAIN, 'net.graph & co (_NetFrame)'),
    'gui/new_conn_lists.py': (USER, 'newconn.lists: asked at each opening of the connect dialog; a failure is '
                                    'logged, the lists kept, the next opening asks'),
    'gui/planner/window.py': (TICK, 'sched.history on refresh, old records kept'),
    'gui/plots/guiLiveConnPath.py': (AGAIN, 'net.live_edges'),
    'gui/plots/statistic/facade_hub.py': (TICK, 'the statistics hub asks per round'),
    'gui/prp/admin/client_proxy.py': (TICK, 'prp.admin_result polled, prp.cache misses only'),
    'gui/prp/guiPRP_control.py': (TICK, 'the channel rows asked on each refresh'),
    'gui/prp/admin/station_proxy.py': (TICK, 'prp.mon_text (PRIO 167): one at a time, a failed or timed-out one '
                                             'ends the ticket, the next tasker round asks again from the same seq'),
    'gui/route_audit/window.py': (USER, 'A16 chain panel: net.route per chosen station, net.station on "check"; '
                                       'a failure says so in the panel note, the next choice / check asks'),
    'gui/routing/linkprobe_win.py': (AGAIN, 'linkprobe.* lists and ports (PRIO 112), every READ_EVERY_MS too'),
    'gui/routing/tab_network.py': (TICK, 'userdb.locations (PRIO 167): refused / failed / timed out - unknown '
                                         'until POSITION_TTL, then asked again with the next draw'),
    'gui/routing/routing_window.py': (OWN, 'routing.health: HEALTH_RETRY_S, test_gui_routing_health_retry_r73; '
                                            'ask_async for tab_links: linkprobe.requests every COUNT_EVERY_S (PRIO 112)'),
    'gui/schema/detail_win.py': (TICK, 'asked every tasker interval'),
    'gui/schema/sources.py': (TICK, 'security.cfg renewed every SEC_CFG_RENEW_S'),
    'gui/security/core_link.py': (WRAP, 'the security window link'),
    'gui/security/security_window.py': (TICK, 'security.window every DATA_INTERVAL; archive one-shot'),
    'gui/security/tab_allow.py': (TICK, 'asked on every snapshot'),
    'gui/security/tab_analysis.py': (TICK, 'reloaded after STATS_RELOAD'),
    'gui/security/tab_overview.py': (TICK, 'web.status every RGUI_EVERY_S on the snapshot, last answer kept'),
    'gui/security/tab_rules.py': (TICK, '_load() again on the next snapshot'),
    'gui/settings/cfg_source.py': (TICK, 'settings.port_live (GCV-11 ask_port_later): no answer - the port page\'s 2 s '
                                         'round of the wait state asks again, state unknown meanwhile'),
    'gui/settings/core_link.py': (WRAP, 'query_then/query_async of the settings: nothing kept'),
    'gui/settings/guestbook_window.py': (USER, 'guestbook.entries at the opening: error shown, Refresh asks again '
                                               '(GUI-2-160)'),
    'gui/settings/gpio_remote_frame.py': (AGAIN, 'ext.dw_gpio_pins, gpio.remote_sensors, gpio.pin_live'),
    'gui/settings/gui1WireSettings.py': (USER, 'onewire.sensors: button, error shown'),
    'gui/settings/guiConverseSettings.py': (TICK, 'converse.state on each tick'),
    'gui/settings/guiDBSettings.py': (USER, 'sd.status of the SD card tab at its build: unknown on failure, '
                                            'the next open asks'),
    'gui/settings/guiGPIO_PinSetup.py': (USER, 'gpio.check_pin: user action'),
    'gui/settings/guiNotifySettings.py': (USER, 'notify.report_preview: button'),
    'gui/settings/guiWebSettings.py': (AGAIN, 'map.tile_source'),
    'gui/settings/port_settings/carrier_views.py': (AGAIN, 'ext.carrier (read on open and by its button; '
                                                           'ext.carrier_release: USER, the error shown)'),
    'gui/settings/port_settings/direwolf_views.py': (AGAIN, 'ext.dw_check (dw_audio button, dw_conf per input)'),
    'gui/settings/port_settings/tab.py': (USER, 'ext.dw_gpio_pins: again when GPIO is chosen again'),
    'gui/settings/port_settings/telnet_views.py': (USER, 'telnet.access_log: refresh button, filter'),
    'gui/settings/port_settings/txlock_views.py': (AGAIN, 'ext.txlock (the read on open; ext.txlock_set: USER, '
                                                          'the error shown, the next OK sends)'),
    'gui/settings/speech_block.py': (AGAIN, 'sound.voices (PRIO 193; voice_set / voice_test: USER, error shown)'),
    'gui/settings/web_apply.py': (WRAP, 'web.status None = unknown, read again by the callers'),
    'gui/UserDB/guiUserDB.py': (USER, 'per selection; userdb.sys_profiles at the next show'),
    'gui/UserDB/guiUserDB_connHistory.py': (USER, 'per selection'),
    'gui/UserDB/userdb_access.py': (WRAP, 'the UserDB link'),
    # VOLLLAUF R83a (KOORDINATION>GUI-2-184): looked at on c0180717f
    'gui/UserDB/userdb_known.py': (AGAIN, 'userdb.stations (P149 grey call menu): a timeout keeps the older answer, '
                                          'asked again once due; a refusal for good (role, local) is "not known"'),
    'gui/guiMain/pre_share.py': (AGAIN, 'pre.get (A12): a timeout asked again at the tick once due; pre.set: '
                                        'written again (dirty) - a refusal for the session closes the channel'),
    'gui/settings/guiMqttSettings.py': (USER, 'mqtt.paho: the note line when the page opens; no answer: no line, '
                                              'the next opening asks'),
    'gui/wizard/modules_app.py': (AGAIN, 'sched.plan of the modules window'),
}


def _asking_files():
    found = set()
    for base, _dirs, files in os.walk(os.path.join(ROOT, 'gui')):
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(base, name)
            rel = os.path.relpath(path, ROOT).replace(os.sep, '/')
            if rel == 'gui/guiMain/ui_access.py':
                continue
            with open(path, encoding='utf-8') as fh:
                if ASKS.search(fh.read()):
                    found.add(rel)
    return found


class Widget:
    """ after() only records; run() runs what is due """

    def __init__(self):
        self.waiting = []
        self.exists = True

    def after(self, ms, fnc):
        self.waiting.append((ms, fnc))
        return 'after#%d' % len(self.waiting)

    def winfo_exists(self):
        return self.exists

    def run(self):
        todo, self.waiting = self.waiting, []
        for _ms, fnc in todo:
            fnc()
        return [ms for ms, _f in todo]


def widget_of(cls):
    """ an object of cls without its __init__, with a recording after() """
    obj = cls.__new__(cls)
    w = Widget()
    obj.after, obj.winfo_exists, obj._w_rec = w.after, w.winfo_exists, w
    return obj


# ====================================================================== the helper
class TestAskAgain(unittest.TestCase):
    def test_wait_grows_to_max_and_an_answer_resets(self):
        t = [0.0]
        again = aa.AskAgain(clock=lambda: t[0])
        self.assertTrue(again.due())
        waits = [again.failed() for _n in range(7)]
        self.assertEqual(waits, [2.0, 4.0, 8.0, 16.0, 30.0, 30.0, 30.0])
        self.assertFalse(again.due())
        t[0] += 30
        self.assertTrue(again.due() and again.pending)
        again.answered()
        self.assertEqual((again.failures, again.failed()), (0, 2.0))

    def test_after_again_one_chain_and_not_for_a_closed_window(self):
        w, again, calls = Widget(), aa.AskAgain(), []
        self.assertTrue(aa.after_again(w, again, lambda: calls.append(1)))
        self.assertTrue(aa.after_again(w, again, lambda: calls.append(2)), 'a second failure while one waits')
        self.assertEqual(len(w.waiting), 1, 'only one ask on its way')
        self.assertEqual(w.run(), [2000])
        self.assertEqual(calls, [1])
        aa.after_again(w, again, lambda: calls.append(3))
        w.exists = False
        self.assertEqual(w.run(), [8000])
        self.assertEqual(calls, [1], 'a destroyed window asks nothing')

    def test_after_at_once_does_not_recurse_without_end(self):
        again, calls = aa.AskAgain(), []

        class AtOnce:
            def after(self, _ms, fnc):
                fnc()

        w = AtOnce()

        def ask():
            calls.append(1)
            aa.after_again(w, again, ask)
        ask()
        self.assertLessEqual(len(calls), aa._NESTED_MAX + 1)
        self.assertEqual(aa._nested[0], 0)

    def test_no_after_no_ask(self):
        self.assertFalse(aa.after_again(object(), aa.AskAgain(), lambda: None))


# ====================================================================== the inventory
class TestQueryCacheFirstAnswer(unittest.TestCase):
    """ Testwache (slow core, 2.5 s a round): routing.ports timed out at the first read, {} stayed for 15 s """

    def setUp(self):
        from gui.guiMain.ui_query_cache import QueryCache
        self.t, self.sent = [1000.0], []
        self.cache = QueryCache(lambda name, default, **a: default,            # the first read: no answer
                                lambda name, args, done: self.sent.append(done) or len(self.sent),
                                clock=lambda: self.t[0])

    def test_no_first_answer_is_asked_again_after_done_only(self):
        self.assertEqual(self.cache.get('routing.ports', {}), {})
        self.cache.get('routing.ports', {})
        self.assertEqual(len(self.sent), 1, 'no real answer yet: asked at the next read, not after MAX_AGE_S')
        self.cache.get('routing.ports', {})
        self.assertEqual(len(self.sent), 1, 'never a second ticket while one is open')
        with mock.patch('gui.guiMain.ui_query_cache.log_throttled'):
            self.sent[0](False, 'query timed out', None)
        self.cache.get('routing.ports', {})
        self.assertEqual(len(self.sent), 1, 'the wait first')
        self.t[0] += 2.5
        self.cache.get('routing.ports', {})
        self.assertEqual(len(self.sent), 2, 'asked again (before: the default kept, a try every MAX_AGE_S)')
        self.sent[1](True, '', {'1': ('MD2ABC', 'axip')})
        self.t[0] += 1
        self.assertEqual(self.cache.get('routing.ports', {}), {'1': ('MD2ABC', 'axip')})
        self.assertEqual(len(self.sent), 2, 'a real answer: kept as before')

    def test_not_sent_waits_too(self):
        from gui.guiMain.ui_query_cache import QueryCache
        cache = QueryCache(lambda name, default, **a: default, lambda name, args, done: 0, clock=lambda: self.t[0])
        cache.get('routing.ports', {})
        entry = list(cache._entries.values())[0]
        cache.get('routing.ports', {})
        self.assertEqual(entry.again.failures, 1, 'too many tickets / no client: later again, not each read')


class TestInventory(unittest.TestCase):
    def test_every_asking_file_is_looked_at(self):
        found = _asking_files()
        new = sorted(found - set(INVENTORY))
        self.assertEqual(new, [], 'asks the core without waiting: look at its done callbacks (a timeout must be '
                                  'asked again, gui/guiMain/ask_again) and add it to INVENTORY')
        gone = sorted(set(INVENTORY) - found)
        self.assertEqual(gone, [], 'no longer asks: remove from INVENTORY')

    def test_again_files_use_the_helper(self):
        for rel, (how, _note) in INVENTORY.items():
            if how != AGAIN:
                continue
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                text = fh.read()
            self.assertRegex(text, r'AskAgain\(|after_again\(', rel)


# ====================================================================== per window
class TestCfgDialogs(unittest.TestCase):
    def test_area_dialog_reads_again_and_save_comes_on(self):
        from gui.guiMain import core_cfg_area as cca
        asked = []

        def ask(_o, name, done, **args):
            asked.append(done)
            return len(asked)

        class Dlg(cca.AreaDialog):
            filled = None

            def _area_fill(self, value):
                self.filled = value
        dlg = widget_of(Dlg)
        button = SimpleNamespace(states=[], state=lambda s: button.states.append(s))
        with mock.patch.object(cca.ui_access, 'core_query_async', ask), \
                mock.patch.object(cca, 'log_throttled'):
            dlg._area_start('owner', 'mh_limits', button)
            asked[0](False, 'query timed out', None)
            self.assertEqual((len(asked), button.states), (1, [['disabled']]))
            self.assertEqual(dlg._w_rec.run(), [2000])
            self.assertEqual(len(asked), 2, 'read again after the wait')
            asked[1](True, '', {'version': 4, 'value': {'max': 3}})
        self.assertEqual(dlg.filled, {'max': 3})
        self.assertEqual(button.states[-1], ['!disabled'])

    def test_route_audit_switch_reads_again(self):
        from gui.route_audit import report_dlg as rd
        dlg = widget_of(rd.ReportDialog) if hasattr(rd, 'ReportDialog') else None
        if dlg is None:
            cls = [c for c in vars(rd).values() if isinstance(c, type) and hasattr(c, '_auto_read')][0]
            dlg = widget_of(cls)
        reads = []
        dlg.area = SimpleNamespace(read=lambda done: reads.append(done))
        dlg._auto_read(False)
        dlg._w_rec.run()
        self.assertEqual(len(reads), 1, 'the switch values read again (before: auto_btn off for good)')


class TestBbsSettings(unittest.TestCase):
    def test_footer_area_reads_again(self):
        from gui.bbs_gui.bbs_settings import footer_group as fg
        answers = []
        link = SimpleNamespace(query_then=lambda name, **a: name)
        area = fg.FooterArea(link)
        w, got = Widget(), []
        with mock.patch.object(fg, 'when_done', lambda _w, req, on: answers.append(on)), \
                mock.patch.object(fg, 'logger'):
            area.read(w, got.append)
            answers[0](('err', 'query timed out'))
            self.assertEqual((got, area.cfg), ([False], None))
            w.run()
            self.assertEqual(len(answers), 2)
            answers[1](('ok', {'version': 2, 'value': {'on': True}}))
        self.assertEqual((got[-1], area.cfg), (True, {'on': True}))

    def test_import_line_asks_again_not_local_only(self):
        from gui.bbs_gui.bbs_settings import import_line as il
        line = widget_of(il.ImportLine)
        asks = []
        line._link = SimpleNamespace(query_then=lambda name: name)
        line._btn = line._mark = SimpleNamespace(state=lambda s: None, configure=lambda **k: None)
        line._get = str
        with mock.patch.object(il, 'when_done', lambda _w, req, on: asks.append(req)):
            line._answer(('err', 'query timed out'))
            line._w_rec.run()
        self.assertEqual(asks, [il.QUERY])

    def test_mid_asked_again(self):
        from gui.bbs_gui.bbs_settings import guiBBS_General_Settings as gs
        cls = [c for c in vars(gs).values() if isinstance(c, type) and hasattr(c, '_mid_answer')][0]
        tab = widget_of(cls)
        stub = SimpleNamespace(state=lambda s: None, configure=lambda **k: None, set=lambda v: None)
        tab._mid_label = tab._mid_entry = tab._mid_btn = tab._mid_var = stub
        tab._get = lambda k: '{}'
        shown = []
        tab._show_mid = lambda: shown.append(1)
        with mock.patch.object(gs, 'logger'):
            tab._mid_answer(('err', 'query timed out'))
        tab._w_rec.run()
        self.assertEqual(shown, [1])

    def test_netx_capability_asked_again(self):
        # the NETX dialog (BBS-265): no answer of bbs.netx_state - nothing shown, asked again; an answer ends it
        from gui.bbs_gui.bbs_settings import guiBBS_Netx as nx
        cls = [c for c in vars(nx).values() if isinstance(c, type) and hasattr(c, '_capability_answer')][0]
        dlg = widget_of(cls)
        shown, asks = [], []
        dlg.show_capability = shown.append
        dlg._ask_capability = lambda: asks.append(1)
        dlg._capability_answer(('err', 'query timed out'))
        self.assertEqual(shown, [None])
        dlg._w_rec.run()
        self.assertEqual(asks, [1])
        dlg._capability_answer(('ok', {'partners': []}))
        self.assertEqual(shown, [None, {'partners': []}])
        self.assertEqual(dlg._cap_again.failures, 0)

    def test_mail_settings_read_again_until_loaded(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Mail_Settings as ms
        cls = [c for c in vars(ms).values() if isinstance(c, type) and hasattr(c, '_cfg_answer')][0]
        tab = widget_of(cls)
        tab._loaded, reloads = False, []
        tab.reload = lambda: reloads.append(1)
        tab._cfg_answer(('err', 'query timed out'))
        tab._w_rec.run()
        self.assertEqual((reloads, tab._loaded), ([1], False), 'read again (before: edits silently not saved)')

    def test_mail_access_users_asked_again(self):
        from gui.bbs_gui.bbs_settings import guiBBS_MailAccess_Settings as ma
        cls = [c for c in vars(ma).values() if isinstance(c, type) and hasattr(c, '_users_answer')][0]
        tab = widget_of(cls)
        reloads = []
        tab.reload = lambda: reloads.append(1)
        tab._users_answer(('err', 'query timed out'))
        tab._w_rec.run()
        self.assertEqual(reloads, [1])

    def test_passive_stats_asked_again(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Passive_Settings as ps
        cls = [c for c in vars(ps).values() if isinstance(c, type) and hasattr(c, 'load_stats')][0]
        tab = widget_of(cls)
        tab._root_win, asked, shown = 'root', [], []
        tab.show_stats = shown.append
        with mock.patch('gui.bbs_gui.bbs_settings.bbs_link.async_ok', lambda _o: True), \
                mock.patch.object(ps.ui_access, 'core_query_async',
                                  lambda _o, name, done: asked.append(done) or len(asked)):
            tab.load_stats()
            asked[0](False, 'query timed out', None)
            self.assertEqual(shown, [], 'not 0/0')
            tab._w_rec.run()
            asked[1](True, '', {'rx_a': 2})
        self.assertEqual(shown, [{'rx_a': 2}])

    def test_suggestions_loaded_again(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Suggest as sg
        cls = [c for c in vars(sg).values() if isinstance(c, type) and hasattr(c, '_loaded')
               and hasattr(c, '_poll')][0]
        dlg = widget_of(cls)
        loads = []
        dlg._load_again = aa.AskAgain()
        dlg._load = lambda: loads.append(1)
        dlg._worker = SimpleNamespace(poll=lambda: ('err', 'query timed out'))
        dlg._on_done = dlg._loaded
        dlg._lock = lambda on: None
        dlg._msg, dlg._tr = None, lambda k: '{}'
        with mock.patch.object(sg, 'show_state', lambda *a: None):
            dlg._poll()
        dlg._w_rec.run()
        self.assertEqual(loads, [1])


class TestAprsSettings(unittest.TestCase):
    def test_bln_tx_users_asked_again(self):
        from gui.aprs.guiAPRS_Settings import guiAPRS_Settings_BlnTx as bt
        cls = [c for c in vars(bt).values() if isinstance(c, type) and hasattr(c, '_fill_users')][0]
        tab = widget_of(cls)
        stub = SimpleNamespace(delete=lambda *a: None, get_children=lambda: (), state=lambda s: None,
                               configure=lambda **k: None)
        tab.user_tree = tab._low = tab._stop_btn = tab._del_btn = stub
        var = {'v': ''}
        tab.more_var = SimpleNamespace(set=lambda v: var.update(v=v), get=lambda: var['v'])
        tab._s = str
        refreshed = []
        tab.refresh_users = lambda: refreshed.append(1)
        tab._fill_users(None)
        tab._w_rec.run()
        self.assertEqual((refreshed, tab._core_live), ([1], False))

    def test_server_status_asked_again_not_off(self):
        from gui.aprs.guiAPRS_Settings import guiAPRS_Settings_Server as sv
        cls = [c for c in vars(sv).values() if isinstance(c, type) and hasattr(c, '_show_srv_status')][0]
        tab = widget_of(cls)
        texts, asked = [], []
        tab._status = SimpleNamespace(configure=lambda text: texts.append(text))
        tab._getTabStr = str
        with mock.patch.object(sv.aprs_ui, 'ask', lambda _w, name, show: asked.append(name)):
            tab._show_srv_status(None)
            tab._w_rec.run()
        self.assertEqual((texts, asked), ([], ['aprs.srv_status']), "no answer is not 'off'")


class TestComposeWindow(unittest.TestCase):
    def test_compose_queries_asked_again(self):
        from gui.bbs_gui import guiBBS_newMSG as nm
        cls = [c for c in vars(nm).values() if isinstance(c, type) and hasattr(c, '_again_on_fail')][0]
        win = widget_of(cls)
        asks, got = [], []
        win._ask_soon = lambda name, done, **args: asks.append((name, args))
        came = win._again_on_fail('bbs.compose_cfg', lambda *a: got.append(a), {})
        came(False, 'query timed out', None)
        win._w_rec.run()
        self.assertEqual((asks, got), ([('bbs.compose_cfg', {})], [(False, 'query timed out', None)]))

    def test_footer_preview_asked_again_when_due(self):
        from gui.msgcenter import footer_preview as fp
        t, asks = [100.0], []
        with mock.patch.object(aa.time, 'monotonic', lambda: t[0]):
            prev = fp.FooterPreview(lambda name, done, **a: asks.append(done) or len(asks), lambda text: None)
            prev.update('P', 'UTF-8')
            asks[0](False, 'query timed out', None)
            prev.body_changed('MD2ABC de MD3ABC')
            self.assertEqual(len(asks), 1, 'not at once: the wait first')
            t[0] += 3
            prev.body_changed('MD2ABC de MD3ABC.')
            self.assertEqual(len(asks), 2, "asked again (before: '' = no footer for the window)")
            asks[1](True, '', {'on': True, 'text': 'x'})
        self.assertEqual(prev.text(), 'x')


class TestNetFrames(unittest.TestCase):
    def test_netmap_frame_asks_again_after_a_timeout(self):
        from gui.netmap import frames as nf
        t, sent = [500.0], []
        frame = widget_of(nf._NetFrame)
        frame._ticket = frame._version_ticket = 0
        frame._again = frame._stale = False
        frame._alive, frame.answer, frame._asked_at = True, None, 0.0
        frame._fail_again = aa.AskAgain(clock=lambda: t[0])
        frame.WATCH_VERSION = False
        frame.winfo_viewable = lambda: True
        frame.set_status, frame.s = (lambda text: None), (lambda k: '{error}')
        frame.send = lambda done, args: sent.append(done) or len(sent)
        frame.query_args = dict
        got = []
        frame.answered = got.append
        frame.ask(force=True)
        sent[0](False, 'query timed out', None)
        frame._tick()
        self.assertEqual(len(sent), 1, 'not before the wait')
        t[0] += 3
        frame._tick()
        self.assertEqual(len(sent), 2, 'asked again (before: empty until the net version changed)')
        sent[1](True, '', {'nodes': ['MD2ABC']})
        self.assertEqual(got, [{'nodes': ['MD2ABC']}])

    def test_pacman_edges_asked_again(self):
        from gui.plots import guiLiveConnPath as lp
        cls = [c for c in vars(lp).values() if isinstance(c, type) and hasattr(c, '_on_edges')][0]
        tab = widget_of(cls)
        tab._gui_root, tab._edges_ticket, tab._edges_ver, tab._closed = 'root', 0, None, False
        tab._edges, tab._edges_again = [], aa.AskAgain()
        tab.update_plot_f_ch = lambda: None
        asked = []
        with mock.patch.object(lp, 'snapshot_version', lambda _r, _n: 3), \
                mock.patch.object(lp, 'core_query_async', lambda _r, n, done: asked.append(done) or len(asked)), \
                mock.patch.object(lp, 'log_throttled'):
            tab._ask_edges()
            asked[0](False, 'query timed out', None)
            tab._ask_edges()
            self.assertEqual(len(asked), 1, 'not before the wait')
            tab._w_rec.run()
            self.assertEqual(len(asked), 2, 'asked again (before: not before the next version)')
            asked[1](True, '', {'edges': [('MD2ABC', 'MD3ABC')]})
        self.assertEqual(tab._edges, [('MD2ABC', 'MD3ABC')])


class TestSettingsPages(unittest.TestCase):
    def test_gpio_pin_live_asked_again(self):
        from gui.settings import gpio_remote_frame as gr
        frame = widget_of(gr.RemoteGpioFrame)
        frame._tab, frame._live, asked = 'tab', {}, []
        frame._show_status = lambda: None
        with mock.patch.object(gr.core_link, 'query_then',
                               lambda _t, name, done, **a: asked.append((name, done)) or len(asked)):
            frame._ask_live(17)
            asked[0][1](False, 'query timed out', None)
            self.assertIsNone(frame._live[17], 'shown as unknown')
            frame._w_rec.run()
            self.assertEqual(len(asked), 2, 'asked again (before: unknown until the window was reopened)')
            asked[1][1](True, '', 'in:1')
        self.assertEqual(frame._live[17], 'in:1')

    def test_gpio_dw_report_and_sensors_asked_again(self):
        from gui.settings import gpio_remote_frame as gr
        frame = widget_of(gr.RemoteGpioFrame)
        frame._tab, frame._remote, asked = 'tab', False, []
        frame._show_status = frame._fill_sensors = lambda: None
        with mock.patch.object(gr.core_link, 'query_then',
                               lambda _t, name, done, **a: asked.append((name, done)) or len(asked)):
            frame._ask_dw_report()
            frame._ask_sensors()
            for _name, done in list(asked):
                done(False, 'query timed out', None)
            frame._w_rec.run()
        self.assertEqual([n for n, _d in asked], ['ext.dw_gpio_pins', 'gpio.remote_sensors'] * 2)

    def test_direwolf_file_check_asked_again(self):
        from gui.settings.port_settings import direwolf_views as dv
        cls = [c for c in vars(dv).values() if isinstance(c, type) and hasattr(c, '_file_done')][0]
        view = cls.__new__(cls)
        w = Widget()
        view._win = lambda: w
        view._alive, view._file_key, view._file_check = True, ('a',), None
        view._render_hints = lambda: None
        asks = []
        view._ask_file_check = lambda: asks.append(view._file_check)
        view._file_done(('a',), False, 'query timed out', None)
        self.assertIn('check: query timed out', view._file_check['warnings'])
        w.run()
        self.assertEqual(asks, [None], 'the same paths checked again')

    def test_web_map_source_not_missing_without_answer(self):
        from gui.settings import guiWebSettings as ws
        cls = [c for c in vars(ws).values() if isinstance(c, type) and hasattr(c, '_map_answer')][0]
        tab = widget_of(cls)
        tab._map_shown, tab._lang, hints, again = 'offline', 1, [], []
        tab._show_map_hint = hints.append
        tab._update_map_hint = lambda mode: again.append((mode, tab._map_shown))
        with mock.patch.object(ws.wm, 'map_source_unchecked', lambda m, lang: ('wait', 'unchecked')):
            tab._map_answer('offline', False, None)
        tab._w_rec.run()
        self.assertEqual((hints, again), ([('wait', 'unchecked')], [('offline', None)]))


class TestMoreWindows(unittest.TestCase):
    def test_fwd_start_partners_asked_again(self):
        from gui.bbs_gui import guiBBS_fwd_start as fs
        dlg = widget_of(fs.FwdStartDialog)
        dlg._alive, dlg._rows_ticket, dlg._rows_owner, dlg._rows_again = True, 0, 'owner', aa.AskAgain()
        filled, asked = [], []
        dlg._fill = filled.append
        with mock.patch.object(fs, '_async_ok', lambda _o: True), \
                mock.patch.object(fs, 'partner_rows', lambda _o: []), \
                mock.patch.object(fs.ui_access, 'core_query_async',
                                  lambda _o, name, done: asked.append(done) or len(asked)):
            dlg._rows_ask()
            asked[0](False, 'query timed out', None)
            self.assertEqual(filled, [[]])
            dlg._w_rec.run()
            self.assertEqual(len(asked), 2, "asked again (before: 'no partner BBS' for the dialog)")
            asked[1](True, '', [{'call': 'MD2BBS'}])
        self.assertEqual(len(filled), 2)

    def test_modules_window_plan_asked_again(self):
        from gui.wizard import modules_app as ma
        w = Widget()
        win = SimpleNamespace(win=w, _closed=False, set_running=lambda r: None)
        asked = []
        with mock.patch('gui.guiMain.ui_access.core_query_async',
                        lambda _m, name, done: asked.append(done) or len(asked)):
            ma.ask_plan('main', win)
            asked[0](False, 'query timed out', None)
            w.run()
        self.assertEqual(len(asked), 2, 'asked again (before: once per window)')

    def test_statistics_describe_not_kept_empty(self):
        from gui.plots.statistic import model as sm
        answers = [None, {'views': [{'id': 'v1', 'title_key': 'x'}]}]
        hub = SimpleNamespace(describe=lambda _p: answers.pop(0))
        vm = sm.StatViewModel.__new__(sm.StatViewModel)
        vm._hub, vm._describe = hub, {}
        self.assertEqual(vm.describe('port'), {})
        self.assertEqual(vm.describe('port')['views'][0]['id'], 'v1', 'read again (before: {} for good)')


class TestUserDB(unittest.TestCase):
    def test_sys_profiles_not_sent_is_asked_at_the_next_show(self):
        from gui.UserDB import guiUserDB as ud
        cls = [c for c in vars(ud).values() if isinstance(c, type) and hasattr(c, '_ask_sys_profiles')][0]
        win = cls.__new__(cls)
        win._root_win = 'root'
        with mock.patch('gui.guiMain.ui_access.core_query_then', lambda *a, **k: 0):
            win._ask_sys_profiles()
        self.assertIsNone(win._sys_profile_ids, 'not sent: asked again at the next show (before: [] for good)')


if __name__ == '__main__':
    unittest.main()
