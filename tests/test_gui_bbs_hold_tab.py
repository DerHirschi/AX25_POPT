import cli  # noqa: F401  (import order: avoids circular imports)
"""Hold view helpers (gui/bbs_gui/bbs_MSGcenter_gui/hold_view.py; R41 held mails, sketch DEV-BBS SKIZZE_HELD_MAILS):
reason, result and action texts, body and time, the helper thread HoldRunner. The message center's hold folder
(gui/msgcenter) uses them; the old tab of gui/bbs_gui/bbs_MSGcenter_gui went with the old center (R56,
KOORDINATION>BBS-118)."""
import threading
import time
import unittest


class TestHelpers(unittest.TestCase):

    def get(self, key):
        return {'bbs_hold_r_rule': 'Regel {}', 'bbs_hold_r_passive_pn': 'mitgeh. PN', 'bbs_hold_r_old': 'alt',
                'bbs_hold_gui_done': '{action}: {count}', 'bbs_hold_gui_act_release': 'freigegeben',
                'bbs_hold_gui_unchanged': '{count} nicht geändert'}.get(key, key)

    def test_reason_text(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_text
        self.assertEqual(reason_text(self.get, 'rule', '3'), 'Regel 3')
        self.assertEqual(reason_text(self.get, 'rule', ''), 'Regel')
        self.assertEqual(reason_text(self.get, 'passive_pn'), 'mitgeh. PN')
        self.assertEqual(reason_text(self.get, 'old'), 'alt')

    def test_result_text_counts_the_unchanged(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import result_text
        self.assertEqual(result_text(self.get, 'release', ['a', 'b'], ['a', 'b']), 'freigegeben: 2')
        self.assertEqual(result_text(self.get, 'release', ['a', 'b', 'c'], ['a']),
                         'freigegeben: 1 · 2 nicht geändert')

    def test_log_action_hold_keeps_its_name(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import action_text
        self.assertEqual(action_text(self.get, 'release'), 'freigegeben')
        self.assertEqual(action_text(self.get, 'hold'), 'hold')
        self.assertEqual(action_text(self.get, ''), '')

    def test_body_and_time(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import body_text, fmt_ts
        self.assertEqual(body_text(b'a\r\nb\rc'), 'a\nb\nc')
        self.assertEqual(body_text(b'\xe4', 'latin-1'), '\xe4')
        self.assertEqual(fmt_ts(None), '')
        self.assertRegex(fmt_ts(time.time()), r'^\d\d\.\d\d\. \d\d:\d\d$')

    def test_runner_delivers_results_and_errors_in_poll(self):
        from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import HoldRunner
        runner = HoldRunner()
        self.addCleanup(runner.stop)
        got = []
        runner.submit(lambda: threading.current_thread().name, on_done=lambda r, e: got.append((r, e)))
        runner.submit(lambda: 1 / 0, on_done=lambda r, e: got.append((r, type(e))))
        end = time.time() + 3
        while len(got) < 2 and time.time() < end:
            runner.poll()
            time.sleep(0.01)
        self.assertEqual(got, [('BBSHoldGui', None), (None, ZeroDivisionError)])
        self.assertFalse(runner.busy)


if __name__ == '__main__':
    unittest.main()
