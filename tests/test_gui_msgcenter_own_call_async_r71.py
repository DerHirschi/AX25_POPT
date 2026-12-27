"""PRIO 98 (R71): the message center's own call (PortRead.own_call, bbs.compose_cfg user) without waiting in the
Tk thread - query_async, the last call meanwhile, at first the call of the compose cfg kept on the main window;
asked again after OWN_CALL_S, one ticket at a time; close() cancels; a stand-in asks at once as before.
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.bbs_gui.bbs_async_snap import COMPOSE_CFG_KEPT
from gui.bbs_gui import guiBBS_newMSG
from gui.msgcenter import port_model as pm


class TestOwnCallAsync(unittest.TestCase):
    def setUp(self):
        self.asked, self.done, self.cancelled, self.sync = [], [], [], []

        def ask(_owner, name, done, **_args):
            self.asked.append(name)
            self.done.append(done)
            return len(self.done)
        for p in (mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: True),
                  mock.patch('gui.msgcenter.port_model.ui_access.core_query_async', ask),
                  mock.patch('gui.msgcenter.port_model.ui_access.core_query_cancel',
                             lambda _o, t: self.cancelled.append(t)),
                  mock.patch('gui.msgcenter.port_model.core_query',
                             lambda _o, name, **a: self.sync.append(name) or {'user': 'MD9OLD'})):
            p.start()
            self.addCleanup(p.stop)
        self.now = [100.0]
        self.owner = SimpleNamespace(**{COMPOSE_CFG_KEPT: {'user': 'MD1KPT'}})
        self.read = pm.PortRead(self.owner, None, clock=lambda: self.now[0])

    def test_kept_call_first_then_the_answer(self):
        self.assertEqual(guiBBS_newMSG.KEPT_CFG_ATTR, COMPOSE_CFG_KEPT)     # the compose window keeps it there
        self.assertEqual(self.read.own_call(), 'MD1KPT')
        self.assertEqual(self.read.own_call(), 'MD1KPT')
        self.assertEqual(self.asked, ['bbs.compose_cfg'])
        self.done[0](True, '', {'user': 'MD1BBS'})
        self.assertEqual(self.read.own_call(), 'MD1BBS')
        self.now[0] += pm.OWN_CALL_S
        self.assertEqual(self.read.own_call(), 'MD1BBS')                    # asked again, the last call meanwhile
        self.assertEqual(len(self.asked), 2)
        self.done[1](False, 'refused', None)
        self.assertEqual(self.read.own_call(), 'MD1BBS')                    # a refusal keeps it
        self.assertEqual(self.sync, [])

    def test_without_kept_cfg_empty_until_it_came(self):
        read = pm.PortRead(SimpleNamespace(), None, clock=lambda: self.now[0])
        self.assertEqual(read.own_call(), '')
        self.done[0](True, '', {'user': 'MD1BBS'})
        self.assertEqual(read.own_call(), 'MD1BBS')

    def test_one_ticket_even_when_the_answer_is_late(self):
        self.read.own_call()
        self.now[0] += 3 * pm.OWN_CALL_S                                    # the answer takes longer than the wait
        self.read.own_call()
        self.assertEqual(len(self.asked), 1)
        self.done[0](True, '', {'user': 'MD1BBS'})
        self.read.own_call()
        self.assertEqual(len(self.asked), 2)

    def test_close_cancels(self):
        self.read.own_call()
        self.read.close()
        self.assertEqual(self.cancelled, [1])
        self.done[0](True, '', {'user': 'MD2LTE'})
        self.assertEqual(self.read.own_call(), 'MD1KPT')

    def test_stand_in_asks_at_once(self):
        with mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: False):
            self.assertEqual(self.read.own_call(), 'MD9OLD')
        self.assertEqual((self.sync, self.asked), (['bbs.compose_cfg'], []))


if __name__ == '__main__':
    unittest.main()
