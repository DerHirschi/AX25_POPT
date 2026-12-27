"""KOORDINATION>BBS-116: gui/bbs_gui/bbs_settings/bbs_link.py over the real facade - the settings window's link
to the BBS. A slow query and a command with result answer in their job_done (the collector's result subscription,
Tk thread drain), a command without result through core_call_then, short queries at once; without client every
request ends at once (no wait). userdb.bbs_pw_set / userdb.axip / mh.axip for the partner tab; when_done. Fake core,
BBS / user DB / MH mocked, no Tk window. Calls invented (MD<n>xxx), addresses RFC 5737."""
import unittest
from types import SimpleNamespace as NS

import UserDB.userdb_ui_port  # noqa: F401
import ax25.ax25_util.mh_ui_port  # noqa: F401
import bbs.bbs_ui_port_settings  # noqa: F401
from bbs_facade_world import FacadeWorld
from gui.bbs_gui.bbs_settings import bbs_link as bl
from test_bbs_ui_port_settings import bbs_mock


class FakeUserDb:
    def __init__(self):
        self.entries = {'MD2BBS': NS(bbs_pw='x')}

    def get_entry(self, call, add_new=False):
        return self.entries.get(call)

    def get_AXIP(self, call):
        return ('192.0.2.7', 10093) if call == 'MD2BBS' else ('', 0)


class FakeMh:
    def __init__(self, ents):
        self.ents = ents

    def get_mh_db_by_port(self, port_id):
        return {n: e for n, e in enumerate(self.ents)}

    def get_sort_mh_entry(self, flag_str='', reverse=False):
        return {(e.own_call, e.port_id): e for e in self.ents}


class Widget:
    """ after() of a Tk widget, run by run() """
    def __init__(self):
        self.due, self.alive = [], True

    def after(self, _ms, fnc):
        self.due.append(fnc)

    def winfo_exists(self):
        return self.alive

    def run(self):
        due, self.due = self.due, []
        for fnc in due:
            fnc()


class TestRealLink(unittest.TestCase):
    def setUp(self):
        from gui.guiMain.ui_events_tk import TkUiCollector
        self.bbs = bbs_mock()
        self.world = FacadeWorld(self, self.bbs, role='admin')
        self.udb = FakeUserDb()
        self.world.core.get_userDB = lambda: self.udb
        self.col = TkUiCollector(NS(), self.world.core.ui_events)
        self.addCleanup(self.col.close)
        self.link = bl.BbsLink(NS(ui_client=self.world.client, ui_collector=self.col))

    def answer(self, req):
        for _ in range(3):
            if req.poll() is not None:
                break
            self.world.pump()
            self.col.drain()
        return req.poll()

    def test_slow_query_in_job_done(self):
        req = self.link.query_then('bbs.mid')
        self.assertIsNone(req.poll())                       # asked, not answered in this round
        self.assertEqual(self.answer(req), ('ok', 4711))

    def test_slow_query_only_through_query_then(self):
        """ KOORDINATION>BBS-124: request() refuses a slow query (the GUI check sees only query_then) """
        self.assertEqual(self.link.request('bbs.mid').poll(), ('err', bl.SLOW_HERE))
        self.assertEqual(self.answer(self.link.request('bbs.partner_states'))[0], 'ok')  # a short one still (#8: async)

    def test_command_with_result(self):
        self.assertEqual(self.answer(self.link.request('bbs.fwdneg_code', call='MD4BBS')), ('ok', 'K7Q2'))
        res = self.answer(self.link.request('bbs.cfg_apply', cfg={'user': 'MD1BBS'}))
        self.assertEqual(res, ('ok', {'ok': True, 'errors': [], 'note': ''}))
        self.bbs.apply_cfg.assert_called_once_with({'user': 'MD1BBS'})

    def test_command_without_result_and_failures(self):
        self.assertEqual(self.answer(self.link.request('bbs.mid_set', mid=9)), ('ok', None))
        self.bbs.set_bid.assert_called_once_with(9)
        self.world.bbs = None
        self.assertEqual(self.answer(self.link.query_then('bbs.suggestions')), ('err', bl.BBS_OFF))
        self.assertEqual(self.answer(self.link.request('bbs.fwdneg_code', call='MD4BBS')), ('err', bl.BBS_OFF))

    def ready(self, read):
        """ PRIO 98 R71: the first read primes (no wait); the answer comes in the next collector round """
        read()
        for _ in range(3):
            self.world.pump()
            self.col.drain()
        return read()

    def test_short_queries(self):
        self.assertEqual(self.ready(self.link.partner_states)['MD2BBS']['queued_pn'], 2)
        self.assertEqual(self.answer(self.link.request('bbs.fwdneg_drafts'))[1][0]['call'], 'MD4BBS')
        self.assertTrue(self.ready(lambda: self.link.has_bbs_pw('MD2BBS')))
        self.assertFalse(self.ready(lambda: self.link.has_bbs_pw('MD4BBS')))
        self.ready(lambda: [self.link.has_bbs_pw('MD2BBS-1')])
        check = self.ready(self.link.pw_check)
        self.assertEqual((check('MD2BBS-1'), check('MD4BBS')), (True, False))

    def test_axip_lookup(self):
        ent = NS(own_call='MD2BBS', port_id=1, axip_add=('192.0.2.9', 10093), axip_fail=0, route=[], last_seen=None)
        self.world.core.get_mh = lambda: FakeMh([ent])
        look = self.link.axip_lookup()
        self.assertEqual(self.ready(lambda: look['userdb'].get_AXIP('MD2BBS')), ('192.0.2.7', 10093))
        self.assertIsNone(self.ready(lambda: look['userdb'].get_AXIP('MD4BBS')))
        [got] = self.ready(lambda: look['mh'].get_mh_db_by_port(1)).values()
        self.assertEqual((got.own_call, got.axip_add, got.route), ('MD2BBS', ('192.0.2.9', 10093), []))
        from gui.bbs_gui.bbs_settings import partner_model as pm
        offer = pm.axip_suggestion('MD2BBS', None, look['mh'].get_mh_db_by_port(1).values())
        self.assertEqual((offer['host'], offer['source']), ('192.0.2.9', 'mh'))

    def test_mh_rows_with_direct_and_last_seen(self):
        """ mh.axip direct / last_seen: a relayed station is no direct partner; a row without direct is none """
        link = bl.BbsLink(None)
        link._ask_now = lambda name, **a: [{'call': 'MD2BBS', 'addr': ['192.0.2.9', 8093], 'direct': False,
                                            'last_seen': 5.0}]
        [got] = link.axip_lookup()['mh'].get_mh_db_by_port(1).values()
        self.assertTrue(got.route)
        self.assertEqual(got.last_seen, 5.0)
        link._ask_now = lambda name, **a: [{'call': 'MD2BBS', 'addr': ['192.0.2.9', 8093]}]
        [got] = link.axip_lookup()['mh'].get_mh_db_by_port(1).values()
        self.assertTrue(got.route)                          # no fallback: unknown counts as not direct


class TestWithoutCore(unittest.TestCase):
    def test_every_request_ends_at_once(self):
        link = bl.BbsLink(NS())
        self.assertEqual(link.query_then('bbs.mid').poll(), ('err', bl.NO_CORE))
        for name, args in (('bbs.partner_states', {}), ('bbs.cfg_apply', {'cfg': {}}), ('bbs.mid_set', {'mid': 1})):
            self.assertEqual(link.request(name, **args).poll(), ('err', bl.NO_CORE), name)
        self.assertEqual(link.partner_states(), {})
        self.assertIsNone(link.has_bbs_pw('MD2BBS'))
        self.assertIsNone(link.pw_check())
        link.send('bbs.mid_set', mid=1)                     # logged, no exception

    def test_off_link(self):
        link = bl.link_of(NS())
        self.assertIsInstance(link, bl.OffLink)
        self.assertEqual(link.query_then('bbs.mid').poll(), ('err', bl.BBS_OFF))
        self.assertEqual(link.axip_lookup(), {})

    def test_off_text_is_the_facade_one(self):
        from bbs import bbs_ui_port_settings as port
        self.assertEqual(bl.BBS_OFF, port.OFF)


class TestWhenDone(unittest.TestCase):
    def test_at_once_or_polled(self):
        got, w = [], Widget()
        req = bl.Request()
        req.finish(True, '', 1)
        bl.when_done(w, req, got.append)
        self.assertEqual(got, [('ok', 1)])
        req = bl.Request()
        bl.when_done(w, req, got.append)
        w.run()
        self.assertEqual(len(got), 1)
        req.finish(False, 'no')
        w.run()
        self.assertEqual(got[-1], ('err', 'no'))

    def test_gone_widget_gets_nothing(self):
        got, w = [], Widget()
        req = bl.Request()
        bl.when_done(w, req, got.append)
        w.alive = False
        req.finish(True, '', 1)
        w.run()
        self.assertEqual(got, [])


if __name__ == '__main__':
    unittest.main()
