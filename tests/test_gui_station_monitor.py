import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
    PRIO 65 D4b-d: station monitor window, data flow and menus (DEV-GUI).

    Tk-free: gui/guiMain/mon_format.py (text and tags shared with the main monitor), strings, menu entries.
    Under xvfb: ToplevelManager register (one window per call, at most 4), feed before port switches / main
    filter (counter-check: the main monitor is unchanged), window buttons, 1-s tick (side panel, dump result).
"""
import ast
import os
import re
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import mon_format
from gui.guiMain.guiMain_Tasker import GuiTasker
from gui.guiMain.guiMain_ToplevelManager import ToplevelManager
from gui.guiMain.mon_color_model import MonitorColors, default_config, tag_name
from gui.gui_classes import guiCL_row_menu
from gui.station_monitor import window as W
from fake_ui_client import FakeUiClient

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _frame(frm='MD1ABC', to='MD1XYZ-2', ctl='I', port=1, tx=False):
    return {'from_call_str': frm, 'to_call_str': to, 'via_calls_str': [], 'ctl_flag': ctl, 'tx': tx,
            'port': port, 'port_conf': {'parm_PortNr': port, 'parm_PortName': f'P{port}', 'parm_big': 'x' * 100}}


def _line(frame, conf):
    return f"{frame['from_call_str']}>{frame['to_call_str']} {frame['ctl_flag']} {conf.get('port_name')}\n"


class TestMonFormat(unittest.TestCase):
    def test_spans_cover_each_frame(self):
        frames = [_frame(), _frame(frm='MD1XYZ', to='MD1ABC', ctl='RR', port=2, tx=True)]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=_line):
            text, spans = mon_format.format_batch(frames, mon_format.mon_conf_from())
        self.assertEqual(text, 'MD1ABC>MD1XYZ-2 I P1\nMD1XYZ>MD1ABC RR P2\n')
        self.assertEqual(spans, [('rx1', 0, 21), ('tx2', 21, 41)])
        self.assertEqual(text[21:41], 'MD1XYZ>MD1ABC RR P2\n')

    def test_category_spans_with_colours(self):
        cfg = default_config()
        cfg['aprs']['on'] = True
        colors = MonitorColors(cfg)
        frames = [dict(_frame(to='APZ123', ctl='UI'), pid_hex='0xf0'), _frame()]
        with mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=_line), \
                mock.patch.object(colors, 'category', side_effect=['aprs', None]):
            _text, spans = mon_format.format_batch(frames, mon_format.mon_conf_from(), colors)
        self.assertIn((tag_name('aprs'), 0, spans[0][2]), spans)
        self.assertEqual(len(spans), 3)

    def test_mon_conf_types(self):
        conf = mon_format.mon_conf_from(distance=1, aprs_dec=0, nr_dec='', prp_dec=2, hex_out=None,
                                        decoding='UTF-8')
        self.assertEqual(conf, {'distance': True, 'aprs_dec': False, 'nr_dec': False, 'prp_dec': '2',
                                'hex_out': False, 'decoding': 'UTF-8', 'own_loc': ''})     # R63: locator of the mirror

    def test_port_tag_options_like_the_main_monitor(self):
        tx, rx = mon_format.port_tag_options({'parm_mon_clr_tx': '#111111', 'parm_mon_clr_rx': '#222222',
                                              'parm_mon_clr_bg': '#000000'})
        self.assertEqual(tx, dict(foreground='#111111', background='#000000', selectbackground='#111111',
                                  selectforeground='#000000'))
        self.assertEqual(rx['foreground'], '#222222')
        self.assertTrue(mon_format.port_tag_options({})[0]['foreground'])

    def test_tk_free(self):
        with open(mon_format.__file__, encoding='utf-8') as f:
            self.assertNotRegex(f.read(), r'(?m)^\s*(import|from)\s+tkinter')


class TestTextsAndMenus(unittest.TestCase):
    def test_strings_eleven_languages_same_placeholders(self):
        from cfg.string_tab_mon import _build
        table = _build()
        keys = [k for k in table if k.startswith('sm_')]
        self.assertGreaterEqual(len(keys), 15)
        for key in keys:
            self.assertEqual(len(table[key]), 11, key)
            n = table[key][1].count('{}')
            for text in table[key]:
                self.assertEqual(text.count('{}'), n, (key, text))

    def test_entry_opens_the_window_of_the_shown_call(self):
        tm = mock.Mock()
        entry = guiCL_row_menu.station_monitor_entry(SimpleNamespace(toplevel_manager=tm), 'call')
        self.assertEqual(entry[:2], ('action', 'sm_menu'))
        self.assertEqual(entry[3], 'call')
        entry[2]('ALIAS:md1xyz-2 *')
        tm.open_station_monitor.assert_called_once_with('MD1XYZ-2')
        tm.reset_mock()
        entry[2]('  ')
        tm.open_station_monitor.assert_not_called()

    def test_menus_offer_it(self):
        """ monitor table, side frame (MH, trace, links, history), MH window (MH, alarm, history, tracer) """
        wanted = {os.path.join('gui', 'guiMain', 'frames', 'guiMain_MonTreeFrame.py'): 1,
                  os.path.join('gui', 'guiMain', 'frames', 'guiMain_TabbedSideFrame.py'): 4,
                  os.path.join('gui', 'guiMH', 'guiMH.py'): 4}
        for rel, n in wanted.items():
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            calls = len(re.findall(r'station_monitor_entry\(|stmon\(', src)) - ('stmon = ' in src)
            self.assertEqual(calls, n, rel)


class FakeDebug:
    """ STATION_DEBUG stand-in: on/off/active """
    def __init__(self):
        self.calls = {}
        self.log = []

    def active(self):
        return dict(self.calls)

    def on(self, call, _ph=None):
        self.log.append(('on', call))
        self.calls[call] = 3600
        return True, f'{call} on for 60 min, 0 link(s)'

    def off(self, call, _ph=None):
        self.log.append(('off', call))
        return self.calls.pop(call, None) is not None


class StationFacade(FakeUiClient):
    """ Fern-S2 order 8 n: station.* as DEV-Core's station_port does them, with FakeDebug and a dump function;
    the commands finish at once (delivered at the window's next tick) """

    def __init__(self, debug, ports):
        super().__init__(queries={'ports': lambda: dict.fromkeys(ports, {}),
                                  'station.snapshot': self._snapshot})
        self.debug = debug
        self.snap = {}
        self.dump = lambda call: ('/x/popt_dump_' + call + '.json', '')

    def _snapshot(self, call=''):
        return dict(self.snap, debug_left_s=int(self.debug.active().get(call, 0)))

    def call(self, name, /, **args) -> int:
        job_id = super().call(name, **args)
        error = ''
        if name == 'station.dump':
            path, error = self.dump(args['call'])
            self.publish('station_dump_done', call=args['call'], path=path, error=error)
        elif name == 'station.debug':
            if args['on']:
                ok, text = self.debug.on(args['call'])
                error = '' if ok else text
            elif not self.debug.off(args['call']):
                error = f"{args['call']}: station debug was not on"
        self.finish(ok=not error, error=error, job_id=job_id)
        return job_id


class TkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'no display: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.msgs = []
        ports = {1: None, 2: None}
        self.debug = FakeDebug()
        self.ui = StationFacade(self.debug, ports)
        self.gui = SimpleNamespace(main_win=self.root, text_size=10, mon_colors=MonitorColors(),
                                   get_ui_client=lambda: self.ui, sysMsg_to_monitor=self.msgs.append,
                                   get_PH_mainGUI=mock.Mock(side_effect=AssertionError('core access')))
        self.tm = SimpleNamespace(station_monitors={}, _gui_root=self.gui)
        self.tm.feed_station_monitors = lambda buff: ToplevelManager.feed_station_monitors(self.tm, buff)
        self.tm._station_monitors_do = lambda what, *a: ToplevelManager._station_monitors_do(self.tm, what, *a)
        self.gui.toplevel_manager = self.tm
        self.patch = mock.patch.object(mon_format, 'monitor_frame_inp', side_effect=_line)
        self.patch.start()
        self.polls = []
        self.wins = []

    def tearDown(self):
        self.patch.stop()
        for win in list(self.tm.station_monitors.values()) + self.wins:
            if win.winfo_exists():
                win.destroy_win()

    def poller(self, latest=None):
        return SimpleNamespace(poll=lambda: self.polls.append(1), latest=latest)

    def win(self, call='MD1XYZ', **kw):
        kw.setdefault('poller', self.poller())
        win = W.StationMonitorWin(self.gui, call, **kw)
        self.wins.append(win)
        self.tm.station_monitors[win.call] = win
        return win

    def text(self, win):
        return win.text.get('1.0', 'end-1c')

    def open(self, call):
        with mock.patch.object(W, 'FacadePoller', lambda _ui, _call: self.poller()):
            return ToplevelManager.open_station_monitor(self.tm, call)


class TestManager(TkCase):
    def test_one_window_per_call(self):
        win = self.open('md1xyz-2*')
        self.assertEqual(win.call, 'MD1XYZ-2')
        self.assertIs(self.tm.station_monitors['MD1XYZ-2'], win)
        self.assertIs(self.open('MD1XYZ-2'), win)
        self.assertEqual(len(self.tm.station_monitors), 1)
        self.assertIsNone(self.open(' '))

    def test_at_most_four_then_a_hint(self):
        for n in range(4):
            self.assertIsNotNone(self.open(f'MD1AB{n}'))
        self.assertIsNone(self.open('MD1AB9'))
        self.assertEqual(len(self.tm.station_monitors), 4)
        self.assertEqual(len(self.msgs), 1)
        self.assertIn('4', self.msgs[0])
        self.tm.station_monitors['MD1AB0'].destroy_win()        # closing makes room
        self.assertNotIn('MD1AB0', self.tm.station_monitors)
        self.assertIsNotNone(self.open('MD1AB9'))

    def test_no_window_no_work(self):
        self.assertEqual(ToplevelManager.feed_station_monitors(self.tm, object()), 0)

    def test_feed_only_the_station(self):
        win = self.open('MD1XYZ')
        n = ToplevelManager.feed_station_monitors(self.tm, [_frame(), _frame(frm='MD1OTH', to='MD1ABC')])
        self.assertEqual(n, 1)
        self.assertEqual(self.text(win), 'MD1ABC>MD1XYZ-2 I P1\n')
        self.assertEqual([str(i) for i in win.text.tag_ranges('rx1')], ['1.0', '2.0'])

    def tick_all(self):
        settings = []
        ToplevelManager.tasker_1_sec(SimpleNamespace(
            _station_monitors_do=self.tm._station_monitors_do,
            get_settings_windows=lambda: [SimpleNamespace(tasker=lambda: settings.append(1))],
            BBS_fwd_q_list=None))
        return settings

    def test_tick_drives_every_window(self):
        a, b = self.win('MD1AAA'), self.win('MD1BBB')
        self.tick_all()
        self.assertEqual(len(self.polls), 2)
        self.assertTrue(a.winfo_exists() and b.winfo_exists())

    def test_a_broken_window_does_not_stop_the_tick(self):
        """ review DEV-Logs (2): the other windows and the settings taskers go on, the error is logged """
        bad, good = self.win('MD1AAA'), self.win('MD1BBB')
        with mock.patch.object(bad, 'tick', side_effect=tk.TclError('half gone')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            settings = self.tick_all()
        self.assertEqual(settings, [1])
        self.assertEqual(len(self.polls), 1)            # the good window still ticked
        self.assertIn('MD1AAA', logs.output[0])
        self.assertIs(self.tm.station_monitors['MD1BBB'], good)

    def test_a_gone_window_leaves_the_register(self):
        win = self.win('MD1AAA')
        tk.Toplevel.destroy(win)                        # destroyed without destroy_win
        self.assertIn('MD1AAA', self.tm.station_monitors)
        self.tick_all()
        self.assertNotIn('MD1AAA', self.tm.station_monitors)

    def test_tasker_feeds_raw_frames_before_port_switch_and_filter(self):
        """ port 1 switched off and the main filter hides everything: the window still gets the frame;
        counter-check: the main monitor batch stays empty """
        win = self.open('MD1XYZ')
        queued = []
        off = SimpleNamespace(get=lambda: False)
        gui = SimpleNamespace(mon_tree_frame=SimpleNamespace(mon_pack_buff=[]), mon_port_on_vars={1: off},
                              mon_filter=SimpleNamespace(match=lambda _f: False), toplevel_manager=self.tm,
                              monitor_tree_update=lambda b: queued.append(('tree', list(b))),
                              monFrame=SimpleNamespace(monitor_q_task='q'))
        frames = [dict(_frame()), dict(_frame(frm='MD1OTH', to='MD1ABC'))]
        gui.ui_streams = SimpleNamespace(monitor_confs=lambda: frames)        # Fern-GUI S2: the monitor stream
        fake = SimpleNamespace(_gui_root=gui,
                               _logTag='T: ', add_tasker_q=lambda fn, batch, prio: queued.append((fn, batch)))
        fake._guarded = lambda name, fn, *a: GuiTasker._guarded(fake, name, fn, *a)
        fake._report_exc = mock.Mock()
        self.assertTrue(GuiTasker._monitor_task(fake))
        self.assertEqual(self.text(win), 'MD1ABC>MD1XYZ-2 I P1\n')
        self.assertEqual(queued, [('tree', []), ('q', [])])
        self.assertEqual(len(frames[0]['port_conf']), 3)      # the main monitor's frame is not slimmed
        fake._report_exc.assert_not_called()

    def test_a_broken_window_does_not_stop_the_main_monitor(self):
        win = self.open('MD1XYZ')
        queued = []
        on = SimpleNamespace(get=lambda: True)
        gui = SimpleNamespace(mon_tree_frame=SimpleNamespace(mon_pack_buff=[]), mon_port_on_vars={1: on},
                              mon_filter=None, toplevel_manager=self.tm,
                              monitor_tree_update=lambda b: None, monFrame=SimpleNamespace(monitor_q_task='q'))
        gui.ui_streams = SimpleNamespace(monitor_confs=lambda: [_frame()])    # Fern-GUI S2: the monitor stream
        fake = SimpleNamespace(_gui_root=gui,
                               _logTag='T: ', add_tasker_q=lambda fn, batch, prio: queued.append(batch))
        fake._guarded = lambda name, fn, *a: GuiTasker._guarded(fake, name, fn, *a)
        fake._report_exc = mock.Mock()
        with mock.patch.object(win, 'feed', side_effect=RuntimeError('boom')), \
                self.assertLogs('PoPT', 'ERROR') as logs:
            GuiTasker._monitor_task(fake)
        self.assertEqual(len(queued[0]), 1)             # the main monitor got its frame
        self.assertIn('Station monitor MD1XYZ: feed failed', logs.output[0])
        fake._report_exc.assert_not_called()            # caught per window, before the tasker guard


class TestWindow(TkCase):
    def test_pause_keeps_the_ring_and_shows_on_resume(self):
        win = self.win()
        win._pause_var.set(True)
        win._on_pause()
        win.feed([_frame()])
        self.assertEqual(self.text(win), '')
        self.assertEqual(len(win.model), 1)
        win._pause_var.set(False)
        win._on_pause()
        self.assertEqual(self.text(win), 'MD1ABC>MD1XYZ-2 I P1\n')

    def test_types_redraw_and_clear(self):
        win = self.win()
        win.feed([_frame(), _frame(ctl='UI'), _frame(ctl='RR')])
        self.assertEqual(self.text(win).count('\n'), 3)
        win._types_box.current(2)       # U/UI only
        win._on_types()
        self.assertEqual(self.text(win), 'MD1ABC>MD1XYZ-2 UI P1\n')
        win._types_box.current(1)       # I + S
        win._on_types()
        self.assertEqual(self.text(win).count('\n'), 2)
        win.clear()
        self.assertEqual(self.text(win), '')
        self.assertEqual(len(win.model), 0)

    def test_side_panel_from_the_poller(self):
        snap = {'conns': [{'ch': 3, 'port': 1, 'state_name': 'S5', 'my': 'MD1ABC', 'to': 'MD1XYZ-2'}]}
        win = self.win(poller=self.poller(latest=snap))
        win.tick()
        self.assertIn('Ch 3', win.side.cget('text'))
        self.assertEqual(len(self.polls), 1)

    def test_dump_result_reaches_the_window_through_the_tick(self):
        win = self.win()
        win.save_dump()
        self.assertEqual(str(win._dump_btn.cget('state')), 'disabled')
        win.save_dump()                 # busy: not twice
        self.assertEqual(self.ui.calls_named('station.dump'), [{'call': 'MD1XYZ'}])
        win.tick()
        self.assertIn('popt_dump_MD1XYZ.json', win._status.cget('text'))
        self.assertEqual(str(win._dump_btn.cget('state')), 'normal')

    def test_dump_failed_or_refused(self):
        self.ui.dump = lambda call: ('', 'OSError: disk full')
        win = self.win()
        win.save_dump()
        win.tick()
        self.assertIn('disk full', win._status.cget('text'))
        self.assertEqual(str(win._dump_btn.cget('state')), 'normal')
        self.ui.refuse.add('station.dump')                  # no admin: refused at once, button stays
        win.save_dump()
        self.assertIn('station.dump', win._status.cget('text'))
        self.assertEqual(str(win._dump_btn.cget('state')), 'normal')

    def wait_debug(self, win):
        win.tick()

    def test_debug_on_and_off(self):
        win = self.win(poller=W.FacadePoller(self.ui, 'MD1XYZ'))
        win.tick()
        self.assertEqual(win._debug_state.cget('text'), win._tr('sm_debug_off'))
        win.toggle_debug()
        self.assertEqual(str(win._debug_btn.cget('state')), 'disabled')
        win.toggle_debug()                              # busy: not twice
        self.wait_debug(win)
        self.assertEqual(self.debug.log, [('on', 'MD1XYZ')])
        self.assertEqual(str(win._debug_btn.cget('state')), 'normal')
        self.assertIn('60', win._debug_state.cget('text'))
        self.assertEqual(self.ui.calls_named('station.debug'), [{'call': 'MD1XYZ', 'on': True}])
        win.toggle_debug()
        self.wait_debug(win)
        self.assertEqual(self.debug.log[-1], ('off', 'MD1XYZ'))
        self.assertEqual(win._debug_state.cget('text'), win._tr('sm_debug_off'))

    def test_debug_refused_shows_the_reason(self):
        self.debug.on = lambda call, _ph=None: (False, 'at most 4 stations (A, B, C, D)')
        win = self.win(poller=W.FacadePoller(self.ui, 'MD1XYZ'))
        win.toggle_debug()
        self.wait_debug(win)
        self.assertIn('at most 4', win._status.cget('text'))
        self.assertEqual(win._debug_state.cget('text'), win._tr('sm_debug_off'))

    def test_line_limit(self):
        win = self.win()
        with mock.patch.object(W, 'MAX_LINES', 5):
            win.feed([_frame() for _ in range(8)])
        self.assertLessEqual(int(win.text.index('end-1c').split('.')[0]), 6)

    def test_closed_window_takes_nothing(self):
        win = self.win()
        win.destroy_win()
        self.assertNotIn('MD1XYZ', self.tm.station_monitors)
        self.assertEqual(win.feed([_frame()]), 0)


class TestFacadeOnly(TkCase):
    def test_snapshot_query_and_no_core_access(self):
        self.ui.snap = {'conns': [{'ch': 3, 'port': 1, 'state_name': 'S5', 'my': 'MD1ABC', 'to': 'MD1XYZ-2'}]}
        win = self.win(poller=W.FacadePoller(self.ui, 'MD1XYZ'))
        win.tick()
        self.assertIn('Ch 3', win.side.cget('text'))
        self.assertIn(('station.snapshot', {'call': 'MD1XYZ'}), self.ui.asked)
        self.assertIn('tx1', win.text.tag_names())                  # port colours from the query 'ports'
        with open(W.__file__, encoding='utf-8') as f:
            source = f.read()
        for word in ('get_PH_mainGUI', 'port_manager', 'STATION_DEBUG', 'snapshot_all', 'threading'):
            self.assertNotIn(word, source)

    def test_snapshot_refused_logged_once(self):
        del self.ui.queries['station.snapshot']
        win = self.win(poller=W.FacadePoller(self.ui, 'MD1XYZ'))
        with self.assertLogs('PoPT', 'WARNING') as logs:
            win.tick()
            win.tick()
        self.assertEqual(len(logs.output), 1)
        self.assertEqual(win._debug_state.cget('text'), win._tr('sm_debug_off'))


class TestNoGlobalBindings(unittest.TestCase):
    def test_window_has_no_bind_all_or_trace(self):
        with open(W.__file__, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        names = {n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertFalse(names & {'bind_all', 'bind_class', 'trace_add', 'after'})


if __name__ == '__main__':
    unittest.main()
