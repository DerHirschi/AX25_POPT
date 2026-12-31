"""
R65: a call taken from the node's answer ('*** Connected to BOX:CALL' after a short command) is marked unproven
(core/ui_port/chan_port.state_row 'call_unproven'): the channel button shows '?' after the call, kept when the
call is shortened, and its tooltip says why. Over the real snapshot code (CoreRowsClient: frozen rows of the
core), counter check with call_unproven False. Calls invented (MD<n>xxx).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace

from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU
from gui.guiMain.frames import guiMain_ChBtnFrame as cb
from test_gui_main_10qso import TkCase, _Gui


def conn(call, unproven):
    return SimpleNamespace(to_call_str=call, is_link=False, pipe=None, comp_link=None, call_unproven=unproven)


class TestFitKeepsMark(unittest.TestCase):
    def test_keep(self):
        class Font:
            @staticmethod
            def measure(text):
                return len(text) * 10
        self.assertEqual(cb.fit_text('MD1BBB?', Font, 100, keep='?'), 'MD1BBB?')
        self.assertEqual(cb.fit_text('MD1BBB-15?', Font, 60, keep='?'), 'MD1B…?')
        self.assertEqual(cb.fit_text('MD1BBB-15?', Font, 60), 'MD1BB…')          # counter check: without keep
        self.assertEqual(cb.fit_text('MD1BBB?', Font, 5, keep='?'), 'M?')

    def test_texts(self):
        row = STR_TABLE_QSOMENU['call_unproven_tip']
        self.assertEqual(len(row), 11)
        self.assertTrue(all(row))


class TestChannelButton(TkCase):
    def build(self, width, conns):
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry(f'{width}x40+0+0')
        frame = cb.ChBtnFrame(_Gui(conns), top)
        frame.pack(fill='x')
        frame.ch_btn_status_update()
        for _ in range(3):
            top.update()
        return top, frame

    def test_unproven_mark_and_tip(self):
        top, frame = self.build(1400, {3: conn('MD1AAA', True), 4: conn('MD2AAA', False)})
        self.assertEqual(frame.shown_text(3), 'MD1AAA?')
        self.assertEqual(frame._tip_text(3), cb.unproven_tip())
        self.assertEqual(frame.shown_text(4), 'MD2AAA')                  # counter check: proven
        self.assertEqual(frame._tip_text(4), '')

    def test_mark_stays_when_shortened(self):
        calls = {ch: conn(f'MD1B{ch:02d}-15', True) for ch in range(1, 11)}
        top, frame = self.build(536, calls)
        for ch in range(1, 11):
            btn = frame._con_btn_dict[ch][0]
            shown = frame.shown_text(ch)
            self.assertTrue(shown.endswith('?'), shown)
            self.assertLessEqual(tkfont.Font(font=btn.cget('font')).measure(shown), btn.winfo_width(), ch)
        if frame.shown_text(1) != 'MD1B01-15?':
            self.assertEqual(frame._tip_text(1), 'MD1B01-15?\n' + cb.unproven_tip())

    def test_mark_goes_when_proven(self):
        conns = {3: conn('MD1AAA', True)}
        top, frame = self.build(1400, conns)
        self.assertEqual(frame.shown_text(3), 'MD1AAA?')
        conns[3].call_unproven = False
        frame.ch_btn_status_update()
        top.update()
        self.assertEqual(frame.shown_text(3), 'MD1AAA')
        self.assertEqual(frame._tip_text(3), '')

    def test_mark_goes_when_free(self):
        """ GCV-74 (206-F): the connection of an unproven call ends - the free button and its tooltip say nothing
        of it any more """
        conns = {3: conn('MD1AAA', True)}
        top, frame = self.build(1400, conns)
        self.assertEqual(frame._tip_text(3), cb.unproven_tip())
        del conns[3]
        frame.ch_btn_status_update()
        top.update()
        self.assertEqual(frame.shown_text(3), '3')
        self.assertEqual(frame._tip_text(3), '')


if __name__ == '__main__':
    unittest.main()


class TestStatusLineName(TkCase):
    """ the name field of the QSO status line: '?' after the name while call_unproven, never wider than the name
        alone; the channel_detail answer of the real query, frozen as the client hands it over """

    def detail(self, unproven):
        from core.ui_port import chan_port
        from core.ui_port.plain import freeze, plain
        from core.ui_port.queries import QUERIES
        c = conn('MD1AAA', unproven)
        core = SimpleNamespace(get_all_connections=lambda: {1: c})
        return freeze(plain(QUERIES['channel_detail'].fnc(core, ch_id=1))), chan_port

    def bar(self, detail):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as bar
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        label = tk.Label(top, font=('Courier', 10, 'bold'))
        stub = SimpleNamespace(_gui_root=SimpleNamespace(channel_index=1, do_priv=None), _name_label=label, _unproven=False,
                               _set_status_click=lambda f: None, _toplevelMng=SimpleNamespace(open_ft_manager=None))
        for name in ('name', 'qth', 'loc', 'typ', 'sw', 'encoding', 'status'):
            setattr(stub, f'_stat_info_{name}_var', tk.StringVar(top))
        bar.ConnStatusBar._show_station_info(stub, detail)      # GUI-269: the answer of channel_detail
        return stub, label

    def test_unproven_name(self):
        detail, _cp = self.detail(True)
        self.assertIs(detail['call_unproven'], True)
        stub, label = self.bar(detail)
        shown = stub._stat_info_name_var.get()
        self.assertTrue(shown.endswith('?'), shown)
        font = tkfont.Font(font=label.cget('font'))
        self.assertLessEqual(font.measure(shown), font.measure('-------'))     # not wider than the name alone
        self.assertTrue(stub._unproven)

    def test_counter_check_proven(self):
        detail, _cp = self.detail(False)
        stub, _label = self.bar(detail)
        self.assertEqual(stub._stat_info_name_var.get(), '-------')
        self.assertFalse(stub._unproven)

    def test_long_name_keeps_width(self):
        from gui.guiMain.frames.guiMain_ConnStatusFrame import unproven_name
        font = tkfont.Font(root=self.root, font=('Courier', 10, 'bold'))
        for name in ('Hans', 'Maximilian-Alexander', '-------'):
            shown = unproven_name(name, font)
            self.assertTrue(shown.endswith('?'))
            self.assertLessEqual(font.measure(shown), font.measure(name), name)
