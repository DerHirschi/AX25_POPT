"""PRIO 98 (R71): the address book window asks addressbook.list and addressbook.address_of without waiting in the
Tk thread (bbs_async_snap.ask_soon: query_async, the old way for a stand-in) - an older list answer is stale when
a newer ask went out (typing in the search), a refusal keeps the table, a late answer after closing does nothing.
Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import unittest
from unittest import mock

from gui.bbs_gui import bbs_async_snap as bas
from tests.display_ok import display_ok

UA = 'gui.bbs_gui.bbs_async_snap.ui_access'
ROWS = [{'call': 'MD2ABC', 'fav': True}, {'call': 'MD3XYZ'}]


class TestAskSoon(unittest.TestCase):
    def test_async_ticket_fallback_and_stand_in(self):
        got = []
        done = lambda ok, err, value=None: got.append((ok, err, value))      # noqa: E731
        with mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: True), \
                mock.patch(UA + '.core_query_async', return_value=5) as fast, \
                mock.patch(UA + '.core_query') as slow:
            self.assertEqual(bas.ask_soon('owner', 'addressbook.list', done, limit=5), 5)
        self.assertEqual((fast.call_args[0][1], fast.call_args[1]), ('addressbook.list', {'limit': 5}))
        slow.assert_not_called()
        self.assertEqual(got, [])                                           # done later, from the collector
        for ok, ticket in ((True, 0), (False, 5)):                          # no ticket / no collector: at once
            with mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o, ok=ok: ok), \
                    mock.patch(UA + '.core_query_async', return_value=ticket), \
                    mock.patch(UA + '.core_query', return_value=['row']):
                self.assertEqual(bas.ask_soon('owner', 'addressbook.list', done), -1)
        self.assertEqual(got, [(True, '', ['row'])] * 2)


from test_gui_msgcenter_addressbook import _Base  # noqa: E402  (the window of the address book tests)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestBook(_Base):
    """ on the window of test_gui_msgcenter_addressbook (its fake book for the old way is not used here) """

    def setUp(self):
        super().setUp()
        self.asked, self.done = [], []

        def ask(_owner, name, done, **args):
            self.asked.append((name, args))
            self.done.append(done)
            return len(self.done)
        for p in (mock.patch('gui.bbs_gui.bbs_async_snap._async_ok', lambda _o: True),
                  mock.patch(UA + '.core_query_async', ask)):
            p.start()
            self.addCleanup(p.stop)

    def window(self, on_mail_to=None):
        return self.open_book(on_mail_to=on_mail_to)

    def test_list_comes_later_newer_ask_wins(self):
        win = self.window()
        self.assertEqual(list(win._tree.get_children()), [])               # nothing waited for
        win._query.set('md3')                                               # a second ask before the first came
        self.assertEqual(len(self.done), 2)
        self.done[1](True, '', [ROWS[1]])
        self.done[0](True, '', ROWS)                                        # the older one comes late: stale
        self.assertEqual(list(win._tree.get_children()), ['MD3XYZ'])
        win.refresh()
        self.done[2](False, 'refused', None)                                # a refusal keeps the table
        self.assertEqual(list(win._tree.get_children()), ['MD3XYZ'])

    def test_mail_to_over_async_and_late_answer_after_close(self):
        sent = []
        win = self.window(on_mail_to=sent.append)
        self.done[0](True, '', ROWS)
        win._tree.selection_set('MD2ABC')
        win._mail_to()
        self.assertEqual(self.asked[-1], ('addressbook.address_of', {'call': 'MD2ABC'}))
        self.assertEqual(sent, [])
        self.done[-1](True, '', 'MD2ABC @ MD4BBS')
        self.assertEqual(sent, ['MD2ABC@MD4BBS'])
        win._mail_to()
        self.done[-1](False, 'refused', None)                               # no address: the call alone
        self.assertEqual(sent[-1], 'MD2ABC')
        win.refresh()
        win.destroy_win()
        self.done[-1](True, '', ROWS)                                       # after closing: nothing happens


if __name__ == '__main__':
    unittest.main()
