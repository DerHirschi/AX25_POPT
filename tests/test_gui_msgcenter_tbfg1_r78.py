"""R78 TB-FG-1 rest (DEV-TestBBS, the remote GUI on a slow link): the message center's FIRST reads go over
query_async as well - the Tk thread never waits for the network, the window says 'loading ...' until the answers
came - and no Tk step takes more than 100 ms with x20 data (20 times the rubrics, partners and mails of a busy
station). A stand-in client: query_async answers in its poll() (the collector's drain); its plain query fails the
test for a center read. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import itertools
import time
import unittest
from unittest import mock

import bbs.bbs_ui_port_center  # noqa: F401  (registers the center's names)
import bbs.bbs_ui_port_msg  # noqa: F401  (bbs.compose_cfg)
from test_gui_msgcenter_port import Collector, PortClient, _registered

STEP_MAX_S = 0.1            # the order: no Tk step over 100 ms
X20 = 20
READS = ('bbs.folders', 'bbs.msg_list', 'bbs.msg_read', 'bbs.rubrics', 'bbs.queue_partners', 'bbs.route_why',
         'bbs.center_status', 'bbs.compose_cfg')


class AsyncCollector(Collector):
    """ TkUiCollector as far as the center needs it: poll_client (an answer of query_async reaches the window) """
    poll_client = None


class AsyncClient(PortClient):
    """ query_async: a ticket now, done(ok, error, value) in poll(); a plain query of a center read is the old wait """

    def __init__(self, facade, **kw):
        super().__init__(facade, **kw)
        self.collector = AsyncCollector()
        self.asked, self.out, self.cancelled = [], {}, []
        self._tickets = itertools.count(1)
        self.hold = False           # answers wait (a slow link) until hold goes off

    def query(self, name, /, **a):
        if name in READS:
            raise AssertionError(f'{name}: asked the waiting way in the Tk thread')
        return super().query(name, **a)

    def query_async(self, name, args=None, done=None, owner=None):
        ticket = next(self._tickets)
        self.asked.append(name)
        self.out[ticket] = (name, dict(args or {}), done)
        return ticket

    def cancel(self, ticket):
        self.cancelled.append(ticket)
        self.out.pop(ticket, None)

    def poll(self):
        if self.hold:
            return 0
        out, self.out = self.out, {}
        for name, a, done in out.values():
            if name in self.fail:
                done(False, self.fail[name], None)
            else:
                done(True, '', self.answer(name, a))
        return len(out)


def x20_facade():
    """ the small mailbox of test_gui_msgcenter_window, its lists 20 times as long """
    from test_gui_msgcenter_window import FakeFacade

    class Big(FakeFacade):
        def rubrics(self):
            return [{'rubric': f'RUB{n:03d}', 'count': n % 50 + 1} for n in range(10 * X20)]

        def queue_partners(self):
            return [{'partner': f'MD{n % 9 + 1}B{n:02d}', 'count': n % 7 + 1} for n in range(5 * X20)]

        def status(self):
            return {'new': 40 * X20, 'queue': 30 * X20, 'active': 1, 'hold': 2, 'fwd_on': True}

        def list(self, folder, before_id=None, limit=50, rubric=None, partner=None, query=None):
            top = 1000 * X20 if before_id is None else int(before_id) - 1
            items = [{'mid': top - i, 'bid': f'{top - i}_MD2BBS', 'typ': 'P', 'from_call': f'MD{i % 9 + 1}ABC',
                      'from_bbs': 'MD2BBS', 'to_call': 'MD1HST', 'to_bbs': '',
                      'subject': f'Betreff {top - i} '.encode() * 4, 'size': 100 + i,
                      'time': '2026-12-23 18:04:00', 'new': bool(i % 3)} for i in range(min(limit, top))]
            return {'items': items, 'next': top - len(items) or None, 'total': 1000 * X20}
    return Big(None)


class TestFirstReadAsync(unittest.TestCase):
    def setUp(self):
        import test_gui_msgcenter_window as tw
        self.base = tw._Base('open')
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.client = AsyncClient(x20_facade())
        self.base.root_win.ui_client = self.client
        self.base.root_win.ui_collector = self.client.collector
        self.client.collector.poll_client = self.client
        self.steps = []
        self.base.pump_hooks = [self.timed_poll]
        for target in ('bbs.bbs_center_facade.BbsCenterRead', 'bbs.bbs_center_facade.BbsCenterWrite'):
            p = mock.patch(target, side_effect=AssertionError('old facade'))
            p.start()
            self.addCleanup(p.stop)

    def timed_poll(self):
        """ the collector's drain: one Tk step per answer round, timed """
        t0 = time.perf_counter()
        n = self.client.poll()
        if n:
            self.steps.append(time.perf_counter() - t0)

    def make(self):
        from gui.msgcenter.center_win import MessageCenter
        win = MessageCenter(self.base.root_win)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy_win())
        return win

    def test_opens_with_loading_and_never_waits(self):
        self.client.hold = True
        win = self.make()
        win.update()
        loading = win._getTabStr('mc_loading')
        self.assertEqual(win._status.cget('text'), loading)
        self.assertEqual(win._count_label.cget('text'), loading)
        self.assertEqual(win._list.get_children(), ())
        self.assertIn('bbs.folders', self.client.asked)
        self.assertTrue(win.busy)
        self.client.hold = False
        self.base.pump(win)
        self.assertNotEqual(win._status.cget('text'), loading)
        self.assertTrue(win._tree.exists('rubric:RUB000') and win._tree.exists('partner:MD1B99'))     # MAX_RUBRICS shown
        self.assertEqual(len(win._list.get_children()), 50)
        self.assertEqual([n for n, _a in self.client.queries if n in READS], [])

    def test_no_tk_step_over_100_ms_with_x20(self):
        win = self.make()
        self.base.pump(win)
        win._refresh_tree()                     # the 5 s refresh with everything known
        self.base.pump(win)
        win._list.selection_set('0')
        self.base.pump(win)
        t0 = time.perf_counter()
        win.update()
        self.steps.append(time.perf_counter() - t0)
        self.assertTrue(self.steps)
        self.assertLess(max(self.steps), STEP_MAX_S, [round(s, 3) for s in self.steps])

    def test_a_late_answer_after_close_calls_nothing(self):
        self.client.hold = True
        win = self.make()
        win.update()
        facade = win._facade
        win.destroy_win()
        self.assertTrue(self.client.cancelled)          # the open tickets are given back
        self.client.hold = False
        self.client.poll()
        self.assertFalse(facade.busy)

    def test_a_refusal_says_why(self):
        self.client.fail = {'bbs.folders': 'limit 1..200', 'bbs.msg_list': 'limit 1..200'}
        win = self.make()
        self.base.pump(win)
        no_data = win._getTabStr('mc_no_data')
        self.assertEqual(win._status.cget('text'), f'{no_data} (limit 1..200)')
        self.assertEqual(win._count_label.cget('text'), no_data)


class TestPortReadAsync(unittest.TestCase):
    """ PortRead alone (Tk-free): the query_async way, the time-out gives its ticket back """

    def setUp(self):
        from test_gui_msgcenter_port import Widget, owner
        reg = _registered()
        reg.start()
        self.addCleanup(reg.stop)
        self.client = AsyncClient(x20_facade())
        own = owner(self.client)
        self.client.collector.poll_client = self.client
        from gui.msgcenter import port_model as pm
        self.pm = pm
        self.widget = Widget()
        self.read = pm.PortRead(own, self.widget)
        self.got = []

    def done(self, answer, error):
        self.got.append((answer, error))

    def test_one_at_a_time_over_query_async(self):
        self.read.rubrics(self.done)
        self.read.status(self.done)
        self.assertEqual(self.client.asked, ['bbs.rubrics'])
        self.client.poll()
        self.assertEqual(self.client.asked, ['bbs.rubrics', 'bbs.center_status'])
        self.client.poll()
        self.assertEqual(len(self.got), 2)
        self.assertFalse(self.read.busy)

    def test_time_out_cancels_the_ticket(self):
        self.client.hold = True
        self.read.rubrics(self.done)
        self.widget.fire()
        self.assertEqual(self.got, [(None, self.pm.NO_ANSWER)])
        self.assertEqual(self.client.cancelled, [1])

    def test_not_sent_is_no_answer_not_the_old_way(self):
        with mock.patch.object(self.client, 'query_async', return_value=0):
            self.read.rubrics(self.done)
        self.assertEqual(self.got, [(None, self.pm.NO_ANSWER)])
        self.assertEqual(self.client.queries, [])


if __name__ == '__main__':
    unittest.main()
