import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R72 review of the window "Fern-GPIO" (DEV-GUI/berichte/REVIEW_FERN_GPIO_R72.md):

SOLL 1  the window read prp.gpio_client every second with a synchronous query - the Tk thread waited for the
        core's round each time. Now query_async, at most one on its way; a read asked meanwhile follows once it
        answered, an answer for a peer no longer open is dropped. Answers deferred like the collector hands them
        over (a later round), frozen like the UI port gives them.
KANN 1  every right click in MH / UserDB asked prp.ui_keys synchronously (the core reads the key store). Now kept
        per main window (core_link.KEPT): one wait, then the kept pairs; forgotten once prp.ui_key_set / _remove
        answered (gui/prp/ui_key_proxy.py). Real LocalClient and collector (tests/round_world).
Counter-check: on the R72 head every tick waited, and every right click waited."""
import ast
import os
import unittest
from unittest import mock

import test_gui_remote_gpio_r72 as base
from core.ui_port.plain import freeze, plain
from gui.settings import core_link
from log_assert import assert_no_logs
from prp.prp_gpio import ui_port as up
from round_world import RoundWorld
from test_prp_gpio_client import OP, PI

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class DeferredFacade(base.Facade):
    """ query_async answers only when the test hands the answers over (deliver_rows), like the collector """

    def __init__(self):
        super().__init__()
        self.waiting = []           # [(done, peer)]
        self.tickets = 0

    def query_async(self, win, name, done, **args):
        if name != 'prp.gpio_client':
            return 0
        self.tickets += 1
        self.waiting.append((done, args['peer']))
        return self.tickets

    def deliver_rows(self):
        waiting, self.waiting = self.waiting, []
        for done, peer in waiting:
            done(True, '', freeze(plain(up.gpio_client(self.core, peer))))
        return len(waiting)


class TestRowsAsync(base.WindowTest):
    def facade(self):
        return DeferredFacade()

    def test_one_query_on_its_way(self):
        self.assertEqual(len(self.f.waiting), 1)            # the first tick at the open
        for _ in range(5):
            self.win._tick()                                # the core's round has not come: no second query
        self.assertEqual(len(self.f.waiting), 1)
        self.assertIsNone(self.win._rows)
        self.assertEqual(self.f.deliver_rows(), 1)
        self.assertIsInstance(self.win._rows, type(freeze({})))
        self.assertEqual(self.win._rows['state'], 'open')
        self.assertEqual(len(self.f.waiting), 1)            # asked meanwhile: one follow-up, not five
        self.f.deliver_rows()
        self.assertEqual(self.f.waiting, [])
        self.win._tick()
        self.assertEqual(len(self.f.waiting), 1)            # the next second asks again

    def test_waiting_callback_runs_after_its_answer(self):
        self.f.deliver_rows()
        seen = []
        self.win._read_rows(lambda: seen.append('first'))
        self.win._read_rows(lambda: seen.append('second'))  # one on its way: waits for it
        self.assertEqual(len(self.f.waiting), 1)
        self.f.deliver_rows()
        self.assertEqual(seen, ['first'])
        self.f.deliver_rows()
        self.assertEqual(seen, ['first', 'second'])

    def test_late_answer_after_close_is_dropped(self):
        self.f.deliver_rows()
        rows = self.win._rows
        self.win._tick()
        late = list(self.f.waiting)
        self.win._send('close')
        self.win._peer = ''                                 # what destroy_win does
        for done, peer in late:
            done(True, '', freeze(plain({'state': 'open', 'peer': peer, 'pins': []})))
        self.assertIs(self.win._rows, rows)
        self.assertEqual(self.win._rows_ticket, 0)

    def test_not_sent_tries_again_next_second(self):
        self.f.deliver_rows()
        with mock.patch('gui.settings.core_link.query_async', lambda *a, **k: 0):
            self.win._tick()
        self.assertEqual(self.win._rows_ticket, 0)
        self.win._tick()
        self.assertEqual(len(self.f.waiting), 1)

    def test_core_forgot_the_client_opens_again(self):
        self.f.deliver_rows()
        self.f.calls.clear()
        self.win._send('close')                             # as after a restart of the core
        self.f.calls.clear()
        self.win._tick()
        self.assertNotIn('open', self.f.ops())
        self.f.deliver_rows()                               # state 'none'
        self.assertEqual(self.f.ops(), ['open'])


class TestNoSyncRows(unittest.TestCase):
    def test_window_never_asks_rows_synchronously(self):
        path = os.path.join(ROOT, 'gui', 'automation', 'guiRemoteGpio.py')
        with open(path, encoding='utf-8') as f:
            tree = ast.parse(f.read())
        bad = []
        for node in ast.walk(tree):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'query' \
                    and len(node.args) > 1 and isinstance(node.args[1], ast.Name) and node.args[1].id == 'FACADE_ROWS':
                bad.append(node.lineno)
        self.assertEqual(bad, [])


class TestUiKeysKept(unittest.TestCase):
    def setUp(self):
        self.pairs = [[OP, PI]]
        self.world = RoundWorld(self, {'prp.ui_keys': lambda core: {'usable': True, 'pairs': list(self.pairs),
                                                                    'more': False}})
        self.main = self.world.main
        for p in (mock.patch('gui.gui_modules.is_on', lambda *a, **k: True),
                  mock.patch('gui.guiMain.module_hint.modules_cfg', lambda: 'all')):
            p.start()
            self.addCleanup(p.stop)

    def test_right_clicks_wait_once(self):
        from gui.gui_classes.guiCL_row_menu import remote_gpio_peer
        self.assertIn('prp.ui_keys', core_link.KEPT)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            for _ in range(6):                              # six right clicks in MH / UserDB
                self.assertEqual(remote_gpio_peer(self.main, PI), PI)
                self.assertEqual(remote_gpio_peer(self.main, 'MD9XYZ'), '')
        self.assertEqual(self.world.waited, ['prp.ui_keys'])

    def test_key_set_forgets_the_kept_pairs(self):
        from gui.gui_classes.guiCL_row_menu import remote_gpio_peer
        from gui.prp.ui_key_proxy import UiKeyProxy
        self.assertEqual(remote_gpio_peer(self.main, 'MD4PI'), '')
        self.pairs.append([OP, 'MD4PI'])
        self.assertEqual(remote_gpio_peer(self.main, 'MD4PI'), '')          # kept: not asked again
        answers = []

        def call_result(win, name, done, **args):
            done(True, '', {'own': args['own'], 'peer': args['peer']})
            return 1, ''
        with mock.patch.object(core_link, 'call_result', call_result):
            UiKeyProxy(self.main).set_key(OP, 'MD4PI', b'\x01' * 32, lambda ok, err: answers.append(ok))
        self.assertEqual(answers, [True])
        self.assertEqual(remote_gpio_peer(self.main, 'MD4PI'), 'MD4PI')    # read anew at once
        self.assertEqual(self.world.waited, ['prp.ui_keys'] * 2)

    def test_proxy_reads_a_plain_copy(self):
        from gui.prp.ui_key_proxy import UiKeyProxy
        proxy = UiKeyProxy(self.main)
        self.assertEqual(proxy.pairs(), [(OP, PI)])
        proxy.reload()['pairs'].append(['X', 'Y'])          # the reader changes its copy only
        self.assertEqual(proxy.pairs(), [(OP, PI)])


class TestKeptCopy(unittest.TestCase):
    def test_frozen_answer_copied_as_plain(self):
        frozen = freeze(plain({'usable': True, 'pairs': [[OP, PI]], 'more': False}))
        got = core_link._copy(frozen)
        self.assertEqual(got, {'usable': True, 'pairs': [[OP, PI]], 'more': False})
        got['pairs'].append(['X', 'Y'])
        self.assertEqual(len(frozen['pairs']), 1)


class TestHelpClosingWindow(unittest.TestCase):
    # KANN 2: the window drives the client (op tick) - closing it ends "Automatic" and drops what is not sent yet
    WORDS = {'de': 'verwirft', 'en': 'drops switch', 'nl': 'verwerpt', 'fr': 'abandonne', 'cz': 'zahodí',
             'pl': 'odrzuca', 'pt': 'descarta', 'it': 'scarta', 'ru': 'отбрасывает', 'ua': 'відкидає',
             'esp': 'descarta'}

    def test_every_language_says_so(self):
        for lang, word in self.WORDS.items():
            path = os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gpio.txt')
            with open(path, encoding='utf-8') as f:
                lines = f.read().split('\n')
            start = next(i for i, line in enumerate(lines) if '(5, 15, 60' in line)
            nxt = next(i for i in range(start + 1, len(lines)) if lines[i].startswith('- '))
            bullet = ' '.join(lines[nxt:nxt + 3])
            self.assertIn(word, bullet, lang)
            self.assertIn('Pi', bullet, lang)
            self.assertTrue(all(len(line) <= 79 for line in lines), lang)


if __name__ == '__main__':
    unittest.main()
