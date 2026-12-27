import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 28 (KOORDINATION 26.12., R70): the QSO text of the shown channel keeps PARAM_MAX_QSO_LEN lines for every
kind of line. RX, TX and system lines cut it; PRP status lines (CLI-ESC status) did not, so a channel with
status lines only grew without a limit. Real Tk text, fake root; calls MD<n>xxx only. Needs a display."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import TAG_QSO_PRP_STATUS_RX
from gui.guiMain.guiMain_ChVars import ChVars
from gui.guiMain.frames import guiMain_QsoFrame as qf

LIMIT = 50


class TestPrpStatusLimit(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.ch = {1: ChVars(), 2: ChVars()}
        for v in self.ch.values():
            v.output_win, v.new_tags, v.output_win_tags = '', [], {}
        self.gui = SimpleNamespace(channel_index=1, ch_status_update=lambda: None,
                                   get_ch_var=lambda ch_index=0: self.ch[ch_index or 1])
        f = qf.QsoFrame.__new__(qf.QsoFrame)
        f._gui_root = self.gui
        f._qso_txt = tk.Text(self.root)
        f._scroller = mock.Mock(at_end=lambda: True,
                                cut_top=lambda n: f._qso_txt.delete('1.0', f'{n + 1}.0'))
        self.f = f
        p = mock.patch.object(qf, 'PARAM_MAX_QSO_LEN', LIMIT)
        p.start()
        self.addCleanup(p.stop)

    def lines(self) -> int:
        return int(self.f._qso_txt.index('end-1c').split('.')[0])

    def test_status_lines_of_the_shown_channel_are_cut(self):
        for n in range(3 * LIMIT):
            self.f._PRPstatus_to_qso_task(f'MD1PRP status {n}', 1, TAG_QSO_PRP_STATUS_RX)
        self.assertLessEqual(self.lines(), LIMIT + 1)
        self.assertIn(f'status {3 * LIMIT - 1}', self.f._qso_txt.get('end-2l', 'end'))

    def test_same_limit_as_system_lines(self):
        for n in range(3 * LIMIT):
            self.f.sysMsg_to_qso_task((f'MD1SYS {n}', 1))
        sys_lines = self.lines()
        self.f._qso_txt.delete('1.0', 'end')
        for n in range(3 * LIMIT):
            self.f._PRPstatus_to_qso_task(f'MD1PRP status {n}', 1, TAG_QSO_PRP_STATUS_RX)
        self.assertEqual(self.lines(), sys_lines)


if __name__ == '__main__':
    unittest.main()
