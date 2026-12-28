"""PRIO 126 (user 28.12., screenshot live): the window 'Report to the sysops of the boxes involved' - the PoPT icon
in its title bar, several boxes marked and sent ('Send marked'), after sending the list keeps its place and the mark
moves on to the box after the last one sent, no '…' placeholder in the footer. Over the real facade handlers as
test_route_audit_sysop_report.TestDialog. Invented calls (MD<n>xxx) only."""
import time
import tkinter as tk
import unittest
from unittest import mock

from tests.test_route_audit_sysop_report import FakeBBS, TestDialog


class TestReportDialogP126(TestDialog):

    def wait(self, dlg):
        end = time.monotonic() + 5.0
        while dlg._busy and time.monotonic() < end:
            dlg.update()
            time.sleep(0.02)

    def test_icon_set(self):
        with mock.patch('gui.route_audit.report_dlg.set_window_icon') as icon:
            dlg, _w = self.dialog()
        icon.assert_called_once_with(dlg)

    def test_marked_boxes_sent_and_the_mark_moves_on(self):
        bbs = FakeBBS()
        dlg, _w = self.dialog(bbs=bbs)
        boxes = list(dlg.box_list.get(0, tk.END))
        self.assertGreaterEqual(len(boxes), 3, boxes)
        self.assertEqual(str(dlg.box_list.cget('selectmode')), tk.EXTENDED)
        dlg.box_list.selection_clear(0, tk.END)
        dlg.box_list.selection_set(0)
        dlg.box_list.selection_set(1)
        dlg._show()
        self.assertEqual(str(dlg.send_one_btn.cget('state')), tk.NORMAL)
        asked = []
        self.assertTrue(dlg.send(all_=False, confirm=lambda text: asked.append(text) or True))
        self.wait(dlg)
        self.assertEqual(len(bbs.sent), 2)
        self.assertTrue(all(f'SYSOP@{b}' in asked[0] for b in boxes[:2]), asked)
        self.assertEqual(dlg.box_list.curselection(), (2,))            # on to the next box, not back to the top
        status = dlg.status.cget('text')
        self.assertIn('2', status)
        self.assertNotIn('…', status)

    def test_mark_kept_when_the_list_is_built_again(self):
        dlg, _w = self.dialog()
        dlg.box_list.selection_clear(0, tk.END)
        last = dlg.box_list.size() - 1
        dlg.box_list.selection_set(last)
        dlg.box_list.activate(last)
        dlg._fill()
        self.assertEqual(dlg.box_list.curselection(), (last,))

    # the inherited dialog tests run in test_route_audit_sysop_report
    test_preview_scope_and_fit = test_send_after_confirm_only = test_no_bbs_no_send = None
    test_auto_settings_saved_in_the_core = test_auto_counter_checks = None


if __name__ == '__main__':
    unittest.main()
