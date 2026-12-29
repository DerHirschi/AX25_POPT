"""Mail servers of the BBS: manager, facade bbs.mailsrv_*, BOX commands MAILSRV/MAILACC/MAILPW, mail password
(KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 6.6-6.9, 6.15, 6.16, 9). Own tests of DEV-BBS. No socket, no Tk;
invented calls; the passwords are invented test values."""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ports.telnet import telnet_auth
from bbs import bbs_ui_port_mailsrv  # noqa: F401  (registers the names)
from bbs.mail_server import mail_auth
from bbs.mail_server.cfg_apply import apply_form, check_pop3
from bbs.mail_server.manager import MailServers
from cfg.mail_srv_cfg import getNew_mail_srv_cfg, normalize_mail_srv_cfg
from core.ui_port import COMMANDS, QUERIES
from bbs_facade_world import FacadeWorld
from bbs_settings_link import DirectLink
from pop3_fakes import FakeSec
from ui_port_area_check import AreaContract

PW = 'geheim-beispiel'


class Records(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


def capture(test):
    rec = Records()
    root = logging.getLogger()
    loggers = [root] + [logging.getLogger(n) for n in list(logging.root.manager.loggerDict)]
    for lg in loggers:
        lg.addHandler(rec)
        test.addCleanup(lg.removeHandler, rec)
    return rec


class UserDB:
    def __init__(self, **entries):
        self.db = dict(entries)
        self.saved = 0

    def get_entry(self, call, add_new=False):
        return self.db.get(call)

    def save_data(self):
        self.saved += 1


def entry(access=True, pw='', blocked=False):
    return SimpleNamespace(mail_access=access, mail_pw=telnet_auth.hash_password(pw, iterations=1000) if pw else '',
                           blocked=blocked)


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


class FakeServer:
    started = []

    def __init__(self, cfg, ctx):
        self.cfg, self.ctx = cfg, ctx
        self.running = False
        self.revoked = []
        self.drained = False
        self.stopped = False

    def start(self):
        self.running = True
        FakeServer.started.append(self)
        return True, ''

    def drain(self):
        self.drained = True
        return True

    def stop(self, unregister=True):
        self.running = False
        self.stopped = True

    def revoke(self, call):
        self.revoked.append(call)
        return 1

    def status(self):
        return {'running': self.running, 'problem': '', 'clients': 0, 'logged_in': 0, 'tls': False,
                'tls_reason': 'tls_off', 'bind': self.cfg['bind'], 'port': self.cfg['port']}


class AuditSec:
    """ core.security.get_security() for the UserDB audits (UserDB/mail_access.py) """
    def __init__(self, sec):
        self.sec = sec

    def audit(self, service, action, call='', ip='', **detail):
        self.sec.calls.append(('audit', action, detail.get('user', ''), dict(detail, service=service)))


def manager(users=None, cfg=None, test=None):
    """ test: also the revocation hook of the UserDB (removed at the end) and its audits """
    fcfg = FakeCfg(cfg)
    bbs = SimpleNamespace(get_userDB=lambda: users, get_pms_cfg=lambda: {'user': 'MD1BOX', 'regio': '#NRW.DEU.EU'},
                          _db=None)
    sec = FakeSec()
    mgr = MailServers(bbs, cfg_store=fcfg, server_cls=FakeServer, security_cls=lambda _s: sec,
                      revocations=test is not None)
    if test is not None:
        test.addCleanup(mgr.close)
        patcher = mock.patch('core.security.get_security', return_value=AuditSec(sec))
        patcher.start()
        test.addCleanup(patcher.stop)
    return mgr, sec, fcfg


ON = {'pop3': {'on': True, 'port': 10094}}


class TestMailAuth(unittest.TestCase):
    def auth(self, **entries):
        return mail_auth.MailAuth(lambda: UserDB(**entries), locked_calls=lambda: [{'call': 'MD1LCK', 'left': 30}])

    def test_check_order_and_reasons(self):
        a = self.auth(MD1XYZ=entry(pw=PW), MD1NOA=entry(access=False, pw=PW), MD1NPW=entry(),
                      MD1BAN=entry(pw=PW, blocked=True), MD1LCK=entry(pw=PW))
        self.assertEqual(a.check('md1xyz-7', PW), (True, 'ok'))
        self.assertEqual(a.check('MD1XYZ', 'falsch-beispiel'), (False, 'password'))
        self.assertEqual(a.check('MD9UNK', PW), (False, 'unknown'))
        self.assertEqual(a.check('MD1NOA', PW), (False, 'no_access'))
        self.assertEqual(a.check('MD1NPW', PW), (False, 'no_password'))
        self.assertEqual(a.check('MD1BAN', PW), (False, 'locked'))
        self.assertEqual(a.check('MD1LCK', PW), (False, 'locked'))

    def test_missing_fields_mean_no_access(self):
        a = self.auth(MD1OLD=SimpleNamespace(blocked=False))       # an entry from before the UserDB fields
        self.assertEqual(a.check('MD1OLD', PW), (False, 'no_access'))

    def test_dummy_hash_for_refusals(self):
        a = self.auth(MD1NOA=entry(access=False, pw=PW))
        with mock.patch.object(mail_auth, 'dummy_verify') as dummy:
            a.check('MD9UNK', PW)
            a.check('MD1NOA', PW)
        self.assertEqual(dummy.call_count, 2)

    def test_fail_closed(self):
        def broken():
            raise RuntimeError('userdb')
        a = mail_auth.MailAuth(broken)
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(a.check('MD1XYZ', PW), (False, 'error'))
        with self.assertLogs('PoPT', 'ERROR'):
            self.assertFalse(a.still_allowed('MD1XYZ', 'x'))
        a = self.auth(MD1XYZ=entry(pw=PW))
        with mock.patch.object(mail_auth, 'verify_password', side_effect=ValueError('hash')), \
                self.assertLogs('PoPT', 'ERROR'):
            self.assertEqual(a.check('MD1XYZ', PW), (False, 'error'))

    def test_still_allowed(self):
        ent = entry(pw=PW)
        a = mail_auth.MailAuth(lambda: UserDB(MD1XYZ=ent))
        fp = a.fingerprint('MD1XYZ')
        self.assertTrue(a.still_allowed('MD1XYZ', fp))
        ent.mail_pw = telnet_auth.hash_password('anders-beispiel', iterations=1000)
        self.assertFalse(a.still_allowed('MD1XYZ', fp))
        ent.mail_pw, ent.mail_access = fp, False
        self.assertFalse(a.still_allowed('MD1XYZ', fp))

    def test_still_allowed_sees_bans(self):
        """ SECURITY-278 K2: a ban during the session - UserDB flag, global block list, BBS login lock """
        ent = entry(pw=PW)
        locked = []
        a = mail_auth.MailAuth(lambda: UserDB(MD1XYZ=ent), locked_calls=lambda: locked)
        fp = a.fingerprint('MD1XYZ')
        self.assertTrue(a.still_allowed('MD1XYZ-2', fp))
        ent.blocked = True
        self.assertFalse(a.still_allowed('MD1XYZ', fp))
        ent.blocked = False
        with mock.patch('UserDB.rights_manager.POPT_CFG', SimpleNamespace(global_rights={'block_list': ['MD1XYZ']})):
            self.assertFalse(a.still_allowed('MD1XYZ', fp))
        locked.append({'call': 'MD1XYZ', 'left': 30})
        self.assertFalse(a.still_allowed('MD1XYZ', fp))
        locked[0]['left'] = 0
        self.assertTrue(a.still_allowed('MD1XYZ', fp))

    def test_password_rules_and_ways(self):
        self.assertEqual(mail_auth.password_problem('kurz'), 'box_mailpw_short')
        self.assertEqual(mail_auth.password_problem('x' * 65), 'box_mailpw_long')
        self.assertEqual(mail_auth.password_problem('mit\x1bsteuer'), 'box_mailpw_bad')
        self.assertEqual(mail_auth.password_problem(PW), '')
        for kind in ('port', 'axip', 'netrom', 'telnet', '', 'PORT'):
            self.assertFalse(mail_auth.may_set_here(kind), kind)
        for kind in ('gui', 'local', 'telnet_tls'):
            self.assertTrue(mail_auth.may_set_here(kind), kind)


class TestManager(unittest.TestCase):
    def test_off_by_default(self):
        mgr, _sec, _cfg = manager()
        self.assertEqual(mgr.apply(), (False, 'off'))
        self.assertFalse(mgr.state()['pop3']['running'])

    def test_apply_drain_stop(self):
        FakeServer.started = []
        mgr, sec, fcfg = manager(cfg=ON)
        self.assertEqual(mgr.apply(), (True, ''))
        first = FakeServer.started[-1]
        self.assertEqual(mgr.apply(), (True, ''))                 # new settings: the old one drains
        self.assertTrue(first.drained)
        self.assertIs(FakeServer.started[-1].ctx.locks, first.ctx.locks)      # one lock table for both
        self.assertEqual(mgr.revoke('MD1XYZ'), 2)                 # also the drained one
        fcfg.cfg['pop3']['on'] = False
        self.assertEqual(mgr.apply(), (False, 'off'))
        self.assertTrue(first.stopped and FakeServer.started[-1].stopped)
        self.assertEqual(sec.kinds('register_check'), [('register_check', 'mail_servers')])

    def test_set_password(self):
        ent = entry()
        users = UserDB(MD1XYZ=ent)
        mgr, sec, _cfg = manager(users, cfg=ON, test=self)
        mgr.apply()
        rec = capture(self)
        self.assertEqual(mgr.set_password('MD1XYZ', PW, by='MD1BOX', kind='radio'), 'box_mailpw_not_here')
        self.assertEqual(ent.mail_pw, '')
        self.assertEqual(mgr.set_password('MD1XYZ', 'kurz', kind='gui'), 'box_mailpw_short')
        self.assertEqual(mgr.set_password('MD9UNK', PW, kind='gui'), 'box_mailpw_unknown')
        self.assertEqual(mgr.set_password('MD1XYZ-3', PW, by='gui', kind='gui'), '')
        self.assertNotEqual(ent.mail_pw, PW)
        self.assertTrue(telnet_auth.verify_password(PW, ent.mail_pw))
        self.assertEqual(FakeServer.started[-1].revoked, [])     # a first password takes nothing away
        self.assertEqual(mgr.set_password('MD1XYZ', 'anders-beispiel', by='gui', kind='gui'), '')
        self.assertEqual(users.saved, 2)                          # the replacement saved at once (6.16)
        self.assertEqual(FakeServer.started[-1].revoked, ['MD1XYZ'])
        audit = sec.kinds('audit')[-1]
        self.assertEqual(audit[1:3], ('mail_pw_set', 'MD1XYZ'))
        self.assertEqual(audit[3]['by'], 'gui')
        self.assertEqual(len(sec.kinds('audit')), 2)              # one audit per change (the UserDB's)
        self.assertNotIn(PW, repr(sec.calls))
        self.assertFalse([line for line in rec.lines if PW in line or ent.mail_pw in line])
        self.assertEqual(mgr.set_password('MD1XYZ', '', kind='gui'), '')
        self.assertEqual(ent.mail_pw, '')
        self.assertEqual(sec.kinds('audit')[-1][1], 'mail_pw_clear')

    def test_set_access(self):
        ent = entry(access=False)
        mgr, sec, _cfg = manager(UserDB(MD1XYZ=ent), cfg=ON, test=self)
        mgr.apply()
        self.assertEqual(mgr.set_access('MD9UNK', True, by='gui'), 'box_mailpw_unknown')
        self.assertEqual(mgr.set_access('MD1XYZ', True, by='SYSOP'), '')
        self.assertTrue(ent.mail_access)
        self.assertEqual(FakeServer.started[-1].revoked, [])
        self.assertEqual(mgr.set_access('MD1XYZ', False, by='SYSOP'), '')
        self.assertEqual(FakeServer.started[-1].revoked, ['MD1XYZ'])
        self.assertEqual([a[1] for a in sec.kinds('audit')], ['mail_access_set', 'mail_access_clear'])
        self.assertEqual(mgr.users(), [])
        ent.mail_access = True
        self.assertEqual(mgr.users(), [{'call': 'MD1XYZ', 'access': True, 'pw': False}])

    def test_hints(self):
        for cfg, want in (({'pop3': {'on': True, 'port': 10094}}, []),
                          ({'pop3': {'on': True, 'port': 10094, 'bind': '0.0.0.0', 'allow_plain': True}},
                           ['mail_plain', 'mail_open']),
                          ({'pop3': {'on': False, 'port': 10094, 'bind': '0.0.0.0'}}, [])):
            mgr, sec, _cfg = manager(cfg=cfg)
            self.assertEqual([h['check'] for h in mgr.setup_hints()], want, cfg)
        mgr = manager(cfg={'pop3': {'on': True, 'port': 10094, 'bind': '0.0.0.0', 'allow_plain': True}})[0]
        hints = {h['check']: h for h in mgr.setup_hints()}
        self.assertEqual(hints['mail_plain']['args'], {'service': 'pop3', 'addr': '0.0.0.0'})
        self.assertEqual(hints['mail_open']['args'], {'service': 'pop3', 'port': 10094})
        self.assertEqual({h['obj'] for h in hints.values()}, {'pop3'})
        mgr, sec, _cfg = manager(cfg={'pop3': {'on': True, 'port': 10094, 'bind': '::'}})
        sec.whitelist_on = lambda: True
        self.assertEqual(mgr.setup_hints(), [])

    def test_hint_no_rule(self):
        mgr, sec, _cfg = manager(cfg=ON)
        sec.rule_mode = lambda rule: 'off' if rule == 'login_fail' else 'ban'
        hints = mgr.setup_hints()
        self.assertEqual([h['check'] for h in hints], ['mail_no_rule'])
        self.assertEqual(hints[0]['args'], {'service': 'pop3'})

    def test_hint_never_raises(self):
        mgr, sec, _cfg = manager(cfg=ON)
        sec.rule_mode = mock.Mock(side_effect=RuntimeError('x'))
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(mgr.setup_hints(), [])


class TestCfgApply(unittest.TestCase):
    def test_checks(self):
        base = getNew_mail_srv_cfg()['pop3']
        self.assertEqual(check_pop3(dict(base, on=True, port=10094)), [])
        bad = check_pop3(dict(base, on=True, port=80, bind='kein.host', dele_mode='hart', max_conn=0,
                              tls_cert='/a', evil=1))
        self.assertEqual(sorted(f for f, _k in bad), ['bind', 'dele_mode', 'evil', 'max_conn', 'port', 'tls_key'])
        self.assertEqual(check_pop3(dict(base, on=True)), [['port', 'mailsrv_err_port']])

    def test_apply_saves_audits_restarts(self):
        mgr, sec, fcfg = manager()
        res = apply_form({'on': True, 'port': 10094, 'allow_plain': True}, mgr, popt_cfg=fcfg)
        self.assertEqual(res, {'ok': True, 'errors': [], 'running': True, 'reason': ''})    # started with the new cfg
        self.assertEqual(fcfg.cfg['pop3']['port'], 10094)
        self.assertEqual(fcfg.saves, 1)
        actions = [a[1] for a in sec.kinds('audit')]
        self.assertEqual(actions, ['allow_plain', 'cfg_set'])
        self.assertEqual(sec.kinds('audit')[1][3], {'keys': 'on,port'})
        self.assertEqual([a[2] for a in sec.kinds('audit')], ['gui', 'gui'])      # K1: who - the local GUI
        apply_form({'port': 10095}, mgr, popt_cfg=fcfg, by='MD1BOX')
        self.assertEqual(sec.kinds('audit')[-1][1:3], ('cfg_set', 'MD1BOX'))      # the sysop at the console

    def test_apply_refused_saves_nothing(self):
        mgr, sec, fcfg = manager()
        res = apply_form({'on': True, 'port': 80}, mgr, popt_cfg=fcfg)
        self.assertFalse(res['ok'])
        self.assertEqual(fcfg.saves, 0)
        self.assertEqual(sec.kinds('audit'), [])


class StubMgr:
    def __init__(self):
        self.sec = FakeSec()
        self.calls = []

    def state(self):
        return {'pop3': {'running': True, 'problem': '', 'bind': '127.0.0.1', 'port': 10094, 'clients': 1,
                         'logged_in': 1, 'tls': False, 'tls_reason': 'tls_off', 'on': True, 'allow_plain': False,
                         'security': True}}

    def users(self):
        return [{'call': 'MD1XYZ', 'access': True, 'pw': True}]

    @staticmethod
    def cfg():
        return getNew_mail_srv_cfg()

    def apply(self):
        self.calls.append(('apply',))
        return True, ''

    def set_password(self, call, password, by='', kind='gui', ip=''):
        self.calls.append(('set_password', call, by, kind))
        return ''

    def set_access(self, call, on, by='', ip=''):
        self.calls.append(('set_access', call, on, by))
        return ''


def bbs_with(mgr):
    bbs = mock.MagicMock()
    bbs.mail_servers.return_value = mgr
    return bbs


class TestFacadeContract(AreaContract, unittest.TestCase):
    MODULE = 'bbs.bbs_ui_port_mailsrv'
    AREA = 'bbs'
    SAMPLE_ARGS = {'cfg': {'pop3': {'max_conn': 8}}, 'call': 'MD1XYZ', 'password': PW, 'on': True}

    def make_core(self):
        core = FacadeWorld(self, bbs_with(StubMgr()), role='admin').core
        del core.ui_jobs._ensure_worker
        return core


class TestFacade(unittest.TestCase):
    def setUp(self):
        self.mgr = StubMgr()
        self.link = DirectLink(bbs_with(self.mgr))

    def ask(self, name, **args):
        way = self.link.query_then if name in QUERIES else self.link.request
        return way(name, **args).poll()

    def test_registered(self):
        # KOORDINATION>BBS-226 (Security 770): the state is open to the net, addresses masked
        for name, slow, local in (('bbs.mailsrv_cfg', False, True), ('bbs.mailsrv_state', False, False),
                                  ('bbs.mailsrv_users', True, True)):
            q = QUERIES[name]
            self.assertEqual((q.role, q.slow, q.local_only), ('admin', slow, local), name)
        for name in ('bbs.mailsrv_apply', 'bbs.mailsrv_set_pw', 'bbs.mailsrv_set_access'):
            c = COMMANDS[name]
            self.assertEqual((c.role, c.slow, c.result, c.local_only), ('admin', True, True, True), name)

    def test_reads(self):
        self.assertEqual(self.ask('bbs.mailsrv_state')[1]['pop3']['port'], 10094)
        self.assertEqual(self.ask('bbs.mailsrv_users'), ('ok', [{'call': 'MD1XYZ', 'access': True, 'pw': True}]))
        self.assertEqual(set(self.ask('bbs.mailsrv_cfg')[1]), {'pop3', 'nntp', 'smtp'})

    def test_bbs_off(self):
        link = DirectLink(None)
        self.assertEqual(link.request('bbs.mailsrv_state').poll()[1]['pop3']['problem'], 'bbs_off')
        self.assertEqual(link.query_then('bbs.mailsrv_users').poll(), ('ok', []))
        self.assertEqual(link.request('bbs.mailsrv_set_pw', call='MD1XYZ', password=PW).poll()[0], 'err')

    def test_set_pw_and_access(self):
        self.assertEqual(self.ask('bbs.mailsrv_set_pw', call='MD1XYZ', password=PW), ('ok', ''))
        self.assertEqual(self.mgr.calls[-1], ('set_password', 'MD1XYZ', 'gui', 'gui'))
        self.assertEqual(self.ask('bbs.mailsrv_set_pw', call='MD1XYZ', password='x' * 65), ('ok', 'box_mailpw_long'))
        self.assertEqual(self.ask('bbs.mailsrv_set_access', call='MD1XYZ', on=False), ('ok', ''))
        self.assertEqual(self.mgr.calls[-1], ('set_access', 'MD1XYZ', False, 'gui'))

    def test_apply_bad_form(self):
        self.assertEqual(self.ask('bbs.mailsrv_apply', cfg={'smtp': {}})[0], 'err')
        self.assertEqual(self.ask('bbs.mailsrv_apply', cfg={'pop3': {}, 'nntp': {}})[0], 'err')    # one per call
        res = self.ask('bbs.mailsrv_apply', cfg={'pop3': {'on': True, 'port': 80}})
        self.assertEqual(res[0], 'ok')
        self.assertFalse(res[1]['ok'])
        self.assertEqual(self.mgr.calls, [])

    def test_password_redacted_over_the_facade(self):
        """ a network client: the audit of the command carries no password (S5 redaction) """
        from core.ui_port.leaks import redact
        self.assertEqual(redact({'call': 'MD1XYZ', 'password': PW})['password'], '***')


class TestBoxCommands(unittest.TestCase):
    def box(self, sysop=True, kind=None, tls=False, login=False):
        from cli_fake import allowed_full, make_cli
        c, sent = make_cli('BOX', allowed=allowed_full('BOX') + ['MAILSRV', 'MAILACC', 'MAILPW'], sysop=sysop,
                           call='MD1XYZ')
        self.mgr = StubMgr()
        c._bbs.mail_servers = lambda: self.mgr
        port = c._connection.own_port
        port.port_kind = kind or 'PORT'
        c._connection.telnet_tls = tls
        c._connection.is_local_link = lambda: False
        c._user_login_passed = login
        return c

    @staticmethod
    def cmd(c, cmd, args=''):
        c._parameter = [w.encode() for w in args.split()]
        return getattr(c, '_cmd_box_' + cmd)()

    def test_mailsrv_state_and_rights(self):
        c = self.box()
        self.assertIn('POP3', self.cmd(c, 'mailsrv'))
        self.assertIn('10094', self.cmd(c, 'mailsrv'))
        c = self.box(sysop=False)
        self.assertEqual(self.cmd(c, 'mailsrv'), c._getTabStr_CLI('bbs_hold_no_right'))
        self.assertEqual(self.cmd(c, 'mailacc', 'MD1ABC ON'), c._getTabStr_CLI('bbs_hold_no_right'))

    def test_mailsrv_switch(self):
        c = self.box()
        with mock.patch('bbs.mail_server.cfg_apply.apply_form',
                        return_value={'ok': True, 'errors': [], 'running': True, 'reason': ''}) as apply, \
                mock.patch.object(c, '_mailpw_kind', return_value='local'):
            self.cmd(c, 'mailsrv', 'POP3 PORT 10094')
            self.cmd(c, 'mailsrv', 'pop3 on')
        self.assertEqual([a.args[0] for a in apply.call_args_list], [{'port': 10094}, {'on': True}])
        self.assertEqual({a.kwargs['by'] for a in apply.call_args_list}, {'MD1XYZ'})   # K1: the sysop's call
        self.assertEqual(self.cmd(c, 'mailsrv', 'POP3 LAUT'), c._getTabStr_CLI('box_mailsrv_usage'))

    def test_mailsrv_changes_only_at_the_device(self):
        """ SECURITY-278 M1, spec 6.15: ON/OFF/PORT/BIND over radio, AXIP, NET/ROM and Telnet (also with TLS)
            refused, nothing saved; the state display stays on every way """
        for kind, tls in (('PORT', False), ('AXIP', False), ('NETROM', False), ('TELNET', False), ('TELNET', True)):
            c = self.box(kind=kind, tls=tls)
            with mock.patch('bbs.mail_server.cfg_apply.apply_form') as apply:
                for args in ('POP3 ON', 'POP3 OFF', 'POP3 PORT 10094', 'POP3 BIND 0.0.0.0'):
                    self.assertEqual(self.cmd(c, 'mailsrv', args), c._getTabStr_CLI('box_mailsrv_not_here'),
                                     (kind, tls, args))
            apply.assert_not_called()
            self.assertIn('10094', self.cmd(c, 'mailsrv'))

    def test_mailacc(self):
        c = self.box()
        self.assertIn('MD1ABC', self.cmd(c, 'mailacc', 'md1abc OFF'))
        self.assertEqual(self.mgr.calls[-1], ('set_access', 'md1abc', False, 'MD1XYZ'))
        self.assertEqual(self.cmd(c, 'mailacc', 'MD1ABC'), c._getTabStr_CLI('box_mailacc_usage'))

    def test_mailpw_refused_on_insecure_ways(self):
        for kind, tls in (('PORT', False), ('AXIP', False), ('NETROM', False), ('TELNET', False)):
            c = self.box(kind=kind, tls=tls, login=True)
            self.assertEqual(self.cmd(c, 'mailpw'), c._getTabStr_CLI('box_mailpw_not_here'), kind)
            self.assertIsNone(c._mailpw_pending)

    def test_mailpw_dialog_over_telnet_tls(self):
        c = self.box(sysop=False, kind='TELNET', tls=True, login=True)
        self.assertIn('MD1XYZ', self.cmd(c, 'mailpw'))
        self.assertEqual(c._mailpw_answer(PW.encode() + b'\r'), c._getTabStr_CLI('box_mailpw_again'))
        out = c._mailpw_answer(PW.encode() + b'\r')
        self.assertIn('MD1XYZ', out)
        self.assertEqual(self.mgr.calls[-1], ('set_password', 'MD1XYZ', 'MD1XYZ', 'telnet_tls'))
        self.assertIsNone(c._mailpw_pending)

    def test_mailpw_mismatch_and_other_call(self):
        c = self.box(sysop=False, kind='TELNET', tls=True, login=True)
        self.cmd(c, 'mailpw')
        c._mailpw_answer(b'eins-beispiel')
        self.assertEqual(c._mailpw_answer(b'zwei-beispiel'), c._getTabStr_CLI('box_mailpw_mismatch'))
        self.assertEqual(self.mgr.calls, [])
        self.assertEqual(self.cmd(c, 'mailpw', 'MD1ABC'), c._getTabStr_CLI('bbs_hold_no_right'))
        c = self.box(sysop=False, kind='TELNET', tls=True, login=False)
        self.assertEqual(self.cmd(c, 'mailpw'), c._getTabStr_CLI('box_mailpw_login_first'))

    def test_mailpw_never_logged(self):
        rec = capture(self)
        c = self.box(sysop=False, kind='TELNET', tls=True, login=True)
        self.cmd(c, 'mailpw')
        c._mailpw_answer(PW.encode())
        c._mailpw_answer(PW.encode())
        self.assertFalse([line for line in rec.lines if PW in line])


if __name__ == '__main__':
    unittest.main()
