import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R69 (KOORDINATION, Rueckfall-Auftrag): no synchronous fall-back after a query_async that was not sent.

Before, about twenty places in gui/ asked the core the old way - in the Tk thread, waiting - when
ui_access.core_query_async gave 0 ("the caller asks the old way"); 0 came from the client's bound of 32 open
tickets (smoke R69: a window sending more than 32 queries at once). core_query_async now goes through the
collector's gate (gui/guiMain/async_gate.py): staggered below the bound, sent again after a refusal (bounded), done
always follows. With the main window's collector it never gives 0, so no caller reaches its "old way" branch in
the GUI; 0 is left only where no asynchronous way exists at all (no client, a client without query_async, no
collector - the test stand-ins), and there the old way is the only way.

The structure checks (AST, every module of gui/):
  * no query_async of a client past the gate: only ui_access (and the gate) call a client's query_async; the
    wrappers aprs_ui.query_async / core_link.query_async go through ui_access. KNOWN_BYPASS lists the one place
    with a ticket book of its own (security window, job way on refusal - no waiting), nothing new may join;
  * core_query_async keeps the gate: with a collector that has one it is asked, a refusing client gives a ticket.
Plus the gate's behaviour: staggering, retry, bounded, never a done inside ask, lost client, dead widget."""
import ast
import os
import unittest
from types import SimpleNamespace

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GATE_MODULES = {os.path.join('gui', 'guiMain', 'ui_access.py'), os.path.join('gui', 'guiMain', 'async_gate.py')}
WRAPPERS = {'ui_access', 'aprs_ui', 'core_link'}      # x.query_async(...) of these modules goes through ui_access
KNOWN_BYPASS = {os.path.join('gui', 'security', 'core_link.py')}   # own ticket book; its refusal takes the job way


def bypasses_in(tree, path) -> list:
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            f = node.func
            if isinstance(f, ast.Attribute) and f.attr == 'query_async':
                if not (isinstance(f.value, ast.Name) and f.value.id in WRAPPERS):
                    found.append(f'{path}:{node.lineno} a client\'s query_async called past the gate')
            elif isinstance(f, ast.Name) and f.id == 'getattr' and len(node.args) >= 2 \
                    and any(isinstance(c, ast.Constant) and c.value == 'query_async' for c in ast.walk(node.args[1])):
                found.append(f'{path}:{node.lineno} getattr(client, \'query_async\') past the gate')
    return found


def scan(root=os.path.join(ROOT, 'gui')) -> list:
    found = []
    for dirpath, _dirs, files in os.walk(root):
        for name in files:
            if not name.endswith('.py'):
                continue
            path = os.path.join(dirpath, name)
            rel = os.path.relpath(path, ROOT)
            if rel in GATE_MODULES or rel in KNOWN_BYPASS:
                continue
            with open(path, encoding='utf-8') as f:
                found += bypasses_in(ast.parse(f.read(), path), rel)
    return found


class TestNoBypass(unittest.TestCase):
    def test_no_query_async_past_the_gate(self):
        self.assertEqual(scan(), [], 'query_async of a client past ui_access.core_query_async: a refusal there '
                                     'gives 0 and the caller asks the old way - ask through ui_access')

    def test_known_bypass_still_there(self):
        for rel in KNOWN_BYPASS:            # gone: take it out of KNOWN_BYPASS (the list only shrinks)
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                self.assertTrue(bypasses_in(ast.parse(f.read()), rel), rel)

    def test_counter_check_a_bypass_is_found(self):
        src = """
def a(self):
    return self._client.query_async('x', {}, done)
def b(client):
    fnc = getattr(client, 'query_async', None)
def c(client, how):
    fnc = getattr(client, 'query_async' if how == 'query' else 'call_async', None)
def ok(win):
    ui_access.core_query_async(win, 'x', done)
    aprs_ui.query_async(win, 'x', done)
    core_link.query_async(win, 'x', done)
"""
        found = bypasses_in(ast.parse(src), 'x.py')
        self.assertEqual([f.split(':')[1].split()[0] for f in found], ['3', '5', '7'])

    def test_core_query_async_asks_the_gate(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'ui_access.py'), encoding='utf-8') as f:
            tree = ast.parse(f.read())
        fnc = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'core_query_async')
        calls = {n.func.attr for n in ast.walk(fnc) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)}
        self.assertIn('ask', calls)                                     # gate.ask(...)


class _Client:
    origin = 'local'

    def __init__(self, refuse=0, room=1000):
        self.refuse, self.room = refuse, room
        self.sent, self.open, self.cancelled = [], {}, []
        self._n = 0

    def query_async(self, name, args, done, owner=None):
        if self.refuse:
            self.refuse -= 1
            return 0
        if len(self.open) >= self.room:
            return 0
        self._n += 1
        self.sent.append(name)
        self.open[self._n] = done
        return self._n

    def answer(self, ticket=None, ok=True, value='v'):
        ticket = ticket or next(iter(self.open))
        self.open.pop(ticket)(ok, '', value)

    def cancel(self, ticket):
        self.cancelled.append(ticket)
        self.open.pop(ticket, None)


class TestAsyncGate(unittest.TestCase):
    def gate(self):
        from gui.guiMain.async_gate import AsyncGate
        self.now = [100.0]
        return AsyncGate(clock=lambda: self.now[0], known=lambda name: name != 'nope.x')

    def test_staggered_below_the_bound(self):
        from gui.guiMain import async_gate
        g, c, got = self.gate(), _Client(room=32), []
        for i in range(40):
            self.assertGreater(g.ask(c, None, 'w', f'q.{i}', {}, lambda ok, e, v, i=i: got.append((i, ok))), 0)
        self.assertEqual(len(c.sent), async_gate.width('local'))        # 28: four places left free
        self.assertEqual(g.waiting, 40 - async_gate.width('local'))
        self.assertEqual(got, [])                                       # never a done inside ask
        for _ in range(40):
            c.answer()
            g.pump()
        self.assertEqual(sorted(i for i, _ok in got), list(range(40)))  # each exactly once, all came
        self.assertTrue(all(ok for _i, ok in got))
        self.assertEqual(c.sent, [f'q.{i}' for i in range(40)])         # in the order asked

    def test_refused_sent_again_then_given_up(self):
        from gui.guiMain import async_gate
        g, c, got = self.gate(), _Client(refuse=2), []
        g.ask(c, None, 'w', 'q.a', {}, lambda ok, e, v: got.append((ok, v)))
        self.assertEqual((c.sent, got), ([], []))
        g.pump()
        self.assertEqual(c.sent, [])                    # its pause runs
        self.now[0] += 1
        g.pump()
        self.assertEqual(c.sent, [])                    # second refusal
        self.now[0] += 1
        g.pump()
        self.assertEqual(c.sent, ['q.a'])
        c.answer()
        g.pump()
        self.assertEqual(got, [(True, 'v')])
        g2, c2, got2 = self.gate(), _Client(refuse=99), []
        g2.ask(c2, None, 'w', 'q.b', {}, lambda ok, e, v: got2.append((ok, e)))
        for _ in range(async_gate.TRIES_MAX + 2):
            self.now[0] += 5
            g2.pump()
        self.assertEqual(len(got2), 1)                  # bounded: one done(False), never synchronous
        self.assertFalse(got2[0][0])
        self.assertIn('refused', got2[0][1])

    def test_unknown_query_not_sent_again(self):
        g, c, got = self.gate(), _Client(refuse=99), []
        g.ask(c, None, 'w', 'nope.x', {}, lambda ok, e, v: got.append(e))
        self.assertEqual(got, [])
        g.pump()
        self.assertEqual(len(got), 1)
        self.assertIn('unknown query', got[0])

    def test_cancel_and_forget(self):
        g, c, got = self.gate(), _Client(room=1), []
        t1 = g.ask(c, None, 'a', 'q.1', {}, lambda *x: got.append(1))
        t2 = g.ask(c, None, 'b', 'q.2', {}, lambda *x: got.append(2))
        t3 = g.ask(c, None, 'a', 'q.3', {}, lambda *x: got.append(3))
        self.assertTrue(g.cancel(t1))
        self.assertEqual(c.cancelled, [1])
        g.forget('a')                                   # q.3 waits: gone
        self.now[0] += 1                                # q.2 was refused (room 1): out after its backoff
        g.pump()
        c.answer()
        g.pump()
        self.assertEqual(got, [2])
        self.assertFalse(g.cancel(t3))
        self.assertTrue(t2)

    def test_lost_client_ends_everything_once(self):
        g, c, got = self.gate(), _Client(room=1), []
        g.ask(c, None, 'a', 'q.1', {}, lambda ok, e, v: got.append((1, ok)))
        g.ask(c, None, 'a', 'q.2', {}, lambda ok, e, v: got.append((2, ok)))
        g.fail_all('no connection')
        g.pump()
        self.assertEqual(sorted(got), [(1, False), (2, False)])
        c.answer()                                      # a late answer of the old client: no second done
        self.assertEqual(len(got), 2)
        self.assertEqual((g.out, g.waiting), (0, 0))

    def test_dead_widget_gets_nothing(self):
        g, c, got = self.gate(), _Client(room=1), []
        dead = SimpleNamespace(winfo_exists=lambda: 0)
        g.ask(c, None, 'a', 'q.1', {}, lambda *x: got.append(1))
        g.ask(c, dead, 'b', 'q.2', {}, lambda *x: got.append(2))
        c.answer()
        g.pump()
        self.assertEqual(got, [1])
        self.assertEqual(c.sent, ['q.1'])               # the closed window's query was never sent


class TestStepUp(unittest.TestCase):
    """ with ui_access.needs_step_up / ask_step_up (DEV-GUI, R70): a StepUpRequired answer opens the dialog """
    def setUp(self):
        from unittest import mock
        from gui.guiMain import ui_access
        self.asked = []
        self.answer = True
        patches = [mock.patch.object(ui_access, 'needs_step_up', create=True,
                                     new=lambda e: str(e or '').startswith('StepUpRequired')),
                   mock.patch.object(ui_access, 'ask_step_up', create=True, new=self.ask)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)

    def ask(self, owner, retry, cancel):
        self.asked.append(owner)
        self.retry, self.cancel = retry, cancel
        return self.answer

    def gate(self):
        from gui.guiMain.async_gate import AsyncGate
        return AsyncGate(clock=lambda: 0.0, known=lambda n: True)

    def test_accepted_sent_again_with_the_same_done(self):
        g, c, got = self.gate(), _Client(), []
        g.ask(c, 'win', 'w', 'q.secret', {}, lambda ok, e, v: got.append((ok, v)))
        c.open.pop(1)(False, 'StepUpRequired: confirm', None)
        g.pump()
        self.assertEqual((self.asked, got), (['win'], []))       # no done yet: the dialog is open
        self.retry()
        g.pump()
        self.assertEqual(c.sent, ['q.secret', 'q.secret'])
        c.answer()
        g.pump()
        self.assertEqual(got, [(True, 'v')])

    def test_refused_dialog_gives_the_refusal_once(self):
        g, c, got = self.gate(), _Client(), []
        g.ask(c, 'win', 'w', 'q.secret', {}, lambda ok, e, v: got.append((ok, e)))
        c.open.pop(1)(False, 'StepUpRequired: confirm', None)
        self.cancel()
        g.pump()
        self.assertEqual(got, [(False, 'StepUpRequired: confirm')])

    def test_no_window_refusal_as_before(self):
        self.answer = False
        g, c, got = self.gate(), _Client(), []
        g.ask(c, None, 'w', 'q.secret', {}, lambda ok, e, v: got.append((ok, e)))
        c.open.pop(1)(False, 'StepUpRequired: confirm', None)
        g.pump()
        self.assertEqual(got, [(False, 'StepUpRequired: confirm')])

    def test_counter_check_other_refusal_no_dialog(self):
        g, c, got = self.gate(), _Client(), []
        g.ask(c, 'win', 'w', 'q.x', {}, lambda ok, e, v: got.append(ok))
        c.open.pop(1)(False, 'timeout', None)
        self.assertEqual((self.asked, got), ([], [False]))


class TestUiAccessThroughTheGate(unittest.TestCase):
    def test_ticket_and_done_through_the_collector(self):
        from core.ui_port.client import UiClient
        from gui.guiMain import ui_access
        from gui.guiMain.async_gate import AsyncGate

        class Client(_Client, UiClient):
            pass
        client = Client(refuse=1)
        now = [100.0]
        col = SimpleNamespace(async_gate=AsyncGate(clock=lambda: now[0], known=lambda n: True), poll_client=None)
        main = SimpleNamespace(ui_client=client, ui_collector=col)
        got = []
        ticket = ui_access.core_query_async(main, 'mh.list', lambda ok, e, v: got.append(ok))
        self.assertGreater(ticket, 0)                   # refused once by the client: still a ticket
        self.assertIs(col.poll_client, client)
        self.assertEqual(got, [])
        now[0] += 5                                     # past its backoff
        col.async_gate.pump()
        self.assertEqual(client.sent, ['mh.list'])
        ui_access.core_query_cancel(main, ticket)
        self.assertEqual(client.cancelled, [1])
        self.assertEqual(col.async_gate.out, 0)


if __name__ == '__main__':
    unittest.main()
