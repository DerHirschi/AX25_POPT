""" Converse window (CONVERSE>KOORDINATION-56): model on real LocalConverse stations, texts in
all languages, and the Tk window under xvfb with a fake main window. """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import re
import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import patch

from cfg.string_tab_converse import STR_TABLE_CONVERSE, _WINDOW
from gui.converse_win import model
import converse.converse_ui_port as CP
from converse_win_facade import use_facade
from tests import test_converse_links as tl


def tr(key):
    return STR_TABLE_CONVERSE[key][1]


class TestModel(unittest.TestCase):
    setUp = tl.TestTransport.setUp
    tick = tl.TestTransport.tick
    connect = tl.TestTransport.connect

    def test_tables_from_a_running_link(self):
        self.connect()
        self.tick(70)                               # first PING/PONG
        sent = []
        self.A.lc.engine.login('ua', 'MD1AAA', sent.append)
        self.B.lc.engine.login('ub', 'MD2BBB', sent.append, channel=5)
        self.wire.pump()
        data = CP.collect(self.A.lc)
        links = model.link_rows(data, tr)
        self.assertEqual([r[:4] for r in links], [('md2nod', 'MD2NOD', tr('cv_mode_l2'), tr('cv_state_up'))])
        self.assertNotEqual(links[0][6], '-')       # PING/PONG time known
        self.assertEqual(links[0][10], '1')         # one user over the link
        hist = model.history_rows(data, 'md2nod', tr)
        self.assertEqual([h[1] for h in hist], [tr('cw_ev_up'), tr('cw_ev_connecting')])     # newest first
        self.assertEqual(model.dest_rows(data, tr)[0][:2], ('md2nod', 'md2nod'))
        self.assertEqual(model.remote_rows(data), [('md2bbb', 'md2nod', '5', 'md2nod', '')])
        self.assertEqual(model.user_rows(data)[0][:3], ('MD1AAA', '', '0@'))           # first in channel 0: operator
        self.assertEqual([c[0] for c in model.channel_rows(data)], ['0', '5'])
        stats = dict(model.stat_rows(data, tr))
        self.assertEqual(stats[tr('cw_st_links')], '1 / 1')
        self.assertEqual(stats[tr('cw_st_users')], '1 / 1')
        self.assertEqual(stats[tr('cw_st_loops')], '0')
        self.assertEqual(model.condition_rows(data, tr), [])

    def test_held_partner_and_loops(self):
        self.connect()
        out = self.A.lc._permlinks.get('md2nod').handle
        self.A.lc.engine.link_input(out, b'/\xff\x80DEST md1nod 5')     # our own name: loop
        self.wire.pump()
        data = CP.collect(self.A.lc)
        self.assertEqual(model.link_rows(data, tr)[0][3], tr('cv_state_locked'))
        stats = dict(model.stat_rows(data, tr))
        self.assertEqual((stats[tr('cw_st_loops')], stats[tr('cw_st_partner_loops')]), ('1', 'md2nod 1'))
        self.assertEqual(model.condition_rows(data, tr)[0][1], 'Partner md2nod: locked (loop detected)')
        self.A.lc.disconnect_link('md2nod')         # held and locked: the hold is shown
        data = CP.collect(self.A.lc)
        self.assertEqual(model.link_rows(data, tr)[0][3], tr('cv_state_held'))
        self.assertEqual(model.condition_rows(data, tr)[0][1],
                         'Partner md2nod: disconnected by the sysop until "Reconnect"')
        self.assertIn(tr('cw_ev_held'), [h[1] for h in model.history_rows(data, 'md2nod', tr)])

    def test_no_converse(self):
        self.assertIsNone(CP.collect(None))
        for fnc in (model.link_rows, model.dest_rows, model.stat_rows, model.condition_rows):
            self.assertEqual(fnc(None, tr), [])
        self.assertEqual(model.history_rows(None, 'x', tr), [])


class TestFormatting(unittest.TestCase):

    def test_age(self):
        self.assertEqual([model.fmt_age(s) for s in (None, -3, 45, 720, 3600 + 300, 2 * 86400 + 4 * 3600)],
                         ['-', '0s', '45s', '12m', '1h05', '2d04'])

    def test_rtt(self):
        self.assertEqual((model.fmt_rtt(0, 0), model.fmt_rtt(2, 1)), ('-', '2/1'))

    def test_result_text(self):
        self.assertEqual(model.result_text('md2nod', True, 'held', tr), 'Partner md2nod: disconnected and held.')
        self.assertEqual(model.result_text('md2nod', False, 'boom', tr), 'Partner md2nod: not done (boom).')

    def test_trace_buffer(self):
        buf = model.TraceBuffer(size=3)
        for i in range(5):
            buf.add(1_000_000.0 + i, 'RX', 'md2nod' if i % 2 else 'md3nod', f'line {i}')
        self.assertEqual([e[0] for e in buf.lines()], [3, 4, 5])
        self.assertEqual([e[0] for e in buf.lines(after=3)], [4, 5])
        self.assertEqual([e[0] for e in buf.lines(link='md2nod')], [4])
        self.assertEqual(buf.links(), ['md2nod', 'md3nod'])
        self.assertTrue(model.TraceBuffer.text(buf.lines()[0]).endswith(' RX md3nod: line 2'))
        buf.clear()
        self.assertEqual(buf.lines(), [])

    def test_poller_never_waits(self):
        runs = []
        poller = model.Poller(lambda: len(runs), start=runs.append)
        self.assertIsNone(poller.get())             # run started, not done
        self.assertIsNone(poller.get())             # still busy: no second run
        self.assertEqual(len(runs), 1)
        runs[0]()
        self.assertEqual(poller.get(), 1)
        bad = model.Poller(lambda: 1 / 0, start=lambda target: target())
        with self.assertLogs(level='WARNING'):
            self.assertIsNone(bad.get())


class TestTexts(unittest.TestCase):

    def test_all_languages_and_placeholders(self):
        for key, row in _WINDOW.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
            braces = len(re.findall(r'\{\}', row[0]))
            for text in row:
                self.assertEqual(len(re.findall(r'\{\}', text)), braces, (key, text))

    def test_window_keys_exist(self):
        src = open(model.__file__.replace('model.py', 'window.py'), encoding='utf-8').read() + \
            open(model.__file__, encoding='utf-8').read()
        for key in set(re.findall(r"'(c[vw]_[a-z_0-9]+)'", src)):
            self.assertIn(key, STR_TABLE_CONVERSE, key)


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:   # no display
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestWindow(unittest.TestCase):
    """ The window on a fake main window, the converse of station A (real threads for actions) """

    def setUp(self):
        tl.TestTransport.setUp(self)
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.manager = SimpleNamespace(converse_win=None)
        self.conv_now = self.A.lc       # R64: the window reads it over the facade
        use_facade(self, lambda: self.conv_now)
        self.root_win = SimpleNamespace(main_win=self.tk_root, toplevel_manager=self.manager)

    tick = tl.TestTransport.tick
    connect = tl.TestTransport.connect

    def open(self):
        from gui.converse_win.window import ConverseWin
        win = ConverseWin(self.root_win, start=lambda target: target())
        self.addCleanup(lambda: self.manager.converse_win and self.manager.converse_win.destroy_win())
        return win

    def pump(self, until, seconds=3.0):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.tk_root.update()
            if until():
                return True
            time.sleep(0.02)
        return False

    def test_open_show_act_trace_close(self):
        self.connect()
        win = self.open()
        self.assertIs(self.manager.converse_win, win)
        win._refresh()
        tree = win._links.tree
        self.assertEqual(tree.get_children(), ('md2nod',))
        self.assertEqual(tree.set('md2nod', 'cw_col_state'), win._tr('cv_state_up'))
        self.assertEqual(len(win._history.tree.get_children()), 2)
        self.assertTrue(win._stats.tree.get_children())
        # trace on: lines of the next PING/PONG reach the text box
        win._trace_on.set(True)
        win._trace_switch()
        self.assertTrue(self.pump(lambda: self.A.lc.engine._trace_subs))
        self.tick(70)
        self.assertTrue(self.pump(lambda: 'md2nod: /..PING' in win._trace_text.get('1.0', 'end')))
        # disconnect (asks first), then reconnect
        with patch('gui.converse_win.window.messagebox.askyesno', return_value=True):
            win._disconnect()
        self.assertTrue(self.pump(lambda: win._action.cget('text') == win._tr('cw_res_held').format('md2nod')))
        self.wire.pump()
        win._refresh()
        self.assertEqual(tree.set('md2nod', 'cw_col_state'), win._tr('cv_state_held'))
        win._reconnect()
        self.assertTrue(self.pump(lambda: win._action.cget('text') == win._tr('cw_res_reconnect').format('md2nod')))
        # close: trace unsubscribed and emptied, manager slot free
        win.destroy_win()
        self.assertIsNone(self.manager.converse_win)
        self.assertEqual(win._trace.lines(), [])
        self.assertTrue(self.pump(lambda: not self.A.lc.engine._trace_subs))

    def test_without_converse(self):
        self.conv_now = None
        win = self.open()
        win._refresh()
        self.assertEqual(win._state.cget('text'), win._tr('cw_no_converse'))
        self.assertEqual(win._links.tree.get_children(), ())
        win._reconnect()
        self.assertEqual(win._action.cget('text'), win._tr('cw_select_partner'))


if __name__ == '__main__':
    unittest.main()
