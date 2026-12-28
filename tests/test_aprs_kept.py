"""R68 (KOORDINATION, DEV-GUI/berichte/WARTESTELLEN_R67.md #2): the APRS windows no longer wait for the core in
the Tk thread - gui/aprs/aprs_kept.KeptAnswers, aprs_ui.kept / ask / query_async. Calls MD<n>xxx only."""
import ast
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.aprs import aprs_kept, aprs_ui
from gui.aprs.aprs_kept import KeptAnswers

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# the queries of the measurement (WARTESTELLEN_R67 #2): never asked waiting from an APRS window any more
NO_WAIT = {'aprs.telemetry', 'aprs.msg_pool', 'stats.cached', 'aprs.spooler', 'port_calls', 'aprs.bln_tx_list',
           'aprs.read_marks', 'aprs.tracer_rows', 'aprs.srv_status', 'aprs.filter_limited'}
FILES = [os.path.join('gui', 'guiMH', 'guiAPRS_be_tracer.py')]
# the old way, used only when query_async is not there (the WX tests patch this seam): (file, function)
OLD_WAY = {(os.path.join('gui', 'aprs', 'wx_stats_client.py'), '_query')}


class _Async:
    """ query_async of a client: the answers come when deliver() is called """
    def __init__(self):
        self.open = {}
        self.sent = []
        self.cancelled = []
        self._n = 0

    def ask_async(self, name, args, done):
        self._n += 1
        self.open[self._n] = (name, args, done)
        self.sent.append((name, args))
        return self._n

    def cancel(self, ticket):
        self.cancelled.append(ticket)
        self.open.pop(ticket, None)

    def deliver(self, value, ok=True):
        for ticket in sorted(self.open):
            _name, _args, done = self.open.pop(ticket)
            done(ok, '' if ok else 'boom', value)
            return
        raise AssertionError('nothing open')


class TestKept(unittest.TestCase):
    def setUp(self):
        self.now = [100.0]
        self.cl = _Async()
        self.waited = []
        self.kept = KeptAnswers(lambda name, **args: self.waited.append(name) or 'sync', self.cl.ask_async,
                                self.cl.cancel, clock=lambda: self.now[0])

    def test_first_read_does_not_wait(self):
        redraw = mock.Mock()
        self.assertEqual(self.kept.get('aprs.msg_pool', 'empty', redraw), 'empty')
        self.assertEqual(self.waited, [])
        self.cl.deliver({'message': [1]})
        redraw.assert_not_called()                  # R75: a paged table - the value after its empty last page
        self.cl.deliver({'message': []})
        redraw.assert_called_once_with()
        self.assertEqual(self.kept.get('aprs.msg_pool', 'empty', redraw), {'message': [1]})

    def test_same_answer_no_redraw(self):
        redraw = mock.Mock()
        self.kept.get('x', None, redraw)
        self.cl.deliver(5)
        self.kept.get('x', None, redraw)
        self.cl.deliver(5)
        self.assertEqual(redraw.call_count, 1)

    def test_one_on_the_way_and_one_more_after(self):
        self.kept.get('x')
        self.kept.get('x')
        self.kept.get('x')
        self.assertEqual(len(self.cl.sent), 1)
        self.cl.deliver(1)                          # reads came meanwhile: one more is sent
        self.assertEqual(len(self.cl.sent), 2)
        self.cl.deliver(2)
        self.assertEqual(len(self.cl.sent), 2)
        self.assertEqual(self.kept.get('x'), 2)

    def test_args_are_their_own_entry(self):
        self.kept.get('port_calls', None, None, port_id=1)
        self.kept.get('port_calls', None, None, port_id=2)
        self.assertEqual(self.cl.sent, [('port_calls', {'port_id': 1}), ('port_calls', {'port_id': 2})])

    def test_failed_answer_keeps_the_value(self):
        self.kept.get('x')
        self.cl.deliver(3)
        self.kept.get('x')
        with self.assertLogs('PoPT', 'WARNING'):
            self.cl.deliver(None, ok=False)
        self.assertEqual(self.kept.get('x'), 3)

    def test_lost_answer_sent_again(self):
        self.kept.get('x')
        self.now[0] += aprs_kept.REFRESH_MAX_S + 1
        self.kept.get('x')
        self.assertEqual(len(self.cl.sent), 2)
        self.assertEqual(self.cl.cancelled, [1])

    def test_without_query_async_the_old_way(self):
        kept = KeptAnswers(lambda name, **args: self.waited.append(name) or 'sync', None)
        redraw = mock.Mock()
        self.assertEqual(kept.get('x', None, redraw), 'sync')
        self.assertEqual(self.waited, ['x'])
        redraw.assert_not_called()

    def test_refused_async_the_old_way(self):
        kept = KeptAnswers(lambda name, **args: 'sync', lambda name, args, done: 0)
        self.assertEqual(kept.get('x'), 'sync')
        self.assertEqual(kept.asked, 1)

    def test_close_cancels(self):
        self.kept.get('x')
        self.kept.close()
        self.assertEqual(self.cl.cancelled, [1])

    def test_closed_window_does_not_stop_the_others(self):
        import tkinter as tk
        good = mock.Mock()
        self.kept.get('x', None, mock.Mock(side_effect=tk.TclError('gone')))
        self.kept.get('x', None, good)
        self.cl.deliver(1)
        good.assert_called_once_with()


from core.ui_port.client import UiClient    # noqa: E402


class _AsyncClient(UiClient):
    """ a UiClient with query_async (core.ui_port.async_tickets): the answers come in the collector's drain """
    origin = 'local'

    def __init__(self, answers):
        from core.ui_port.async_tickets import AsyncTickets
        self.answers = answers
        self.waiting_queries = []
        self.book = AsyncTickets(50)
        self.async_open = []

    def query(self, name, **args):
        self.waiting_queries.append(name)
        return self.answers.get(name)

    def query_async(self, name, args=None, done=None, owner=None):
        ticket = self.book.new(name, done, owner, 30.0)
        self.async_open.append((ticket, name))
        return ticket

    def cancel(self, ticket):
        self.book.cancel(ticket)

    def poll(self):
        return self.book.poll()

    def answer_all(self):
        while self.async_open:
            ticket, name = self.async_open.pop(0)
            self.book.answer(ticket, True, '', self.answers.get(name))


class TestUiHelpers(unittest.TestCase):
    """ with a real TkUiCollector (review N1): the answers come in its drain, as live """

    def setUp(self):
        from core.ui_port.events import UiEvents
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.client = _AsyncClient({'aprs.srv_status': {'running': True, 'clients': 2},
                                    'aprs.msg_pool': {'message': [], 'bulletin': []}})
        self.col = TkUiCollector(SimpleNamespace(), UiEvents())
        self.addCleanup(self.col.close)
        self.gui = SimpleNamespace(ui_client=self.client, ui_collector=self.col)
        self.win = SimpleNamespace(_root_win=self.gui)

    def deliver(self):
        self.client.answer_all()
        self.col.drain()

    def test_ask_shows_later_without_waiting(self):
        shown = []
        self.assertFalse(aprs_ui.ask(self.win, 'aprs.srv_status', shown.append))
        self.assertEqual((shown, self.client.waiting_queries), ([], []))
        self.deliver()
        self.assertEqual(shown, [{'running': True, 'clients': 2}])

    def test_kept_first_fill_without_waiting(self):
        redraw = mock.Mock()
        self.assertIsNone(aprs_ui.kept(self.win, 'aprs.msg_pool', None, redraw))
        self.deliver()
        redraw.assert_called_once_with()
        self.assertEqual(aprs_ui.kept(self.win, 'aprs.msg_pool'), {'message': [], 'bulletin': []})
        self.assertEqual(self.client.waiting_queries, [])

    def test_new_client_new_answers(self):
        aprs_ui.kept(self.win, 'aprs.msg_pool')
        self.deliver()
        self.gui.ui_client = other = _AsyncClient({})
        self.assertIsNone(aprs_ui.kept(self.win, 'aprs.msg_pool'))      # nothing of the old client's answers
        self.assertEqual(len(other.async_open), 1)

    def test_collector_without_poll_the_old_way(self):
        """ review N1: a stand-in collector without poll_client would never deliver: asked at once """
        self.gui.ui_collector = SimpleNamespace()
        self.assertEqual(aprs_ui.kept(self.win, 'aprs.msg_pool'), {'message': [], 'bulletin': []})
        self.assertEqual(self.client.waiting_queries, ['aprs.msg_pool'])
        self.assertEqual(aprs_ui.query_async(self.win, 'aprs.srv_status', lambda *a: None), 0)


class TestTelemetryCame(unittest.TestCase):
    def test_visible_list_follows_at_once(self):
        """ review B1: new telemetry redraws the visible telemetry list at once, not only with the 1-s tick """
        from gui.aprs.guiAPRS_Monitor.guiAPRSmon import AISmonitor
        win = SimpleNamespace(_quit=False, _refresh_stats_tab=mock.Mock(),
                              _detail=mock.Mock(pack_data={'from': 'MD2XYZ'}))
        AISmonitor._telemetry_came(win)
        win._refresh_stats_tab.assert_called_once_with()
        win._detail.show.assert_called_once_with({'from': 'MD2XYZ'})


class TestNoWaitingRead(unittest.TestCase):
    """ static: none of the measured queries is asked with the waiting aprs_ui.query from an APRS window """

    def _files(self):
        out = list(FILES)
        for folder, dirs, files in os.walk(os.path.join(ROOT, 'gui', 'aprs')):
            dirs[:] = [d for d in dirs if d != '__pycache__']
            out += [os.path.relpath(os.path.join(folder, f), ROOT) for f in files if f.endswith('.py')]
        return sorted(out)

    def test_measured_queries_not_waiting(self):
        bad = []
        for rel in self._files():
            if rel.endswith(os.path.join('gui', 'aprs', 'aprs_ui.py')):
                continue
            with open(os.path.join(ROOT, rel), encoding='utf-8') as fh:
                tree = ast.parse(fh.read())
            skip = set()
            for fnc in ast.walk(tree):
                if isinstance(fnc, ast.FunctionDef) and (rel, fnc.name) in OLD_WAY:
                    skip |= {id(n) for n in ast.walk(fnc)}
            for node in ast.walk(tree):
                if id(node) in skip:
                    continue
                if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                        and node.func.attr == 'query' and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == 'aprs_ui'):
                    continue
                names = [a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str)]
                if set(names) & NO_WAIT:
                    bad.append(f'{rel}:{node.lineno} {names}')
        self.assertEqual(bad, [], 'waiting aprs_ui.query of a measured query (use aprs_ui.kept / ask)')


if __name__ == '__main__':
    unittest.main()
