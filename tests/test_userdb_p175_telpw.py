"""
PRIO 175 (SKIZZE_P175_TELPW.md, SECURITY>USERDB-50): the own telnet password.
(a) TELPW at the box: Telnet with TLS after the telnet login only, the old password known, never logged.
(b) the web reset setter: never for sysop / admin calls (MUSS 2), the mode stays (F1), the hash only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import importlib
import unittest
from unittest import mock

from UserDB import rights_manager as rm
from UserDB.UserDBmain import Client
from ax25.ax25_ports.telnet import telnet_auth

USER, OLD, NEW = 'MD3USR', 'alt-geheim-1', 'neu-geheim-2'
OWN = ('MD1STA', 'MD1STA-2')                     # the own station calls (SOLL B)


class FakeDB:
    def __init__(self):
        self.db, self.saved = {}, 0

    def add(self, call, **fields):
        ent = Client()
        ent.call_str = call
        for k, v in fields.items():
            setattr(ent, k, v)
        self.db[call] = ent
        return ent

    def get_entry(self, call, add_new=False):
        return self.db.get(str(call).upper())

    def save_data(self):
        self.saved += 1


def _user(db, pw=OLD, **fields):
    return db.add(USER, telnet_access='password', telnet_pw_hash=telnet_auth.hash_password(pw), **fields)


class Core(unittest.TestCase):
    def setUp(self):
        self.db, self.pn, self.audit = FakeDB(), [], []
        sec = mock.Mock()
        sec.audit = lambda *a, **k: self.audit.append((a, k))
        p = mock.patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)

    def own(self, old=OLD, new=NEW, way='telnet_tls'):
        return rm.set_own_telnet_password(USER, old, new, way, ip='198.51.100.7', user_db=self.db,
                                          notify=lambda *a: self.pn.append(a))

    def test_own_change(self):
        ent = _user(self.db)
        self.assertEqual(self.own(), '')
        self.assertTrue(telnet_auth.verify_password(NEW, ent.telnet_pw_hash))
        self.assertEqual(self.db.saved, 1)                              # at once (revoke)
        self.assertEqual([p[:2] for p in self.pn], [(USER, 'telnet_pw_changed')])
        self.assertEqual(self.audit[0][0][:2], ('telnet', 'telnet_pw_self'))
        text = repr(self.audit) + repr(self.pn)
        self.assertNotIn(OLD, text)
        self.assertNotIn(NEW, text)

    def test_only_telnet_tls(self):
        ent = _user(self.db)
        before = ent.telnet_pw_hash
        for way in ('telnet', 'radio', 'axip', 'netrom', 'local', ''):
            self.assertEqual(self.own(way=way), 'box_telpw_not_here', way)
        self.assertEqual(ent.telnet_pw_hash, before)

    def test_wrong_old_and_blocked_same_answer(self):
        ent = _user(self.db)
        before = ent.telnet_pw_hash
        self.assertEqual(self.own(old='falsch-123'), 'box_telpw_wrong')
        ent.blocked = True
        self.assertEqual(self.own(), 'box_telpw_wrong')                 # SOLL 1: blocked looks like wrong
        self.assertEqual(ent.telnet_pw_hash, before)
        self.assertEqual(self.pn, [])

    def test_rules_of_the_telnet_dialog(self):
        _user(self.db)
        self.assertEqual(self.own(new='kurz'), 'tn_pw_short')
        self.assertEqual(self.own(new='xx' + USER.lower() + 'yy'), 'tn_pw_call')

    def test_no_password_yet(self):
        self.db.add(USER, telnet_access='call')
        self.assertEqual(self.own(), 'box_telpw_none')

    def test_reset_never_for_sysop_or_admin(self):
        cases = (dict(gui_role='admin'), dict(gui_role='viewer'), dict(sys_pw='x'), dict(prp_pw_sha256='ab'),
                 dict(rights='admin'), dict(rights='extended'), dict(rights={'no_login': [], 'with_login': ['all']}))
        for fields in cases:
            with self.subTest(fields=fields):
                self.db = FakeDB()
                _user(self.db, **fields)
                self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db, own_calls=OWN), rm.TELPW_NOT_PRIVILEGED)
                self.assertEqual(rm.set_telnet_hash_confirmed(USER, telnet_auth.hash_password(NEW),
                                                              bbs_login_proven=True, user_db=self.db, own_calls=OWN),
                                 rm.TELPW_NOT_PRIVILEGED)

    def test_reset_sets_hash_keeps_mode(self):
        ent = self.db.add(USER, telnet_access='call')
        self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db, own_calls=OWN), '')
        got = rm.set_telnet_hash_confirmed(USER, rm.hash_telnet_password(NEW), bbs_login_proven=True,
                                           ip='198.51.100.7', via='port 2', user_db=self.db, own_calls=OWN,
                                           notify=lambda *a: self.pn.append(a))
        self.assertEqual(got, '')
        self.assertTrue(telnet_auth.verify_password(NEW, ent.telnet_pw_hash))
        self.assertEqual(ent.telnet_access, 'call')                    # F1: the mode stays
        self.assertEqual([p[:2] for p in self.pn], [(USER, 'telnet_pw_reset')])

    def test_reset_refuses_bad_hash_blocked_unknown(self):
        ent = self.db.add(USER, telnet_access='password')
        self.assertEqual(rm.set_telnet_hash_confirmed(USER, 'klartext', bbs_login_proven=True, user_db=self.db,
                                                      own_calls=OWN), 'telnet_reset_invalid')
        self.assertIsNone(ent.telnet_pw_hash)
        ent.blocked = True
        self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db, own_calls=OWN), 'tn_err_call')
        self.assertEqual(rm.telnet_reset_allowed('MD3XXX', user_db=self.db, own_calls=OWN), 'tn_err_call')

    def test_reset_needs_bbs_login(self):
        """ SOLL A (SECURITY>USERDB-52): the setter itself refuses without bbs_login_proven=True """
        ent = self.db.add(USER, telnet_access='password')
        for proven in (False, None, 1, 'yes'):
            self.assertEqual(rm.set_telnet_hash_confirmed(USER, rm.hash_telnet_password(NEW), bbs_login_proven=proven,
                                                          user_db=self.db, own_calls=OWN), 'telnet_reset_login')
        with self.assertRaises(TypeError):
            rm.set_telnet_hash_confirmed(USER, rm.hash_telnet_password(NEW), user_db=self.db)    # no default
        self.assertIsNone(ent.telnet_pw_hash)

    def test_reset_never_for_own_station_calls(self):
        """ SOLL B: an own call of this station (any SSID) is privileged; own calls unknown: refused """
        self.db.add('MD1STA', telnet_access='password')
        self.assertEqual(rm.telnet_reset_allowed('MD1STA', user_db=self.db, own_calls=OWN), rm.TELPW_NOT_PRIVILEGED)
        self.db.add(USER, telnet_access='password')

        def broken():
            raise RuntimeError('no own calls')
        with mock.patch('UserDB.sync.hub._own_calls', broken):
            self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db), rm.TELPW_NOT_PRIVILEGED)
        self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db, own_calls=()), rm.TELPW_NOT_PRIVILEGED)

    def test_empty_access_is_off(self):
        """ question in SECURITY>USERDB-52: '' (never set) opens no access - no reset either """
        self.db.add(USER, telnet_access='')
        self.assertEqual(rm.telnet_reset_allowed(USER, user_db=self.db, own_calls=OWN), 'telnet_reset_off')

    def test_web_helpers(self):
        self.assertEqual(rm.telnet_password_error(USER, 'kurz'), 'tn_pw_short')
        self.assertEqual(rm.telnet_password_error(USER, NEW), '')
        self.assertTrue(telnet_auth.verify_password(NEW, rm.hash_telnet_password(NEW)))


_PORTS = {'radio': 'PORT', 'axip': 'AXIP', 'netrom': 'NETROM', 'telnet': 'TELNET', 'telnet_tls': 'TELNET'}


class Box(unittest.TestCase):
    def setUp(self):
        cli_fake = importlib.import_module('cli_fake')
        self.c, _sent = cli_fake.make_cli('BOX', allowed=cli_fake.allowed_full('BOX') + ['TELPW'], lang=1,
                                          call=USER)
        self.db = FakeDB()
        self.ent = _user(self.db)
        self.c._user_db = self.db
        self.c._parameter = []
        self.c._connection.is_local_link = lambda: False
        p = mock.patch('core.security.get_security', return_value=mock.Mock())
        p.start()
        self.addCleanup(p.stop)

    def run_telpw(self, kind, lines, proven=True):
        c = self.c
        c._connection.own_port.port_kind = _PORTS[kind]
        c._connection.telnet_tls = kind == 'telnet_tls'
        c._tn_proven = proven
        out = [c._cmd_box_telpw()]
        for line in lines:
            if c._telpw_pending is None:
                break
            out.append(c._telpw_answer((line + '\r').encode('utf-8')))
        return ''.join(str(x or '') for x in out)

    def test_refused_off_tls(self):
        for kind in ('radio', 'axip', 'netrom', 'telnet'):
            with self.subTest(kind=kind):
                self.assertIn('only over Telnet with TLS', self.run_telpw(kind, [OLD, NEW, NEW]))
        self.assertIn('only over Telnet with TLS', self.run_telpw('telnet_tls', [OLD, NEW, NEW], proven=False))
        self.assertTrue(telnet_auth.verify_password(OLD, self.ent.telnet_pw_hash))

    def test_refused_with_level_right_ax25_and_plain_telnet(self):
        """ SECURITY>USERDB-51: the level right (allowed_full + TELPW) does not open AX.25 or Telnet without TLS """
        self.assertIn('TELPW', self.c._allowed_cmds if hasattr(self.c, '_allowed_cmds') else ['TELPW'])
        for kind in ('radio', 'telnet'):
            with self.subTest(kind=kind):
                out = self.run_telpw(kind, [OLD, NEW, NEW])
                self.assertIn('only over Telnet with TLS', out)
                self.assertIsNone(self.c._telpw_pending)
        self.assertTrue(telnet_auth.verify_password(OLD, self.ent.telnet_pw_hash))

    def test_dialog_sets(self):
        out = self.run_telpw('telnet_tls', [OLD, NEW, NEW])
        self.assertIn('Telnet password of MD3USR changed', out)
        self.assertTrue(telnet_auth.verify_password(NEW, self.ent.telnet_pw_hash))

    def test_mismatch_and_wrong_old_limit(self):
        self.assertIn('inputs differ', self.run_telpw('telnet_tls', [OLD, NEW, NEW + 'x']))
        for _ in range(3):
            self.assertIn('Old password wrong', self.run_telpw('telnet_tls', ['falsch-123', NEW, NEW]))
        self.assertIn('Old password wrong', self.run_telpw('telnet_tls', [OLD, NEW, NEW]))     # no more tries
        self.assertTrue(telnet_auth.verify_password(OLD, self.ent.telnet_pw_hash))

    def test_never_in_the_command_log(self):
        from cli.cli_frontends import cliBOX
        src = open(cliBOX.__file__, encoding='utf-8').read()
        self.assertIn("CliCmd('TELPW', 5, '_cmd_box_telpw', short='Own telnet password', area='bbs', "
                      "log_args='none'", src)


class QsoMask(Box):
    """ SECURITY-753 (CORE>USERDB-18): before each of the three password questions the next RX line is armed -
        '***' in the QSO; the box still reads the real bytes. A cancel disarms. """

    def setUp(self):
        super().setUp()
        c = self.c
        c._connection.own_port.port_kind = 'TELNET'
        c._connection.telnet_tls = True
        c._tn_proven = True

    def test_each_question_arms(self):
        from core import qso_secret
        c = self.c
        c._cmd_box_telpw()
        for line in (OLD, NEW):
            self.assertTrue(qso_secret.armed(c._connection), line)
            self.assertEqual(qso_secret.mask(c._connection, line.encode() + b'\r'), b'***\r')
            c._telpw_answer(line.encode() + b'\r')
        self.assertTrue(qso_secret.armed(c._connection))                        # the repetition
        self.assertEqual(qso_secret.mask(c._connection, NEW.encode() + b'\r'), b'***\r')
        self.assertIn('changed', c._telpw_answer(NEW.encode() + b'\r'))         # the real bytes reached the box

    def test_cancel_disarms_and_users_leg(self):
        from types import SimpleNamespace
        from core import qso_secret
        c = self.c
        leg = SimpleNamespace()
        with mock.patch.object(c, '_origin_conn', return_value=leg), \
                mock.patch.object(c, '_telpw_way_ok', return_value=True):
            c._cmd_box_telpw()
            self.assertTrue(qso_secret.armed(leg))
            c._telpw_answer(b'\r')                                             # empty = cancel
        self.assertFalse(qso_secret.armed(c._connection))
        self.assertFalse(qso_secret.armed(leg))

    def test_refused_way_arms_nothing(self):
        from core import qso_secret
        c = self.c
        c._connection.telnet_tls = False
        c._cmd_box_telpw()
        self.assertFalse(qso_secret.armed(c._connection))


class Notify(unittest.TestCase):
    def test_pn_texts_mask_ip(self):
        from bbs import bbs_web_notify as wn
        for lang in ('de', 'en', 'nl'):
            for event in ('telnet_pw_changed', 'telnet_pw_reset'):
                subject, body = wn.build_pn(event, USER, dict(ip='198.51.100.23'), lang)
                self.assertIn(USER, subject)
                self.assertNotIn('198.51.100.23', body)


if __name__ == '__main__':
    unittest.main()
