import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 99 (DW_EMPFANGSGUETE 7, KOORDINATION): the reception quality of a station in the user DB window, tab
"Stations", frame "Learned link parameters" - below the table for the chosen port one line with the level
median (range), n and the FX.25 share (texts of DEV-Direwolf's rx_quality_view, the same as in the MH cell) and the
level over time as a small line. Built from the reception samples rx_level / rx_fec of the peer_params record
(DEV-AX25). Counter checks: a record without reception samples (no Dire Wolf port) shows nothing of it; broken
samples are skipped, never an error.
P99 c: the hint "MD2ABC sends FX.25 / IL2P, own transmit is off" (rx_quality_view.fx25_hint / il2p_hint, the
port's own FEC transmit from ext.rx_own_fec, the IL2P count only in the live ext.rx_quality) with a button that
opens the setting of the port (gui/settings/port_open: settings page 'port', the port's tab, the field in sight) -
it never switches anything. Unknown own transmit, no answer, the transmit on: no hint. Calls invented (MD<n>xxx)."""
import tkinter as tk
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.UserDB import peer_rx_view as rxv
from UserDB import peer_params as pp
from tests import test_gui_userdb_peer_params as tp

T = {'dw_rxq_level': 'Receive level', 'dw_rxq_fx25': 'FX.25 share'}.get


def rx_record(levels, fecs=(), port=0):
    rec = pp.empty_record('MD2ABC', port, now=1000)
    rec['samples']['rx_level'] = [[v, 1.0, 1000 + i * 600, 0] for i, v in enumerate(levels)]
    rec['samples']['rx_fec'] = [[v, 1.0, 1000 + i * 600, 0] for i, v in enumerate(fecs)]
    return rec


class TestView(unittest.TestCase):
    def test_summary_in_the_shape_of_ext_rx_quality(self):
        rec = rx_record([50, 40, 60, 52], [1, 0, 0, 1])
        self.assertEqual(rxv.summary_of(rec), {
            'rx_level': {'med': 51.0, 'lo': 40, 'hi': 60, 'n': 4}, 'last_level': 52,
            'rx_fec': {'fx25_share': 0.5, 'n': 4}, 'last_fec': 1})
        self.assertEqual(rxv.line(rec, T), 'Receive level: 51 (40–60), n=4 · FX.25 share: 50 %, n=4')
        self.assertEqual(rxv.series(rec), [(1000, 50), (1600, 40), (2200, 60), (2800, 52)])

    def test_spark_line_lowest_at_the_bottom(self):
        pts = rxv.spark_points([(0, 40), (10, 60), (20, 50)], 100, 30, pad=0)
        self.assertEqual(pts, [0.0, 30.0, 50.0, 0.0, 100.0, 15.0])
        self.assertEqual(rxv.spark_points([(0, 50), (0, 50)], 100, 30, pad=0), [0.0, 15.0, 100.0, 15.0])
        self.assertEqual(rxv.spark_points([(0, 50)], 100, 30), [])

    def test_counter_check_no_reception_samples_nothing(self):
        rec = tp.record('MD2ABC', 0, rx=False)
        self.assertIsNone(rxv.summary_of(rec))
        self.assertEqual((rxv.line(rec, T), rxv.series(rec)), ('', []))
        for broken in (None, {}, {'samples': None}, {'samples': {'rx_level': [['x', 1, 2, 0], [5], None, [True, 1, 1, 0]]}}):
            self.assertIsNone(rxv.summary_of(broken), broken)
            self.assertEqual(rxv.series(broken), [])
        rec = rx_record([], [0, 0])                                 # FEC only: the share, no level row
        self.assertEqual(rxv.line(rec, T), 'FX.25 share: 0 %, n=2')


class TestHints(unittest.TestCase):
    FX = {'rx_fec': {'fx25_share': 0.5, 'n': 8}}            # 4 FX.25 frames >= 3
    IL = {'rx_il2p': {'n': 5, 'frames': 9}}

    def test_fx25_and_il2p_only_when_own_transmit_is_off(self):
        self.assertEqual(rxv.hints(self.FX, {'fx25tx': 0, 'il2ptx': -1}), [('fx25tx', 'dw_rxq_hint_fx25')])
        self.assertEqual(rxv.hints(dict(self.FX, **self.IL), {'fx25tx': 0, 'il2ptx': -1}),
                         [('fx25tx', 'dw_rxq_hint_fx25'), ('il2ptx', 'rxq_hint_il2p')])
        self.assertEqual(rxv.hints(dict(self.FX, **self.IL), {'fx25tx': 32, 'il2ptx': 0}), [])     # both on

    def test_counter_check_unknown_or_no_answer_no_hint(self):
        for own in (None, {}, {'fx25tx': None, 'il2ptx': None}, {'fx25tx': True, 'il2ptx': False}, 'x'):
            self.assertEqual(rxv.hints(dict(self.FX, **self.IL), own), [], own)
        self.assertEqual(rxv.hints(None, {'fx25tx': 0, 'il2ptx': -1}), [])
        self.assertEqual(rxv.hints({'rx_fec': {'fx25_share': 0.25, 'n': 8}}, {'fx25tx': 0}), [])   # 2 frames

    def test_live_over_the_record(self):
        rec = rx_record([50], [0, 0])
        self.assertEqual(rxv.merged({'rx_il2p': {'n': 4}, 'rx_level': None}, rec)['rx_il2p'], {'n': 4})
        self.assertEqual(rxv.merged(None, rec)['rx_fec'], {'fx25_share': 0.0, 'n': 2})
        self.assertIsNone(rxv.merged(None, None))


class TestOpenPortField(unittest.TestCase):
    def test_page_port_tab_and_field(self):
        from gui.settings import port_open
        tab = mock.Mock(focus_dw_field=mock.Mock(return_value=True))
        page = mock.Mock(show_port=mock.Mock(return_value=tab))
        win = mock.Mock(page=mock.Mock(return_value=page))
        with mock.patch('gui.wizard.core_link.open_settings_page', return_value=win) as open_page:
            self.assertTrue(port_open.open_port_field('main', 2, 'fx25tx'))
        open_page.assert_called_once_with('main', 'all_sett', 'port')
        page.show_port.assert_called_once_with(2)
        tab.focus_dw_field.assert_called_once_with('fx25tx')

    def test_counter_check_missing_steps_never_raise(self):
        from gui.settings import port_open
        with mock.patch('gui.wizard.core_link.open_settings_page', return_value=None):
            self.assertFalse(port_open.open_port_field('main', 2, 'fx25tx'))
        page = mock.Mock(show_port=mock.Mock(return_value=None))
        with mock.patch('gui.wizard.core_link.open_settings_page', return_value=NS(page=lambda _k: page)):
            self.assertFalse(port_open.open_port_field('main', 9, 'il2ptx'))       # no tab for that port
        with mock.patch('gui.wizard.core_link.open_settings_page', side_effect=tk.TclError('closing')):
            self.assertFalse(port_open.open_port_field('main', 2, 'fx25tx'))
        tab = NS()                                                                    # an older tab: no focus hook
        with mock.patch('gui.wizard.core_link.open_settings_page',
                        return_value=NS(page=lambda _k: NS(show_port=lambda _p: tab))):
            self.assertTrue(port_open.open_port_field('main', 2, 'fx25tx'))

    def test_hooks_of_the_settings(self):
        from gui.settings.guiPortSettings import PortSettingsWin
        from gui.settings.port_settings.tab import PortSetTab
        sel = []
        win = NS(_tab_list={1: NS(tab='t1')}, _tabControl=NS(select=sel.append))
        self.assertEqual(PortSettingsWin.show_port(win, 1).tab, 't1')
        self.assertEqual(sel, ['t1'])
        self.assertIsNone(PortSettingsWin.show_port(win, 3))
        focus = mock.Mock(return_value=True)
        self.assertTrue(PortSetTab.focus_dw_field(NS(_dw_view=NS(focus_field=focus)), 'il2ptx'))
        focus.assert_called_once_with('il2ptx')
        self.assertFalse(PortSetTab.focus_dw_field(NS(_dw_view=None), 'fx25tx'))
        self.assertFalse(PortSetTab.focus_dw_field(NS(_dw_view=NS()), 'fx25tx'))


class TestFrame(tp._Base):
    def test_line_and_time_course_of_the_chosen_port(self):
        self.store.records[self.call][1] = tp.record(self.call, 0)            # port 0 (shown first) with reception
        self.store.records[self.call][0] = tp.record(self.call, 1, rx=False)
        win = self.open()
        frame = win._peer_params_frame
        self.wait(frame)
        self.root.update()
        self.assertEqual(frame._port_var.get(), '0')
        self.assertIn('Receive level: ', frame._rx_var.get())
        self.assertIn('FX.25 share: 25 %, n=12', frame._rx_var.get())
        self.assertEqual(frame._rx_box.winfo_manager(), 'grid')
        self.assertTrue(frame._spark.find_withtag('rx_level'))
        self.assertIn(' – ', frame._spark_tip)
        frame._port_var.set('1')                                    # counter check: no reception samples there
        frame._show_port()
        self.assertEqual((frame._rx_var.get(), frame._rx_box.winfo_manager()), ('', ''))
        self.assertFalse(frame._spark.find_withtag('rx_level'))
        frame.show('')                                              # nothing chosen: nothing of it
        self.assertEqual(frame._rx_box.winfo_manager(), '')


class TestHintFrame(tp._Base):
    """ the frame on its own with stand-ins for the three ways (ext.rx_quality, ext.rx_own_fec, the setting) """

    def frame(self, rec, own, live=None):
        from gui.UserDB.guiUserDB_peer_params import GuiPeerParams
        self.asked, self.opened = [], []

        def read(_call, done):
            done(True, '', [rec])
            return 1

        def ask_live(call, port, done):
            self.asked.append(('live', call, port))
            done(True, '', live)
            return 2

        def ask_own(port, done):
            self.asked.append(('own', port))
            done(True, '', own)
            return 3
        frame = GuiPeerParams(self.root, read, 1, ask_live=ask_live, ask_own=ask_own,
                              open_setting=lambda port, field: self.opened.append((port, field)))
        frame.pack()
        frame.show('MD2ABC')
        self.root.update_idletasks()
        return frame

    def test_hint_and_button_open_the_setting(self):
        rec = rx_record([50, 52, 54, 55], [1, 1, 1, 0], port=2)
        frame = self.frame(rec, {'fx25tx': 0, 'il2ptx': -1}, live={'rx_il2p': {'n': 3}})
        self.assertEqual(frame._hint_var.get(), 'MD2ABC sends FX.25, own FX.25 transmit is off\n'
                                                'MD2ABC sends IL2P, own IL2P transmit is off')
        self.assertEqual(frame._hint_box.winfo_manager(), 'grid')
        frame._hint_btn.invoke()
        self.assertEqual(self.opened, [(2, 'fx25tx')])
        frame._show_port()                                      # the same port again: its own FEC not asked again
        self.assertEqual([a for a in self.asked if a[0] == 'own'], [('own', 2)])

    def test_counter_check_transmit_on_or_unknown_no_hint(self):
        rec = rx_record([50, 52, 54, 55], [1, 1, 1, 1], port=2)
        for own in ({'fx25tx': 16, 'il2ptx': -1}, {'fx25tx': None, 'il2ptx': None}, None):
            frame = self.frame(rec, own)
            self.assertEqual((frame._hint_var.get(), frame._hint_box.winfo_manager()), ('', ''), own)
            frame.destroy()
        frame = self.frame(rx_record([], [], port=2), {'fx25tx': 0})          # no reception samples: not asked
        self.assertEqual(self.asked, [])
        self.assertEqual(frame._hint_box.winfo_manager(), '')


if __name__ == '__main__':
    unittest.main()
