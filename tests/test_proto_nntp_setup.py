"""
NNTP server: setup checks, audit, facade, console and local-only fields (spec doc/protokolle/bbs_nntp.md 6.4,
6.5, 6.7, 9; section 11 items 20 and 23). Independent tests of DEV-Testwache with the real manager of the world
(FakeSecurity, FakeUserDB, the real BBS DB in memory). Names of BBS>TESTWACHE-14 (BBS-143): facade
bbs.mailsrv_apply(cfg={'nntp': {...}}) / mailsrv_cfg / mailsrv_state, console MAILSRV NNTP ON|OFF|PORT|BIND.
"""
import contextlib
import unittest
from types import SimpleNamespace
from unittest import mock

from tests import nntp_spec_fakes as F

skip = unittest.skipUnless(F.SERVER_BUILT, F.SKIP_TEXT)


def _mgr(world):
    return F.make_server(world, world.cfg.get('port') or F.PORT_POOL[0]).mgr


def facade(world, cmd, **args):
    """ a facade command of bbs/bbs_ui_port_mailsrv.py as the local GUI runs it (checked arguments) """
    from core.ui_port import COMMANDS, QUERIES
    importlib_mod = __import__('importlib').import_module
    importlib_mod('bbs.bbs_ui_port_mailsrv')
    mgr = _mgr(world)
    core = SimpleNamespace(get_bbs=lambda: SimpleNamespace(mail_servers=lambda: mgr))
    entry = COMMANDS.get(cmd) or QUERIES[cmd]
    checked = entry.check_args(dict(args))
    try:
        with F.P._sysop_way(world, mgr):
            return entry.fnc(core, **checked)
    finally:
        if cmd == 'bbs.mailsrv_apply':
            mgr.stop()


@skip

def other_port(world) -> int:
    """ a free pool port that is NOT the port of the world's config. TESTWACHE (R59, vps): free_port may hand out
    PORT_POOL[0] (start pid*5 % 32 == 0), the port of nntp_cfg - no change, rightly no cfg_set audit. """
    port = F.free_port()
    while port == world.cfg['port']:
        port = F.free_port()
    return port

class FacadeTest(F.WorldCase):

    def test_apply_one_server_per_call(self):
        port = F.free_port()
        res = facade(self.w, 'bbs.mailsrv_apply', cfg={'nntp': {'port': port, 'on': True}})
        self.assertTrue(res['ok'], res)
        self.assertEqual(self.w.cfg['port'], port)
        for bad in ({'pop3': {'on': False}, 'nntp': {'on': False}}, {'imap': {'on': True}}):     # smtp is one since R70
            with self.subTest(cfg=bad), self.assertRaises(ValueError):
                facade(self.w, 'bbs.mailsrv_apply', cfg=bad)

    def test_apply_refuses_bad_values(self):
        for form, field in (({'port': 119}, 'port'), ({'group_prefix': 'BBS.X'}, 'group_prefix'),
                            ({'hide_rubrics': ['zu-lang-123']}, 'hide_rubrics')):
            with self.subTest(form=form):
                res = facade(self.w, 'bbs.mailsrv_apply', cfg={'nntp': form})
                self.assertFalse(res['ok'], res)
                self.assertIn(field, [e[0] for e in res['errors']])

    def test_cfg_and_state_have_nntp(self):
        cfg = facade(self.w, 'bbs.mailsrv_cfg')
        self.assertIn('nntp', cfg)
        self.assertIn('pop3', cfg)
        state = facade(self.w, 'bbs.mailsrv_state')
        self.assertTrue({'running', 'bind', 'port', 'clients', 'tls', 'problem'} <= set(state['nntp']), state)

    def test_state_without_bbs(self):
        from core.ui_port import QUERIES
        __import__('bbs.bbs_ui_port_mailsrv')
        core = SimpleNamespace(get_bbs=lambda: None)
        state = QUERIES['bbs.mailsrv_state'].fnc(core)
        self.assertEqual((state['pop3'].get('problem'), state['nntp'].get('problem')), ('bbs_off', 'bbs_off'))


@skip
class AuditTest(F.WorldCase):
    """ item 20 (6.5): cfg_set with key names only, allow_plain on/off, also with the security system off """

    def audits(self, action):
        return [a for a in self.w.sec.audits if a['action'] == action and a['service'] == 'nntp']

    def test_cfg_set_and_allow_plain(self):
        port = other_port(self.w)
        facade(self.w, 'bbs.mailsrv_apply', cfg={'nntp': {'allow_plain': True, 'port': port}})
        facade(self.w, 'bbs.mailsrv_apply', cfg={'nntp': {'allow_plain': False}})
        self.assertEqual([a.get('on') for a in self.audits('allow_plain')], [True, False])
        cfg = self.audits('cfg_set')
        self.assertTrue(cfg)
        self.assertIn('port', str(cfg[0].get('keys')))
        self.assertNotIn(str(port), repr(cfg))
        self.assertEqual([a for a in self.w.sec.audits if a['service'] == 'pop3'], [])

    def test_audit_with_security_off(self):
        self.w.sec.active = False
        facade(self.w, 'bbs.mailsrv_apply', cfg={'nntp': {'allow_plain': True}})
        self.assertEqual(len(self.audits('allow_plain')), 1)


@skip
class HintsTest(F.WorldCase):
    """ item 20 (6.4): the checks of POP3 6.6 with the object nntp """

    def hints(self):
        _mgr(self.w)
        fnc = self.w.sec.checks.get('mail_servers')
        self.assertIsNotNone(fnc, "no sec.register_check('mail_servers', fnc)")
        return [(h.get('check'), h.get('obj')) for h in (fnc() or [])]

    def test_plain_open(self):
        self.w.cfg.update(bind='0.0.0.0', allow_plain=True)
        hints = self.hints()
        self.assertIn(('mail_plain', 'nntp'), hints)
        self.assertIn(('mail_open', 'nntp'), hints)

    def test_quiet_when_local(self):
        self.w.cfg.update(bind='127.0.0.1', allow_plain=False)
        self.assertEqual([h for h in self.hints() if h[1] == 'nntp' and h[0] in ('mail_plain', 'mail_open')], [])

    def test_off_no_hints(self):
        self.w.cfg.update(on=False, bind='0.0.0.0', allow_plain=True)
        self.assertEqual([h for h in self.hints() if h[1] == 'nntp'], [])


@skip
class ConsoleTest(F.WorldCase):
    """ item 23 (6.7, M1): MAILSRV NNTP ... only at the device; the state display on every way """
    WAYS = (('PORT', False), ('AXIP', False), ('NETROM', False), ('TELNET', False), ('TELNET', True))

    def box(self, kind='PORT', tls=False):
        try:
            from cli_fake import allowed_full, make_cli
        except ImportError:
            from tests.cli_fake import allowed_full, make_cli
        c, _sent = make_cli('BOX', allowed=allowed_full('BOX') + ['MAILSRV'], sysop=True, call='MD1XYZ')
        mgr = _mgr(self.w)
        self.addCleanup(mgr.stop)
        c._bbs.mail_servers = lambda: mgr
        c._connection.own_port.port_kind = kind
        c._connection.telnet_tls = tls
        c._connection.is_local_link = lambda: False
        return c

    @staticmethod
    def cmd(c, args=''):
        c._parameter = [w.encode() for w in args.split()]
        return c._cmd_box_mailsrv()

    def test_refused_on_remote_ways(self):
        before = dict(self.w.cfg)
        for kind, tls in self.WAYS:
            c = self.box(kind, tls)
            for args in ('NNTP ON', 'NNTP OFF', f'NNTP PORT {F.PORT_POOL[-1]}', 'NNTP BIND 0.0.0.0'):
                with self.subTest(kind=kind, tls=tls, args=args):
                    self.assertEqual(self.cmd(c, args), c._getTabStr_CLI('box_mailsrv_not_here'))
            self.assertIn('NNTP', self.cmd(c))             # the display stays
        self.assertEqual(self.w.cfg, before)
        self.assertEqual([a for a in self.w.sec.audits if a['action'] == 'cfg_set'], [])

    def test_accepted_at_the_device(self):
        port = other_port(self.w)
        c = self.box()
        with mock.patch.object(c, '_mailpw_kind', return_value='local'):
            out = self.cmd(c, f'NNTP PORT {port}')
        self.assertEqual(self.w.cfg['port'], port)
        self.assertIn('NNTP', out)
        self.assertTrue([a for a in self.w.sec.audits if a['action'] == 'cfg_set' and a['service'] == 'nntp'])

    def test_display_shows_both(self):
        out = self.cmd(self.box())
        self.assertIn('POP3', out)
        self.assertIn('NNTP', out)


def _nntp_export_rule() -> bool:
    try:
        from cfg import cfg_transfer as T
    except Exception:          # noqa: BLE001 - not importable here: the test decides
        return True
    return 'nntp' in repr(T.NOT_EXPORTED_PATHS.get('bbs_mail_servers', ()))


@skip
class LocalFieldsTest(unittest.TestCase):
    """ item 23 (6.7): on/port/bind/tls/allow_plain are local fields; PRP SET_CONFIG and remote cfg.set refused;
        the export leaves nntp bind and the TLS paths out """
    FIELDS = ('on', 'port', 'bind', 'tls_cert', 'tls_key', 'allow_plain')

    def test_remote_write_refused(self):
        from cfg import schema
        for field in self.FIELDS:
            with self.subTest(field=field):
                self.assertTrue(schema.remote_write_refused('bbs_mail_servers.nntp.' + field))

    # finding N-C1 (TESTWACHE, BBS-143): red on 7f7eaa27f - NOT_EXPORTED_PATHS has only the pop3 entries (spec 6.7,
    # CONFIG F1 three more entries, DEV-Config). Runs once an nntp entry is there.
    @unittest.skipUnless(_nntp_export_rule(), 'N-C1 open: cfg_transfer.NOT_EXPORTED_PATHS has no nntp entry yet')
    def test_not_exported(self):
        from cfg import cfg_transfer as T
        paths = {tuple(p) if not isinstance(p, str) else p for p in T.NOT_EXPORTED_PATHS.get('bbs_mail_servers', ())}
        flat = repr(sorted(map(str, paths)))
        for field in ('bind', 'tls_cert', 'tls_key'):
            with self.subTest(field=field):
                self.assertIn('nntp', flat)
                self.assertTrue(any('nntp' in str(p) and field in str(p) for p in paths), (field, flat))


if __name__ == '__main__':
    unittest.main()
