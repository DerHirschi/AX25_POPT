"""NNTP settings of the BBS (KOORDINATION>BBS-141, doc/protokolle/bbs_nntp.md 5, 9): cfg/mail_srv_cfg.py nntp
block, check_nntp, the port clash with POP3 and apply_form(server='nntp'). Own tests of DEV-BBS; no socket, no Tk."""
import unittest

from bbs.mail_server.cfg_apply import apply_form
from cfg.mail_srv_cfg import (NNTP_NUMBERS, check_nntp, check_pop3, getNew_mail_srv_cfg, normalize_mail_srv_cfg,
                              port_clash)
from pop3_fakes import FakeSec


class FakeCfg:
    def __init__(self, cfg=None):
        self.cfg = normalize_mail_srv_cfg(cfg or getNew_mail_srv_cfg())
        self.saves = 0

    def get_CFG_mail_srv(self):
        return normalize_mail_srv_cfg(self.cfg)

    def set_CFG_mail_srv(self, data):
        self.cfg = normalize_mail_srv_cfg(data)

    def request_save(self):
        self.saves += 1


class Mgr:
    """ the manager's API for apply_form: security(server), apply(server) -> (running, reason) of server """
    def __init__(self):
        self.secs = {'pop3': FakeSec(), 'nntp': FakeSec(), 'smtp': FakeSec()}
        self.applied = 0

    def security(self, server):
        return self.secs[server]

    def apply(self, server='pop3'):
        self.applied += 1
        return {'pop3': (False, 'off'), 'nntp': (True, '')}[server]


class TestNntpCfg(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_mail_srv_cfg()['nntp']
        self.assertFalse(cfg['on'])
        self.assertEqual((cfg['bind'], cfg['port'], cfg['allow_plain']), ('127.0.0.1', 0, False))
        self.assertEqual((cfg['group_prefix'], cfg['hide_rubrics']), ('bbs', []))
        self.assertEqual((cfg['idle_auth'], cfg['idle_trans']), (180, 600))
        self.assertEqual((cfg['max_conn'], cfg['max_conn_ip'], cfg['max_conn_call']), (8, 3, 3))
        self.assertEqual((cfg['max_over'], cfg['render_budget']), (1000, 32 * 1024 * 1024))

    def test_normalize(self):
        cfg = normalize_mail_srv_cfg({'nntp': {'on': 1, 'port': -5, 'idle_auth': 30, 'group_prefix': 'BBS',
                                               'hide_rubrics': ['ALLE', 'alle', 'ZUVIELEBUCHST', 'ALLE', 7, 'DX'],
                                               'evil': 1}})['nntp']
        self.assertFalse(cfg['on'])
        self.assertEqual(cfg['port'], 0)
        self.assertEqual(cfg['idle_auth'], 180)             # never below 3 min (RFC 3977 3.1)
        self.assertEqual(cfg['group_prefix'], 'bbs')        # capitals: not a valid prefix
        self.assertEqual(cfg['hide_rubrics'], ['ALLE', 'DX'])
        self.assertNotIn('evil', cfg)
        self.assertEqual(normalize_mail_srv_cfg({'nntp': 'x'})['nntp'], getNew_mail_srv_cfg()['nntp'])

    def test_check(self):
        base = getNew_mail_srv_cfg()['nntp']
        self.assertEqual(check_nntp(dict(base, on=True, port=10094, group_prefix='pr2', hide_rubrics=['ALLE'])), [])
        bad = check_nntp(dict(base, on=True, port=119, bind='kein.host', group_prefix='bbs.x', max_over=5,
                              hide_rubrics=['alle'], tls_cert='/a', evil=1))
        self.assertEqual(sorted(f for f, _k in bad),
                         ['bind', 'evil', 'group_prefix', 'hide_rubrics', 'max_over', 'port', 'tls_key'])
        self.assertEqual(check_nntp(dict(base, on=True)), [['port', 'mailsrv_err_port']])
        for key, (_d, low, high) in NNTP_NUMBERS.items():
            self.assertEqual(check_nntp(dict(base, **{key: low})), [], key)
            self.assertEqual(check_nntp(dict(base, **{key: high + 1})), [[key, 'mailsrv_err_range']], key)

    def test_port_clash(self):
        pop = dict(getNew_mail_srv_cfg()['pop3'], port=10094)
        nntp = getNew_mail_srv_cfg()['nntp']
        self.assertTrue(port_clash(dict(nntp, port=10094), pop))
        self.assertTrue(port_clash(dict(nntp, port=10094, bind='0.0.0.0'), pop))
        self.assertFalse(port_clash(dict(nntp, port=10095), pop))
        self.assertFalse(port_clash(dict(nntp, port=10094, bind='192.0.2.7'), pop))
        self.assertFalse(port_clash(dict(nntp, port=0), dict(pop, port=0)))
        self.assertEqual(check_nntp(dict(nntp, port=10094), pop), [['port', 'mailsrv_err_port_used']])
        self.assertEqual(check_pop3(pop, dict(nntp, port=10094)), [['port', 'mailsrv_err_port_used']])

    def test_import_keeps_local_listener(self):
        from cfg.schema import LOCAL_FIELDS, is_local_field
        for key in ('on', 'bind', 'port', 'tls_cert', 'tls_key', 'allow_plain'):
            self.assertTrue(is_local_field(key, LOCAL_FIELDS['bbs_mail_servers']), key)


class TestNntpApply(unittest.TestCase):
    def test_apply_nntp(self):
        mgr, fcfg = Mgr(), FakeCfg()
        res = apply_form({'on': True, 'port': 10095, 'hide_rubrics': ['ALLE']}, mgr, popt_cfg=fcfg, by='MD1BOX',
                         server='nntp')
        self.assertEqual(res, {'ok': True, 'errors': [], 'running': True, 'reason': ''})
        self.assertEqual(fcfg.cfg['nntp']['port'], 10095)
        self.assertEqual(fcfg.cfg['pop3'], getNew_mail_srv_cfg()['pop3'])        # the other server unchanged
        self.assertEqual(mgr.secs['nntp'].kinds('audit'),
                         [('audit', 'cfg_set', 'MD1BOX', {'keys': 'on,port,hide_rubrics'})])
        self.assertEqual(mgr.secs['pop3'].kinds('audit'), [])

    def test_apply_refused(self):
        fcfg = FakeCfg({'pop3': {'port': 10094}})
        mgr = Mgr()
        res = apply_form({'port': 10094}, mgr, popt_cfg=fcfg, server='nntp')
        self.assertEqual(res['errors'], [['port', 'mailsrv_err_port_used']])
        self.assertEqual((fcfg.saves, mgr.applied), (0, 0))
        self.assertFalse(apply_form({}, mgr, popt_cfg=fcfg, server='imap')['ok'])          # smtp is one since R70

    def test_apply_pop3_still_tuple(self):
        """ the pop3 result of a manager with two servers """
        mgr, fcfg = Mgr(), FakeCfg()
        res = apply_form({'port': 10096}, mgr, popt_cfg=fcfg)
        self.assertEqual((res['running'], res['reason']), (False, 'off'))


if __name__ == '__main__':
    unittest.main()
