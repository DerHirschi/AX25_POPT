""" New BBS mail: send must not fail silently (Cleanup hunt r42, CLEANUP>BBS-12 via DEV-BBS). No Tk window. """
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from types import SimpleNamespace as NS
from unittest import mock

from gui.bbs_gui import guiBBS_newMSG as nm
from log_assert import assert_no_logs

W = nm.BBS_newMSG if hasattr(nm, 'BBS_newMSG') else None


class After:
    """ widget.after for SaveWatch without Tk: run() calls what is due """
    def __init__(self):
        self.due = []

    def after(self, _ms, fnc):
        self.due.append(fnc)

    def run(self, world=None, rounds=5):
        for _ in range(rounds):
            if world is not None:
                world.pump()
                if getattr(world, 'col', None) is not None:
                    world.col.drain()           # the Tk thread's drain: job_done.result of bbs.msg_save
            due, self.due = self.due, []
            for fnc in due:
                fnc()


def owner_of(test, world):
    """ what the window's owner has: the client and the collector that takes the slow queries' results
        (ui_access.core_query_then, R55 KOORDINATION>GUI-174) """
    from gui.guiMain.ui_events_tk import TkUiCollector
    world.col = TkUiCollector(NS(), world.core.ui_events)
    test.addCleanup(world.col.close)
    return NS(ui_client=world.client, ui_collector=world.col)


class TestSaveWatch(unittest.TestCase):
    """ Fern-GUI S2 order 6: the window's answer of bbs.msg_save is the bbs_msg_saved right before its job_done """

    def setUp(self):
        from test_bbs_ui_port_msg import MSG, World
        self.msg = MSG
        self.world = World(self)
        self.tk = After()
        self.owner = owner_of(self, self.world)
        self.watch = nm.SaveWatch(self.tk, self.owner)
        self.addCleanup(self.watch.close)
        self.got = []

    def done(self, ok, error, mid):
        self.got.append((ok, error, mid))

    def test_answer_with_the_mid(self):
        self.assertTrue(self.watch.msg_save(self.done, msg=self.msg, send=True))
        self.assertTrue(self.watch.busy)
        self.assertFalse(self.watch.msg_save(self.done, msg=self.msg))      # one at a time
        self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 41)])
        self.assertFalse(self.watch.busy)

    def test_an_earlier_save_of_another_window_is_not_ours(self):
        self.watch.msg_save(self.done, msg=self.msg)            # subscribed from now on
        self.tk.run(self.world)
        # another window's save (mid 42), not yet drained when the next start comes (the Tk loop drains later)
        import threading
        other = threading.Thread(target=self.world.core.ui_events.publish, args=('bbs_msg_saved',),
                                 kwargs={'mid': 42, 'sent': False})       # as the core's worker does
        other.start()
        other.join()
        self.world.bbs.new_msg = lambda struc: 0
        self.watch.msg_save(self.done, msg=self.msg)
        self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 41), (False, 'not saved', 0)])

    def test_the_mid_is_the_result_not_an_event(self):
        """ R55 (KOORDINATION>BBS-114): another window's bbs_msg_saved during the own job changes nothing """
        self.watch.msg_save(self.done, msg=self.msg)
        self.world.core.ui_events.publish('bbs_msg_saved', mid=99, sent=False)
        self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 41)])

    def test_template_save_by_the_result(self):
        """ R55 (KOORDINATION>BBS-115): the template's mid from job_done.result, another window's event ignored """
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        row = {'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'typ': 'P', 'subject': 's', 'msg': 't'}
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer):
            self.assertTrue(self.watch.template_save(self.done, row=row, mid=9))
            self.world.core.ui_events.publish('bbs_msg_saved', mid=99, sent=False)
            self.tk.run(self.world)
            writer.save_template.return_value = (False, 'not an own draft or template')
            self.watch.template_save(self.done, row=row, mid=9)
            self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 9), (False, 'not an own draft or template', 0)])

    @unittest.skipIf(W is None, 'window class renamed')
    def test_template_button_uses_the_slow_query(self):
        """ R55 (KOORDINATION>BBS-115): the button goes through template_save, the mid from the result """
        writer = mock.Mock()
        writer.save_template.return_value = (True, 9)
        var = lambda v: NS(get=lambda: v)
        w = NS(_save_watch=self.watch, _from_call_var=var('MD1USR'), _to_call_var=var('MD2ABC'),
               _msg_typ_var=var('P'), _subject_var=var('s'), _text=NS(get=lambda *a: 't\n'), _reply_msg={},
               winfo_exists=lambda: True, _getTabStr=lambda k: k, _remember_signature=lambda *_a, **_k: None,
               _tell_center=mock.Mock())
        with mock.patch('bbs.bbs_center_write.BbsCenterWrite', return_value=writer), \
                mock.patch.object(nm.messagebox, 'showinfo') as info:
            W._btn_save_template(w)
            self.tk.run(self.world)
        self.assertEqual((w._template_mid, info.call_count), (9, 1))
        w._tell_center.assert_called_once_with()                       # GCV-105: the open center shows it
        self.assertEqual(writer.save_template.call_args[0][0]['from_call'], 'MD1USR')

    def test_one_way_no_event_subscription(self):
        """ R55 (KOORDINATION>GUI-174 after BBS-115): both saves over core_query_then - the watch subscribes to
        nothing of its own, only the collector's result subscription exists """
        with mock.patch.object(self.world.client, 'subscribe', wraps=self.world.client.subscribe) as sub:
            self.watch.msg_save(self.done, msg=self.msg)
            self.tk.run(self.world)
            with mock.patch('bbs.bbs_center_write.BbsCenterWrite') as writer:
                writer.return_value.save_template.return_value = (True, 9)
                self.watch.template_save(self.done, row={'from_call': 'MD1USR', 'to_call': 'MD2ABC', 'typ': 'P',
                                                         'subject': 's', 'msg': 't'}, mid=9)
                self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 41), (True, '', 9)])
        self.assertEqual([c.kwargs.get('name') for c in sub.call_args_list], ['tk-results'])
        self.assertFalse(hasattr(self.watch, 'start') or hasattr(self.watch, '_on_event'))

    def test_not_queued_keeps_the_draft_mid(self):
        self.world.bbs.queued = False
        self.watch.msg_save(self.done, msg=self.msg, send=True)
        self.tk.run(self.world)
        self.assertEqual(self.got, [(False, 'not queued', 41)])

    def test_no_answer(self):
        now = [0.0]
        watch = nm.SaveWatch(self.tk, self.owner, clock=lambda: now[0])
        self.addCleanup(watch.close)
        watch.msg_save(self.done, msg=self.msg)
        self.tk.run()                                    # the core does not run the job
        self.assertEqual(self.got, [])
        now[0] = nm.SAVE_WAIT_S + 1
        self.tk.run()
        self.assertEqual(self.got, [(False, nm.NO_ANSWER, 0)])

    def test_no_client(self):
        from types import SimpleNamespace
        watch = nm.SaveWatch(self.tk, SimpleNamespace())
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertFalse(watch.msg_save(self.done, msg=self.msg))
        self.assertEqual(self.got, [(False, 'no connection to the core', 0)])

    def test_busy_client_saves_a_bit_later(self):
        """ the client's open slow queries are full (other windows): the save goes with the next poll """
        from core.ui_port.clients import MAX_OPEN_QUERIES
        for _ in range(MAX_OPEN_QUERIES):
            self.world.client.query('bbs.msg_save', msg=self.msg)       # another window's saves, not run yet
        from gui.guiMain import slow_takt
        with assert_no_logs(self, 'PoPT', 'WARNING'), mock.patch.object(slow_takt, 'BACKOFF_S', 0.0):  # no clock
            self.assertTrue(self.watch.msg_save(self.done, msg=self.msg, send=True))
            # GUI-192: with the main window's collector the beat (slow_takt) holds the save until the client has
            # room - a ticket of the beat; without it SaveWatch asks again itself (BUSY_JOB)
            self.assertTrue(self.watch.busy)
            self.tk.run(self.world)
        self.assertEqual(self.got, [(True, '', 43)])        # the others got 41 and 42: ours is its own result

    def test_closed_before_the_answer(self):
        self.watch.msg_save(self.done, msg=self.msg)
        self.watch.close()
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.tk.run(self.world)
        self.assertEqual(self.got, [])


def win(save=True, dest=True, busy=False, cc_add='', cc_msg=None):
    log = []
    w = NS(_save_watch=NS(busy=busy, start=lambda name, fnc, **a: log.append(('start', name, a)),
                          msg_save=lambda fnc, **a: log.append(('start', 'bbs.msg_save', a))),
           _save_msg=lambda with_signature=False: save, _dest_call_check=lambda *a: dest,
           _close=lambda: log.append('close'),
           _remember_sender=lambda _s: None,
           _save_draft=lambda fnc, send=False: log.append(('save', send)),
           _show_not_saved=lambda error='': log.append(('not saved', error)), winfo_exists=lambda: True,
           _cc_msg=lambda: cc_msg, _home_bbs_var=NS(get=lambda: 'AUTO'), _on_sent=None,
           _msg_data={'cc_add': cc_add}, _getTabStr=lambda k: k)
    w._on_cc_sent = lambda ok, error, mid: W._on_cc_sent(w, ok, error, mid)
    # PRIO 88 stage 5 (GUI-200): no files chosen - the text mail as before
    from gui.bbs_gui.attach_compose import AttachChoice
    w._attach, w._attach_busy, w._text_sent = AttachChoice(), False, False
    w._after_text = lambda: W._after_text(w)
    w._send_attach = lambda: log.append('attach')
    return w, log


@unittest.skipIf(W is None, 'window class renamed')
class TestSendButton(unittest.TestCase):
    """ Cleanup hunt r42 (CLEANUP>BBS-12) kept: a failed save or send is shown and the window stays; a failed CC is
        shown. Since Fern-GUI S2 order 6 the answer comes as _on_sent """

    def boxes(self, fnc, *args):
        with mock.patch.object(nm.messagebox, 'showerror') as err, \
                mock.patch.object(nm.messagebox, 'showwarning') as warn:
            fnc(*args)
        return err.call_count, warn.call_count

    def test_send_saves_and_queues_in_one_job(self):
        w, log = win()
        W._btn_send_msg(w)
        self.assertEqual(log, [('save', True)])

    def test_fields_missing_shown(self):
        w, log = win(save=False)
        W._btn_send_msg(w)
        self.assertEqual(log, [('not saved', '')])

    def test_address_warning_kept_as_draft(self):
        w, log = win(dest=False)
        W._btn_send_msg(w)
        self.assertEqual(log, [('save', False)])

    def test_busy_nothing(self):
        w, log = win(busy=True)
        W._btn_send_msg(w)
        self.assertEqual(log, [])

    def test_ok_closes(self):
        w, log = win()
        self.assertEqual(self.boxes(W._on_sent, w, True, '', 41), (0, 0))
        self.assertEqual(log, ['close'])

    def test_save_failed_is_shown_window_stays(self):
        w, log = win()
        self.assertEqual(self.boxes(W._on_sent, w, False, 'not saved', 0), (0, 0))
        self.assertEqual(log, [('not saved', 'not saved')])

    def test_send_failed_is_shown_window_stays(self):
        w, log = win()
        self.assertEqual(self.boxes(W._on_sent, w, False, 'not queued', 41), (1, 0))
        self.assertEqual(log, [])

    def test_cc_sent_as_second_job(self):
        w, log = win(cc_add='MD3ABC@MD3BBS.#NI.DEU.EU', cc_msg={'receiver': 'MD3ABC'})
        W._on_sent(w, True, '', 41)
        self.assertEqual(log, [('start', 'bbs.msg_save', {'msg': {'receiver': 'MD3ABC'}, 'mid': 0, 'send': True,
                                                           'home_bbs': 'AUTO'})])

    def test_cc_failed_is_shown(self):
        w, log = win(cc_add='MD3ABC')           # PN without a BBS: no CC job, the warning
        self.assertEqual(self.boxes(W._on_sent, w, True, '', 41), (0, 1))
        self.assertEqual(log, ['close'])


@unittest.skipIf(W is None, 'window class renamed')
class TestDraftReused(unittest.TestCase):
    def test_second_save_updates_the_same_draft(self):
        from test_bbs_ui_port_msg import World
        world = World(self)
        tk = After()
        var = lambda v: NS(get=lambda: v)          # noqa: E731
        w = NS(_from_call_var=var('MD1USR'), _to_call_var=var('ALL@EU'), _msg_typ_var=var('B'),
               _subject_var=var('Test'), _to_cc_call_var=var(''), _var_encoding=var('UTF-8'),
               _home_bbs_var=var('AUTO'), _text=NS(get=lambda a, b: 'Hallo\n'), _reply_msg={}, _draft_mid=0,
               _pms_cfg={'regio': 'EU', 'user': 'MD1BBS'}, _save_watch=nm.SaveWatch(tk, owner_of(self, world)))
        w._opened_draft_mid = lambda: W._opened_draft_mid(w)
        w._remember_signature = lambda *_a, **_k: None          # GUI-210: the chosen signature of the draft
        world.bbs.get_sv_msg_fm_BID = lambda mid: {'mid': mid, 'flag': 'E'}
        for _ in range(2):
            self.assertTrue(W._save_msg(w))
            W._save_draft(w, lambda ok, error, mid: None)
            tk.run(world)
        self.assertEqual([c[0] for c in world.bbs.calls], ['new', 'update'])
        self.assertEqual(world.bbs.calls[1][1]['mid'], 41)
        self.assertEqual(world.bbs.calls[0][1]['msg'], b'Hallo')

    def test_a_received_mail_is_never_overwritten(self):
        """ an answer or forward opened with a received mail's mid: no draft mid (the old window updated the
            outbox row with that number) """
        w = NS(_reply_msg={'mid': 5, 'flag': 'N'})
        self.assertEqual(W._opened_draft_mid(w), 0)
        w = NS(_reply_msg={'mid': 5, 'flag': 'E'})
        self.assertEqual(W._opened_draft_mid(w), 5)


@unittest.skipIf(W is None, 'window class renamed')
class TestDestCallCheckR46(unittest.TestCase):
    """ R46 (KOORDINATION>BBS-71): a bulletin without @BBS is a local bulletin and goes without a warning; a PN
    without a BBS with a dot gets one warning and is not sent """

    def check(self, typ, to_call, to_bbs):
        warned = []
        w = mock.MagicMock()
        w._msg_data = {'receiver': to_call, 'recipient_bbs': to_bbs, 'message_type': typ}
        w._to_call_warning = lambda: warned.append(1)
        return W._dest_call_check(w), len(warned)

    def test_bulletin_without_bbs_is_local(self):
        self.assertEqual(self.check('B', 'TEST', ''), (True, 0))

    def test_bulletin_with_distributor(self):
        self.assertEqual(self.check('B', 'TEST', 'WW'), (True, 0))

    def test_pn_without_bbs_one_warning(self):
        self.assertEqual(self.check('P', 'MD1ABC', ''), (False, 1))

    def test_pn_bbs_without_dot(self):
        self.assertEqual(self.check('P', 'MD1ABC', 'MD1BBS'), (False, 1))

    def test_pn_ok(self):
        self.assertEqual(self.check('P', 'MD1ABC', 'MD1BBS.EU'), (True, 0))

    def test_no_call(self):
        self.assertEqual(self.check('B', '', 'WW'), (False, 1))


if __name__ == '__main__':
    unittest.main()
