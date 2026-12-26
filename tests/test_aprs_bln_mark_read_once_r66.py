"""R66 (GUI-2 bug hunt): the APRS message window sends aprs.bulletins_mark_read one at a time. Opened and closed
quickly, a second window sent it while the first still waited and the core refused it ('not queued'). The mark
sits on the main GUI (windows come and go); job_done, a refusal at once or MARK_READ_WAIT_S free it."""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.aprs.guiAPRS_SMS import guiAPRS_msg_win as mw


class MarkReadOnceTest(unittest.TestCase):
    def setUp(self):
        self.gui = SimpleNamespace()
        self.sent = []                  # done callbacks of the commands sent
        self.job = 7
        mock.patch.object(mw.aprs_ui, 'main_gui', lambda _w: self.gui).start()
        mock.patch.object(mw.aprs_ui, 'call_then', self.call_then).start()
        self.clock = [100.0]
        mock.patch.object(mw.time, 'monotonic', lambda: self.clock[0]).start()
        self.addCleanup(mock.patch.stopall)

    def call_then(self, _win, name, done):
        self.assertEqual(name, 'aprs.bulletins_mark_read')
        self.sent.append(done)
        return self.job

    def mark(self):
        cls = self.win_cls()
        cls._mark_bulletins_read(object.__new__(cls))

    @staticmethod
    def win_cls():
        return next(v for v in vars(mw).values() if isinstance(v, type) and '_mark_bulletins_read' in vars(v))

    def test_second_window_waits_for_the_first(self):
        self.mark()
        self.mark()                                 # a second window while the first command waits
        self.assertEqual(len(self.sent), 1)
        self.sent[0](True, '')                      # job_done
        self.mark()
        self.assertEqual(len(self.sent), 2)

    def test_refused_at_once_frees_it(self):
        self.job = 0
        self.mark()
        self.mark()
        self.assertEqual(len(self.sent), 2)

    def test_lost_answer_frees_it_after_the_wait(self):
        self.mark()
        self.clock[0] += mw.MARK_READ_WAIT_S - 1
        self.mark()
        self.assertEqual(len(self.sent), 1)
        self.clock[0] += 2
        self.mark()
        self.assertEqual(len(self.sent), 2)


if __name__ == '__main__':
    unittest.main()
