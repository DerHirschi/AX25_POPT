"""PRIO 98 R71 (DEV-GUI-2): BbsLink's partner_states, pw_check / has_bbs_pw and axip_lookup prime the kept answer
(QueryCache.prime) instead of waiting, and link.on_ready(what) says when an answer came or a renewal changed it.
Own tests of DEV-BBS. No Tk, a fake client with query_async; invented calls and addresses (RFC 5737)."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.bbs_gui.bbs_settings import bbs_link as bl
from gui.guiMain import ui_access


class Client:
    """ query (waits, counted) and query_async (answered by poll) with answers by name and args """
    origin = 'local'

    def __init__(self):
        self.waited, self.due, self.tickets = [], [], 0
        self.pw = {'MD2BBS': True, 'MD4BBS': False}
        self.axip = {'MD2BBS': {'host': '192.0.2.7', 'port': 10093}}

    def value(self, name, args):
        if name == 'userdb.bbs_pw_set':
            return {c: self.pw.get(c.split('-')[0], False) for c in args.get('calls', [])}
        if name == 'userdb.axip':
            return self.axip.get(args['call'], {})
        if name == 'mh.axip':
            return [{'call': 'MD2BBS', 'addr': ['192.0.2.9', 10093], 'direct': True, 'last_seen': 1.0}]
        if name == 'bbs.partner_states':
            return {'MD2BBS': {'state': 'idle'}}
        return None

    def query(self, name, /, **args):
        self.waited.append(name)
        return self.value(name, args)

    def query_async(self, name, args=None, done=None, owner=None):
        self.tickets += 1
        self.due.append((done, name, dict(args or {})))
        return self.tickets

    def poll(self):
        due, self.due = self.due, []
        for done, name, args in due:
            done(True, '', self.value(name, args))
        return len(due)

    def cancel(self, ticket):
        pass


class Base(unittest.TestCase):
    def setUp(self):
        self.client = Client()
        for name, fnc in (('client_of', lambda owner: getattr(owner, 'ui_client', None)),
                          ('_collector_of', lambda owner: getattr(owner, 'ui_collector', None)),
                          ('core_query', lambda owner, name, **args: owner.ui_client.query(name, **args)),
                          ('core_query_async', lambda owner, name, done, **args:
                              owner.ui_client.query_async(name, args, done)),
                          ('core_query_cancel', lambda owner, ticket: None)):
            patcher = mock.patch.object(ui_access, name, fnc)
            patcher.start()
            self.addCleanup(patcher.stop)
        patcher = mock.patch.object(bl, 'async_ok', lambda owner: True)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = SimpleNamespace(ui_client=self.client, ui_collector=SimpleNamespace(poll_client=None))

    def link(self):
        link = bl.BbsLink(self.root)
        link.told = []
        link.on_ready = link.told.append
        return link


class TestNoWait(Base):
    def test_nothing_waits_and_the_answer_is_told(self):
        link = self.link()
        self.assertIsNone(link.pw_check())                     # no answer yet: nothing checked
        self.assertIsNone(link.has_bbs_pw('MD2BBS'))
        self.assertIsNone(link.axip_lookup()['userdb'].get_AXIP('MD2BBS'))
        self.assertEqual(link.axip_lookup()['mh'].get_mh_db_by_port(1), {})
        self.assertEqual(link.partner_states(), {})
        self.assertEqual(self.client.waited, [])                # not one query waited
        self.client.poll()
        self.assertEqual(sorted(set(link.told)), ['axip', 'partner', 'pw'])
        check = link.pw_check()
        self.assertEqual((check('MD2BBS'), link.has_bbs_pw('MD2BBS')), (True, True))
        self.assertEqual(link.axip_lookup()['userdb'].get_AXIP('MD2BBS'), ('192.0.2.7', 10093))
        [row] = link.axip_lookup()['mh'].get_mh_db_by_port(1).values()
        self.assertEqual(row.axip_add, ('192.0.2.9', 10093))
        self.assertEqual(self.client.waited, [])

    def test_a_new_partner_is_asked_without_waiting(self):
        link = self.link()
        link.pw_check()
        self.client.poll()
        check = link.pw_check()
        link.told.clear()
        self.assertTrue(check('MD4BBS'))                        # unknown yet: counts as present (no false warning)
        self.client.poll()
        self.assertEqual(link.told, ['pw'])
        self.assertFalse(check('MD4BBS'))
        self.assertEqual(self.client.waited, [])


class TestTold(Base):
    def test_only_a_change_is_told_again(self):
        link = self.link()
        link.has_bbs_pw('MD4BBS')
        self.client.poll()
        self.assertEqual(link.told, ['pw'])
        link._kept.invalidate('userdb.bbs_pw_set')              # a renewal with the same answer
        self.client.poll()
        self.assertEqual(link.told, ['pw'])
        self.client.pw['MD4BBS'] = True
        link._kept.invalidate('userdb.bbs_pw_set')
        self.client.poll()
        self.assertEqual(link.told, ['pw', 'pw'])
        self.assertTrue(link.has_bbs_pw('MD4BBS'))

    def test_no_callback_and_after_close_nothing(self):
        quiet = bl.BbsLink(self.root)
        quiet.has_bbs_pw('MD2BBS')
        self.client.poll()                                      # without on_ready: nothing happens
        link = self.link()
        link.axip_lookup()['userdb'].get_AXIP('MD2BBS')
        cache = link._kept
        link.close()
        self.client.poll()
        self.assertEqual(link.told, [])
        self.assertNotIn(link, cache.bbs_listeners)             # a closed window is not kept by the cache

    def test_every_open_window_hears_the_shared_answer(self):
        first, second = self.link(), self.link()
        first.partner_states()
        second.partner_states()
        self.client.poll()
        self.assertEqual((first.told, second.told), (['partner'], ['partner']))
        self.assertEqual(self.client.tickets, 1)                # one query for both

    def test_a_failing_callback_stops_no_other(self):
        bad, good = self.link(), self.link()

        def broken(what):
            raise RuntimeError('redraw')
        bad.on_ready = broken
        bad.partner_states()
        with self.assertLogs(level='WARNING'):
            self.client.poll()
        self.assertEqual(good.told, ['partner'])


class TestWithoutAsync(unittest.TestCase):
    def test_asked_at_once_as_before(self):
        link = bl.BbsLink(None)
        asked = []

        def ask_now(name, **args):
            asked.append(name)
            return {'MD2BBS': True} if name == 'userdb.bbs_pw_set' else None
        link._ask_now = ask_now
        self.assertTrue(link.has_bbs_pw('MD2BBS'))
        self.assertEqual(asked, ['userdb.bbs_pw_set'])


if __name__ == '__main__':
    unittest.main()
