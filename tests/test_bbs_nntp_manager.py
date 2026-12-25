"""The mail server manager with POP3 and NNTP (KOORDINATION>BBS-141, bbs_nntp.md 6, 9): one server per block,
own security object per service, apply(server) restarts only that one, state, revocation and setup hints over
both. Own tests of DEV-BBS; fake servers, no socket, no Tk."""
import unittest
from types import SimpleNamespace

from bbs.mail_server.manager import MailServers, make_nntp_context
from bbs.mail_server.nntp_session import NntpContext
from test_bbs_pop3_manager import FakeCfg, FakeServer
from pop3_fakes import FakeSec


class FakeNntpServer(FakeServer):
    started = []

    def start(self):
        self.running = True
        FakeNntpServer.started.append(self)
        return True, ''


def manager(cfg=None):
    fcfg = FakeCfg(cfg)
    bbs = SimpleNamespace(get_userDB=lambda: None, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': '#NRW.DEU.EU'},
                          _db=None)
    secs = {}

    def sec_cls(name):
        secs[name] = FakeSec()
        secs[name].service = name
        return secs[name]
    mgr = MailServers(bbs, cfg_store=fcfg, server_cls=FakeServer, nntp_server_cls=FakeNntpServer,
                      security_cls=sec_cls, revocations=False)
    return mgr, secs, fcfg


BOTH = {'pop3': {'on': True, 'port': 10094}, 'nntp': {'on': True, 'port': 10095}}


class TestManager(unittest.TestCase):
    def setUp(self):
        FakeServer.started.clear()
        FakeNntpServer.started.clear()

    def test_own_security_per_service(self):
        mgr, secs, _f = manager()
        self.assertEqual(sorted(secs), ['nntp', 'pop3'])
        self.assertIs(mgr.security('nntp'), secs['nntp'])
        self.assertIs(mgr.sec, secs['pop3'])

    def test_apply_named_restarts_other_stays(self):
        mgr, _s, fcfg = manager(BOTH)
        self.assertEqual(mgr.apply(), (True, ''))
        pop, nntp = FakeServer.started[-1], FakeNntpServer.started[-1]
        self.assertIsInstance(nntp.ctx, NntpContext)
        self.assertEqual(mgr.apply(server='nntp'), (True, ''))
        self.assertIs(FakeServer.started[-1], pop)                 # POP3 not touched
        self.assertTrue(nntp.drained)
        fcfg.cfg['pop3']['max_conn'] = 4
        mgr.apply(server='nntp')
        self.assertIsNot(FakeServer.started[-1], pop)              # its settings changed: restarted
        self.assertTrue(pop.drained)

    def test_off_and_state(self):
        mgr, _s, fcfg = manager(BOTH)
        mgr.apply()
        fcfg.cfg['nntp']['on'] = False
        self.assertEqual(mgr.apply(server='nntp'), (False, 'off'))
        self.assertTrue(FakeNntpServer.started[-1].stopped)
        st = mgr.state()
        self.assertEqual((st['pop3']['running'], st['nntp']['running'], st['nntp']['problem']), (True, False, 'off'))
        self.assertEqual(st['nntp']['port'], 10095)

    def test_old_store_without_nntp(self):
        mgr, _s, fcfg = manager()
        fcfg.get_CFG_mail_srv = lambda: {'pop3': {'on': True, 'port': 10094}}
        self.assertEqual(mgr.apply(), (True, ''))
        self.assertEqual(set(mgr.state()), {'pop3', 'nntp'})

    def test_revoke_both(self):
        mgr, _s, _f = manager(BOTH)
        mgr.apply()
        self.assertEqual(mgr.revoke('MD1XYZ'), 2)
        self.assertEqual(FakeNntpServer.started[-1].revoked, ['MD1XYZ'])

    def test_stop(self):
        mgr, _s, _f = manager(BOTH)
        mgr.apply()
        mgr.stop()
        self.assertTrue(FakeServer.started[-1].stopped and FakeNntpServer.started[-1].stopped)

    def test_hints_per_service(self):
        mgr, _s, _f = manager({'pop3': {'on': False}, 'nntp': {'on': True, 'port': 10095, 'bind': '0.0.0.0',
                                                                'allow_plain': True}})
        hints = mgr.setup_hints()
        self.assertEqual([(h['check'], h['obj']) for h in hints], [('mail_plain', 'nntp'), ('mail_open', 'nntp')])
        self.assertIn('NNTP', hints[0]['text'] if 'text' in hints[0] else repr(hints[0]))

    def test_nntp_context(self):
        sec = FakeSec()
        ctx = make_nntp_context({'tls_cert': '', 'tls_key': ''}, None, lambda: None, sec, 'MD1BOX', 'MD1BOX.#NRW')
        self.assertIs(ctx.sec, sec)
        self.assertEqual(ctx.feed.own_call, 'MD1BOX')
        self.assertFalse(ctx.tls_ready)


if __name__ == '__main__':
    unittest.main()
