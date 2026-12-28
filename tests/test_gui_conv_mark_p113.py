"""
PRIO 113 (R75): the converse mark 'C' on a channel button (gui/guiMain/frames/guiMain_ChBtnFrame.py) from the
'conv' field of the core's channels snapshot (core/ui_port/queries._conn_row, cli/conv_detect.conv_state), over
the real snapshot code (CoreRowsClient). Counter check: a channel without converse has no mark. Calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.constant import CLI_TYP_CONVERSE
from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU
from cli.conv_detect import ConvDetect
from gui.guiMain.frames import guiMain_ChBtnFrame as cb
from test_gui_main_10qso import TkCase, _Gui


def conn(call, conv=''):
    c = SimpleNamespace(to_call_str=call, is_link=False, pipe=None, comp_link=None, call_unproven=False,
                        cli_type=CLI_TYP_CONVERSE if conv == 'here' else '', is_incoming_conn=conv == 'here')
    if conv == 'detected':
        det = ConvDetect()
        det.set_conv_station()
        c._conv_det = det
    return c


class TestTexts(unittest.TestCase):
    def test_texts(self):
        for key in cb.CONV_TIP_KEYS.values():
            row = STR_TABLE_QSOMENU[key]
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        self.assertNotEqual(STR_TABLE_QSOMENU['conv_mark_tip_detected'], STR_TABLE_QSOMENU['conv_mark_tip_here'])
        self.assertEqual(cb.conv_tip(''), '')
        self.assertEqual(cb.conv_tip('other'), '')


class TestConvMark(TkCase):
    def build(self, conns, width=1400):
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        top.geometry(f'{width}x40+0+0')
        frame = cb.ChBtnFrame(_Gui(conns), top)
        frame.pack(fill='x')
        frame.ch_btn_status_update()
        for _ in range(3):
            top.update()
        return top, frame

    def test_marks_and_tips(self):
        top, frame = self.build({2: conn('MD1AAA', 'detected'), 3: conn('MD2AAA', 'here'), 4: conn('MD3AAA')})
        self.assertEqual(frame.conv_mark_of(2), 'detected')
        self.assertEqual(frame.conv_mark_of(3), 'here')
        self.assertEqual(frame.conv_mark_of(4), '')                      # counter check: no converse
        self.assertEqual(frame.conv_mark_of(5), '')                      # no connection
        self.assertEqual(frame._tip_text(2), cb.conv_tip('detected'))
        self.assertEqual(frame._tip_text(3), cb.conv_tip('here'))
        self.assertEqual(frame._tip_text(4), '')
        label = frame._conv_marks[2][0]
        self.assertTrue(label.winfo_ismapped())
        self.assertEqual(label.cget('text'), cb.CONV_MARK)
        self.assertEqual(label.cget('bg'), cb.CONV_MARK_BG)
        self.assertEqual(frame.shown_text(2), 'MD1AAA')                  # the call text stays as it is

    def test_mark_goes(self):
        conns = {2: conn('MD1AAA', 'detected')}
        top, frame = self.build(conns)
        label = frame._conv_marks[2][0]
        conns[2]._conv_det.reset()
        frame.ch_btn_status_update()
        top.update()
        self.assertEqual(frame.conv_mark_of(2), '')
        self.assertFalse(label.winfo_ismapped())
        conns.clear()                                                   # the connection ends
        frame.ch_btn_status_update()
        self.assertEqual(frame.conv_mark_of(2), '')

    def test_click_on_mark_opens_channel(self):
        top, frame = self.build({6: conn('MD1AAA', 'detected')})
        seen = []
        frame._gui_root.switch_channel = seen.append
        frame._conv_marks[6][0].event_generate('<Button-1>')
        top.update()
        self.assertEqual(seen, [6])


if __name__ == '__main__':
    unittest.main()
