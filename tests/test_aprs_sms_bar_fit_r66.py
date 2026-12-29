"""R66 (GUI-2 fit check of all windows): the input bar of the APRS monitor's SMS tab (gui/aprs/guiAPRS_SMS_frame.py)
fits the monitor's right half at 1280x720 and 1536x810 in every GUI language - no scroll, no sub tab. In one row
(sender, port, path, ACK, entry, Send) it asked 200-280 px more than there is; now two rows: sender, port and
path on top, the text with ACK and Send below. Same widgets and variables as before. Calls MD<n>xxx only; needs a display."""
import cli  # noqa: F401  (test convention: import cli first)
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from aprs_ui_client import AprsUiClient, aprs_core, aprs_gui
from cfg.popt_config import POPT_CFG
from test_aprs_mon_window import _AIS, _Map
from fit_themes import each_theme  # noqa: E402


@each_theme      # GUI-2-101: every ttk theme, awdark/awlight where the host has them
class SmsBarFitTest(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        mock.patch('gui.aprs.guiAPRS_Monitor.guiAPRSmon.SafeTkinterMapView', _Map).start()
        # the layout only: the chat's own reload (aprs.msg_pool) is not part of it
        mock.patch('gui.aprs.guiAPRS_SMS_frame.APRSChatFrame.update_aprs_msg_frame', lambda _self: None).start()
        self.addCleanup(mock.patch.stopall)
        self.client = AprsUiClient(aprs_core(_AIS()), slow_jobs=True)
        self.gui = aprs_gui(self.client, main_win=self.root, text_size=10,
                            guiIcon=SimpleNamespace(get_aprs_icon_tab_16=lambda: {}, get_aprs_icon_tab_24=lambda: {}),
                            add_win_gc=lambda w: None, add_thread_gc=lambda t: None)
        mock.patch.object(self.gui.cfg_mirror, 'set_gui').start()
        self.lang = POPT_CFG.get_guiCFG_language()
        self.addCleanup(POPT_CFG.set_guiCFG_language, self.lang)

    def monitor(self):
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        mon = AISmonitor(self.gui)
        for _ in range(50):
            more = mon.tasker()
            self.client.deliver(self.gui)
            if not more and not self.client.slow_results:
                break
        self.root.update()
        return mon

    def sms_misfits(self, mon):
        from gui.gui_classes import guiCL_fit as F
        return [r for r in F.fit_report(mon) if 'aprschatframe' in str(r.get('where', ''))]

    def test_fits_in_every_language_at_both_sizes(self):
        for lang in range(11):
            with self.subTest(lang=lang):
                POPT_CFG.set_guiCFG_language(lang)
                mon = self.monitor()
                try:
                    self.assertEqual(self.sms_misfits(mon), [])
                finally:
                    tk.Toplevel.destroy(mon)

    def test_two_rows_same_widgets(self):
        from gui.aprs.guiAPRS_SMS_frame import APRSChatFrame
        mon = self.monitor()
        self.addCleanup(lambda: tk.Toplevel.destroy(mon))
        chat = next(w for w in _walk(mon) if isinstance(w, APRSChatFrame))
        bar = chat.entry.master
        rows = {}
        for w in bar.winfo_children():
            rows.setdefault(int(w.grid_info()['row']), []).append(type(w).__name__)
        self.assertEqual(rows, {0: ['Combobox', 'Combobox', 'Combobox'], 1: ['Checkbutton', 'Entry', 'Button']})
        self.assertIs(chat.path_combo.master, bar)
        for name in ('mycall_var', 'port_var', 'path_var', 'ack_var'):
            self.assertIsInstance(getattr(chat, name), tk.Variable)
        self.assertTrue(chat.entry.bind('<Return>'))
        self.assertFalse([w for w in _walk(chat) if isinstance(w, ttk.Notebook)])      # no sub tab


def _walk(widget):
    for child in widget.winfo_children():
        yield child
        yield from _walk(child)


if __name__ == '__main__':
    unittest.main()
