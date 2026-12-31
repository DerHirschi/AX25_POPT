"""
KOORDINATION>GUI-2-179 (live 31.12. 01:02-02:25+: about 56 refusals a minute 'aprs.read_mark: not queued (the same
command still waits ...)'): the APRS message window marked its conversation with 'now' at every redraw - every redraw
a command, the job queue (one waiting aprs.read_mark per client) refused the next one. Now gui/aprs/aprs_read_marks
sends a mark only when it is newer than the one sent, one at a time; a newer mark meanwhile is sent once after the
answer; a refusal that stays (remote login: local only) sends nothing again; the window marks its newest message.
Local: the real job queue (core.ui_port fake core) - 100 redraws give one command, none refused. Counter-check: the old
CoreReadMarks sent every mark (100 calls). Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.aprs import aprs_read_marks as rm
from tests.log_assert import assert_no_logs

KEY = ('MD9OWN', 'MD1AAA')


class _Calls:
    """ aprs_ui.call_then_try as the queue answers: a job id, done(ok, err) kept for the test """

    def __init__(self, test, why=''):
        self.sent, self.done, self.why = [], [], why
        p = mock.patch.object(rm.aprs_ui, 'call_then_try', self)
        p.start()
        test.addCleanup(p.stop)

    def __call__(self, win, name, done, **args):
        if self.why:
            self.sent.append(('refused', args))
            return 0, self.why
        self.sent.append((name, args))
        self.done.append(done)
        return len(self.sent), ''


class TestNoFlood(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]             # the marks' since: before every mark of the tests
        self.marks = rm.CoreReadMarks(SimpleNamespace(), clock=lambda: self.now[0])
        p = mock.patch.object(rm.aprs_ui, 'kept', lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)

    def test_hundred_marks_without_change_send_once(self):
        calls = _Calls(self)
        for _ in range(100):
            self.marks.refresh()
            self.marks.mark(KEY, 500.0)
        self.assertEqual(len(calls.sent), 1)
        calls.done[0](True, '')
        for _ in range(100):
            self.marks.mark(KEY, 500.0)
        self.assertEqual(len(calls.sent), 1)

    def test_newer_while_waiting_sent_once_after_the_answer(self):
        calls = _Calls(self)
        self.marks.mark(KEY, 500.0)
        for ts in (510.0, 520.0, 530.0):
            self.marks.mark(KEY, ts)
        self.assertEqual(len(calls.sent), 1)
        self.assertEqual(self.marks.until(KEY), 530.0)          # counts here at once
        calls.done[0](True, '')
        self.assertEqual([a['ts'] for _n, a in calls.sent], [500.0, 530.0])
        calls.done[1](True, '')
        self.marks.refresh()
        self.assertEqual(len(calls.sent), 2)

    def test_other_conversation_waits_its_turn(self):
        calls = _Calls(self)
        self.marks.mark(KEY, 500.0)
        self.marks.mark(('MD9OWN', 'MD2BBB'), 600.0)
        self.assertEqual(len(calls.sent), 1)
        calls.done[0](True, '')
        self.assertEqual(calls.sent[1][1], {'own': 'MD9OWN', 'peer': 'MD2BBB', 'ts': 600.0})

    def test_lost_answer_sent_again_after_flight_max(self):
        calls = _Calls(self)
        self.marks.mark(KEY, 500.0)
        self.marks.refresh()
        self.assertEqual(len(calls.sent), 1)
        self.now[0] += rm.FLIGHT_MAX_S + 1
        self.marks.refresh()
        self.assertEqual([a['ts'] for _n, a in calls.sent], [500.0, 500.0])

    def test_not_queued_kept_and_sent_with_the_next_refresh(self):
        calls = _Calls(self, why="aprs.read_mark: not queued (the same command still waits, queue full or shutdown)")
        self.marks.mark(KEY, 500.0)
        calls.why = ''
        self.marks.refresh()
        self.assertEqual([n for n, _a in calls.sent], ['refused', 'aprs.read_mark'])
        self.assertEqual(self.marks.off, '')

    def test_remote_local_only_refused_once_then_nothing(self):
        from core.ui_port.net_admin import LOCAL_TEXT
        calls = _Calls(self, why=f'aprs.read_mark: {LOCAL_TEXT}')
        for ts in range(100):
            self.marks.refresh()
            self.marks.mark(KEY, 500.0 + ts)
        self.assertEqual(len(calls.sent), 1)
        self.assertEqual(self.marks.until(KEY), 599.0)          # the marks still count in this GUI
        self.assertTrue(self.marks.off)


class TestLocalQueue(unittest.TestCase):
    """ the real command and job queue of the core (fake core, LocalClient), no core round between the redraws as
    in the live log: before the fix the second redraw was 'not queued' """

    def setUp(self):
        from ax25aprs import aprs_read_marks
        from ax25aprs import aprs_ui_port  # noqa: F401  (registers aprs.read_mark)
        from ax25aprs.aprs_msg_side import ReadMarks
        from tests.test_ui_port_s2_facade import fake_core
        from core.ui_port.client import LocalClient
        self.core = fake_core()
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core_marks = ReadMarks(since=50.0)
        p = mock.patch.object(aprs_read_marks, 'READ_MARKS', self.core_marks)
        p.start()
        self.addCleanup(p.stop)
        client = LocalClient(self.core)
        self.gui = SimpleNamespace(ui_client=client, get_ui_client=lambda: client,
                                   ui_collector=SimpleNamespace(job_waiters={}))
        self.win = SimpleNamespace(_root_win=self.gui)
        p = mock.patch('gui.aprs.aprs_ui.main_gui', lambda win: self.gui)
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch.object(rm.aprs_ui, 'kept', lambda *a, **k: None)
        p.start()
        self.addCleanup(p.stop)

    def test_hundred_redraws_one_command_none_refused(self):
        marks = rm.CoreReadMarks(self.win)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            for _ in range(100):
                marks.refresh()
                marks.mark(KEY, 500.0)
            self.core.ui_jobs.run_fast()
        self.assertEqual(self.core_marks.until(KEY), 500.0)
        self.assertEqual(marks.off, '')


class TestWindowMarksNewest(unittest.TestCase):
    def test_fill_thread_marks_the_newest_message_not_now(self):
        from gui.aprs.guiAPRS_SMS import guiAPRS_msg_win as mw
        got = []
        win = SimpleNamespace(_conv_key=KEY, _read_until=SimpleNamespace(mark=lambda k, ts=None: got.append(ts)),
                              _station_ais=lambda: None, _own_calls=(), _spooled=lambda: ())
        bubbles = [{'ts': 300.0}, {'ts': 700.0}, {'ts': 0}]
        with mock.patch.object(mw, 'thread', return_value=bubbles), \
                mock.patch.object(mw, 'retry_params', return_value=(0, 0, 3)):
            try:
                mw.APRSMessageWindow._fill_thread(win, [])
            except AttributeError:
                pass                    # the rest draws in Tk widgets the stand-in does not have
        self.assertEqual(got, [700.0])


if __name__ == '__main__':
    unittest.main()
