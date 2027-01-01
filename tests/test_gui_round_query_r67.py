import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 98 (200 ms bar, R67, KOORDINATION): a query a window reads in every round (gui/guiMain/ui_round.RoundQuery)
- the first read waits, later rounds give the last answer and ask again over query_async. The system schema
(gui/schema/sources.FacadeSource) reads schema.state, bbs.mailsrv_state and aprs.srv_status so: at 200 ms the
smoke waited 20 times for each. Real LocalClient and collector (tests/round_world); Tk-free.
Counter-check: on the base every tick of the schema waited three times."""
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.plain import freeze
from gui.guiMain import ui_access, ui_round
from gui.schema import sources as src
from log_assert import assert_no_logs
from round_world import RoundWorld


class _Patched(unittest.TestCase):
    """ ui_access patched: the tickets are in our hands """

    def setUp(self):
        self.owner = SimpleNamespace(ui_client=object())
        self.waited, self.sent, self.cancelled = [], [], []
        self.answer = {'rows': [1]}
        self.ticket_ok = True

        def query(owner, name, /, **args):
            self.waited.append((name, args))
            return dict(self.answer)

        def query_async(owner, name, done, /, **args):
            if not self.ticket_ok:
                return 0
            self.sent.append((name, args, done))
            return len(self.sent)
        for target, fnc in (('core_query', query), ('core_query_async', query_async),
                            ('core_query_cancel', lambda owner, ticket: self.cancelled.append(ticket))):
            patcher = mock.patch.object(ui_access, target, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.clock = [100.0]
        self.shown = []
        self.rq = ui_round.RoundQuery(self.owner, 'ft.rows', on_answer=self.shown.append,
                                      clock=lambda: self.clock[0], key='x')


class TestRoundQuery(_Patched):
    def test_first_waits_then_rounds(self):
        self.assertEqual(self.rq.get(), {'rows': [1]})
        self.assertEqual(self.waited, [('ft.rows', {'key': 'x'})])
        self.assertEqual(self.rq.get(), {'rows': [1]})        # the last answer, a round on the way
        self.assertEqual(self.rq.get(), {'rows': [1]})        # still on the way: not sent twice
        self.assertEqual([(n, a) for n, a, _d in self.sent], [('ft.rows', {'key': 'x'})])
        self.sent[0][2](True, '', freeze({'rows': [1, 2]}))
        self.assertEqual(self.shown, [{'rows': [1, 2]}])
        self.assertIs(type(self.shown[0]), dict)              # thawed: plain as from a network client
        self.assertEqual(self.rq.get(), {'rows': [1, 2]})
        self.assertEqual((len(self.waited), len(self.sent)), (1, 2))

    def test_failed_answer_none_and_text(self):
        self.rq.get()
        self.rq.get()
        self.sent[0][2](False, 'refused', None)
        self.assertEqual((self.rq.get(), self.rq.error), (None, 'refused'))
        self.sent[1][2](True, '', {'rows': []})
        self.assertEqual((self.rq.get(), self.rq.error), ({'rows': []}, ''))

    def test_lost_done_asked_again(self):
        self.rq.get()
        self.rq.get()
        self.clock[0] += ui_round.REFRESH_MAX_S
        self.rq.get()
        self.assertEqual((len(self.sent), self.cancelled), (2, [1]))
        self.sent[0][2](True, '', {'rows': ['old']})          # the old one comes late: dropped
        self.assertEqual((self.shown, self.rq.get()), ([], {'rows': [1]}))

    def test_close_cancels(self):
        self.rq.get()
        self.rq.get()
        self.rq.close()
        self.assertEqual(self.cancelled, [1])
        self.sent[0][2](True, '', {'rows': ['late']})
        self.assertEqual(self.shown, [])
        self.rq.get()
        self.assertEqual((len(self.waited), len(self.sent)), (1, 1))

    def test_without_query_async_waits_each_time(self):
        self.ticket_ok = False
        for _ in range(3):
            self.rq.get()
        self.assertEqual((len(self.waited), self.sent), (3, []))

    def test_without_owner_waits_each_time(self):
        rq = ui_round.RoundQuery(None, 'ft.rows', ask=lambda: 7)
        self.assertEqual([rq.get() for _ in range(3)], [7, 7, 7])
        self.assertEqual((rq.waited, self.sent), (3, []))

    def test_failed_first_read_waits_again(self):
        calls = []

        def ask():
            calls.append(1)
            if len(calls) == 1:
                raise RuntimeError('refused')
            return 5
        rq = ui_round.RoundQuery(self.owner, 'ft.rows', ask=ask)
        with self.assertRaises(RuntimeError):
            rq.get()
        self.assertEqual(rq.get(), 5)
        self.assertEqual((len(calls), self.sent), (2, []))


STATE = {'nodes': [], 'conns': [], 'header': {'call': 'MD2ABC'}}
MAIL = {'pop3': {'running': True, 'port': 10093, 'secret': 'x'}}
APRS = {'running': True, 'clients': 2, 'exposure': 'lan', 'other': 1}


class TestSchemaRounds(unittest.TestCase):
    def setUp(self):
        self.state = dict(STATE)
        self.world = RoundWorld(self, {'schema.state': lambda core: dict(self.state),
                                       'bbs.mailsrv_state': lambda core: MAIL,
                                       'aprs.srv_status': lambda core: APRS})
        self.source = src.FacadeSource(self.world.main.ui_client, self.world.main)

    def test_no_wait_then_rounds(self):
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.source()                           # A15 (N165, R83): the first tick asks, it waits for nothing
            self.assertEqual(self.world.waited, [])
            self.assertEqual(sorted(self.world.sent), ['aprs.srv_status', 'bbs.mailsrv_state', 'schema.state'])
            self.assertTrue(self.world.settle())
            first = self.source()
            self.assertEqual(first['mail'], {'pop3': {'running': True, 'port': 10093}})
            self.assertEqual(first['aprs_srv'], {'running': True, 'clients': 2, 'exposure': 'lan'})
            self.state['header'] = {'call': 'MD3ABC'}
            for _ in range(5):                      # five ticks: no wait, each asks once its round came back
                inp = self.source()
                self.assertTrue(self.world.settle())
            self.assertEqual(self.world.waited, [])
            self.assertEqual(sorted(set(self.world.sent)), ['aprs.srv_status', 'bbs.mailsrv_state', 'schema.state'])
            self.assertLessEqual(len(self.world.sent), 21)  # 7 ticks: at most one ask each per name
            self.assertEqual(self.source()['header'], {'call': 'MD3ABC'})   # the rounds bring the new state
            self.assertEqual(inp['mail'], first['mail'])

    def test_kept_answer_not_changed_by_the_reader(self):
        self.source()
        self.source()
        self.world.settle()
        inp = self.source()
        inp['header'] = 'changed'
        self.assertNotIn('mail', self.source._rounds['schema.state'].get())   # the round's own copy stays as is

    def test_refused_round_keeps_picture(self):
        self.source()
        self.state = None

        def refuse(core):
            raise PermissionError('not for you')
        from core.ui_port import queries
        queries.QUERIES['schema.state'].fnc = refuse
        self.source()
        self.world.settle()
        self.assertIsNone(self.source())                      # the failed round: the frame keeps its picture

    def test_without_owner_as_before(self):
        source = src.FacadeSource(self.world.main.ui_client)
        for _ in range(3):
            source()
        self.assertEqual((len(self.world.waited), self.world.sent), (9, []))

    def test_close(self):
        self.source()
        self.source()
        self.source.close()
        self.world.settle()
        self.assertTrue(all(rq._closed for rq in self.source._rounds.values()))

    def test_facade_source_has_the_owner(self):
        main = SimpleNamespace(get_ui_client=lambda: self.world.main.ui_client)
        self.assertEqual(sorted(src.facade_source(main)._rounds), sorted(src.ROUND_QUERIES))


if __name__ == '__main__':
    unittest.main()
