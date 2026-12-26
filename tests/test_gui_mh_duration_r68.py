import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Live 2.127.84 (KOORDINATION, R68): the MH window did not open - mh.conn_hist sends the history's duration as
seconds (mh_ui_port.pack, 40c11be0f), conv_timestamp_delta expected str(timedelta) and raised ValueError in
guiMH._build; the half-built window stayed registered as mh_window (second click: TclError in lift, at the end
'bad window path name' in withdraw).
- conv_timestamp_delta: seconds (int / float / text), timedelta, str(timedelta) with and without days, None, 0,
  junk - 'HH:MM:SS' with the days in the hours, '--:--:--', never an exception;
- the way of the data: a history entry as the core makes it (timedelta) through the facade's pack and the GUI's
  unpack, and an old stored entry (str);
- conn_hist_model.mh_row / side_row: a broken entry is a row with '--:--:--', logged once;
- ToplevelManager: a window whose build fails stays registered nowhere and is destroyed, the next click builds
  it again; a dead window is forgotten instead of lifted; closing at the end skips it.
Calls invented (MD<n>xxx)."""
import datetime
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from fnc.str_fnc import NO_DURATION, conv_timestamp_delta

T = datetime.timedelta


class TestDelta(unittest.TestCase):
    def test_forms(self):
        cases = [
            (3725.4, '01:02:05'), (3725, '01:02:05'), ('3725', '01:02:05'), ('3725.0', '01:02:05'),
            (T(seconds=3725.6), '01:02:06'), (str(T(seconds=3725)), '01:02:05'),
            (T(days=1, seconds=7384), '26:03:04'), (str(T(days=1, seconds=7384)), '26:03:04'),
            ('3 days, 0:00:01', '72:00:01'), ('2:03:04.500000', '02:03:04'),
            (str(T(seconds=59.6)), '00:01:00'),          # was '00:00:60'
            (59.6, '00:01:00'), (360000, '100:00:00'),
        ]
        for value, want in cases:
            with self.subTest(value):
                self.assertEqual(conv_timestamp_delta(value), want)

    def test_none_and_junk(self):
        for value in (None, 0, 0.0, '', T(0), 'x', '1:2', -5, True, [1], {}, float('nan'), float('inf'), b'12'):
            with self.subTest(value):
                self.assertEqual(conv_timestamp_delta(value), NO_DURATION)

    def test_beyond_float(self):
        """ TW R68 find A: an int (or a day count in the text) too big for a float - a damaged entry - raised
            OverflowError; no duration instead """
        for value in (10 ** 400, '9' * 400 + ' days, 0:00:01'):
            with self.subTest(str(value)[:12]):
                self.assertEqual(conv_timestamp_delta(value), NO_DURATION)


def entry(**kw):
    from cfg.default_config import getNew_ConnHistory_struc
    args = dict(ch_id=1, port_id=0, from_call='MD2ABC', own_call='MD1HST', via=['MD3DIG'], locator='JO31AA',
                distance=12, typ='SYSOP', conn_incoming=False, time=datetime.datetime(2026, 12, 26, 14, 2),
                disco=True, inter_connect=False, duration=T(seconds=3725), tx_bytes_n=1000, rx_bytes_n=2000,
                tx_pack_n=10, rx_pack_n=20, image_typ='')
    args.update(kw)
    return getNew_ConnHistory_struc(**args)


class TestTheWayOfTheData(unittest.TestCase):
    def test_through_the_facade(self):
        """ the core's timedelta -> mh_ui_port.pack (seconds) -> the GUI's unpack -> the MH row """
        from ax25.ax25_util.mh_ui_port import pack
        from core.ui_port.streams import unpack
        from gui.gui_classes.conn_hist_model import mh_row, side_row
        got = unpack(pack(dict(entry(duration=T(days=1, seconds=7384)))))
        self.assertIsInstance(got['duration'], float)                  # what the live station got
        self.assertEqual(mh_row(got)[8], '26:03:04')
        self.assertEqual(side_row(got)[6], '26:03:04')

    def test_local_old_and_open_entries(self):
        from gui.gui_classes.conn_hist_model import mh_row
        self.assertEqual(mh_row(entry())[8], '01:02:05')                # local: the timedelta itself
        self.assertEqual(mh_row(entry(duration='1:02:05.250000'))[8], '01:02:05')     # an old stored entry
        self.assertEqual(mh_row(entry(disco=False, duration=0))[8], NO_DURATION)      # still connected

    def test_broken_entry_one_row_logged_once(self):
        from gui.gui_classes import conn_hist_model as m
        bad = dict(entry(), via=5)                                      # '>'.join(5): TypeError
        with mock.patch.object(m, 'log_throttled') as log:
            row = m.mh_row(bad)
            m.mh_row(bad)
        self.assertEqual(len(row), len(m.MH_KEYS))
        self.assertEqual(row[m.MH_KEYS.index('duration')], NO_DURATION)
        self.assertEqual(row[1], 'MD2ABC')
        self.assertEqual({c.args[2] for c in log.call_args_list}, {'conn_hist_row'})     # one throttle key
        self.assertEqual(m.side_row(None), ('', '', '', '', '', '', NO_DURATION, ''))

    def test_window_rows_of_a_mixed_history(self):
        """ one bad entry among good ones: every row is built (the MH window opens) """
        from gui.gui_classes.conn_hist_model import mh_row
        rows = [mh_row(e) for e in (entry(), dict(entry(), via=5), entry(duration=12.0), entry(duration=None))]
        self.assertEqual([r[8] for r in rows], ['01:02:05', NO_DURATION, '00:00:12', NO_DURATION])


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class TestHalfBuiltWindow(unittest.TestCase):
    def setUp(self):
        from gui.guiMain import guiMain_ToplevelManager as tlm
        self.tlm = tlm
        self.root = _tk_root()
        self.addCleanup(self.root.destroy)
        self.gui_root = SimpleNamespace(get_PH_mainGUI=lambda: None, reset_tracer_alarm=lambda: None)
        self.tm = tlm.ToplevelManager(self.gui_root)
        self.gui_root.toplevel_manager = self.tm
        root, built = self.root, []
        self.built = built

        class MH(tk.Toplevel):
            """ like MHWin: registers itself in the middle of the build, then the history row raises """
            fail = True

            def __init__(self, gui_root):
                super().__init__(root)
                built.append(self)
                gui_root.toplevel_manager.mh_window = self
                if MH.fail:
                    raise ValueError('not enough values to unpack (expected 3, got 1)')
                self.lifted = 0

            def lift(self):
                self.lifted += 1

            def destroy_win(self):
                self.withdraw()
        self.MH = MH
        patch = mock.patch.object(tlm, 'MHWin', MH)
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(tlm, 'core_call', lambda *a, **k: 0)
        patch.start()
        self.addCleanup(patch.stop)

    def test_failed_build_not_registered_and_gone(self):
        with mock.patch.object(self.tlm, 'logger') as log:
            self.tm.open_MH_win()
        self.assertIsNone(self.tm.mh_window)
        self.assertFalse(self.built[0].winfo_exists())
        self.assertIn('window mh not opened', log.error.call_args[0][0])
        self.MH.fail = False
        self.tm.open_MH_win()                           # the second click builds it again
        self.assertIs(self.tm.mh_window, self.built[1])
        self.tm.open_MH_win()                           # and the third lifts it
        self.assertEqual((len(self.built), self.built[1].lifted), (2, 1))

    def test_dead_window_forgotten_not_lifted(self):
        self.MH.fail = False
        self.tm.open_MH_win()
        tk.Toplevel.destroy(self.built[0])              # Tk destroyed it (or an old half-built one)
        self.tm.open_MH_win()
        self.assertEqual(len(self.built), 2)
        self.assertIs(self.tm.mh_window, self.built[1])

    def test_close_at_the_end_skips_a_dead_window(self):
        self.MH.fail = False
        self.tm.open_MH_win()
        tk.Toplevel.destroy(self.built[0])
        self.tm.destroy_win()                           # was TclError 'bad window path name'

    def test_open_window_guarded_too(self):
        root = self.root

        class Fails(tk.Toplevel):
            def __init__(self, gui_root):
                super().__init__(root)
                gui_root.toplevel_manager.wx_window = self
                raise KeyError('x')
        with mock.patch.dict(self.tlm.__dict__, {'WXWin': Fails}), mock.patch.object(self.tlm, 'logger') as log:
            self.tm.open_window('wx_win')
        self.assertIsNone(self.tm.wx_window)
        self.assertTrue(log.error.called)


if __name__ == '__main__':
    unittest.main()
