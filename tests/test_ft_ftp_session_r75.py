"""PRIO 145 (doc/protokolle/ftp_ipoax25.md §3, §5, §6): the FTP command state machine without sockets - login
(one answer for every refusal), anonymous only with its switch and read only, passive only, the limits, uploads
only into /UPLOAD/, DELE only of own uploads."""
import os
import shutil
import tempfile
import unittest

from ax25.ax25_ft.ftp import ftp_session as F
from ax25.ax25_ft.ftp.ftp_limits import Budget
from ax25.ax25_ft.ftp.ftp_view import FtpView

PEER = '192.0.2.7'
KERNEL = '198.51.100.2'


class FakeAuth:
    def __init__(self):
        self.asked = []

    def check(self, user, code):
        self.asked.append((user, code))
        return ('MD1ABC', '') if (user.upper().startswith('MD1ABC') and code == '123456') else ('', 'code')


class FakeRx:
    name = 'new.txt'


class Ctx:
    def __init__(self, tmp, **cfg):
        self.tmp = tmp
        self.conf = dict(share_enabled=True, share_upload_enabled=True, share_private_enabled=False,
                         ftp_anon_enabled=False, share_max_file_kb=1024, share_gets_per_hour=10,
                         ftp_call_kb_per_hour=256, ftp_anon_kb_per_hour=64, ftp_total_kb_per_hour=512)
        self.conf.update(cfg)
        self.auth = FakeAuth()
        self.budget = Budget()
        self.kernel_ip = KERNEL
        self.audits, self.fails, self.uploads, self.discards = [], [], [], []
        self.port = 10094

    def cfg(self):
        return dict(self.conf)

    def view(self, call):
        return FtpView(call, self.conf, share_root=os.path.join(self.tmp, 'share'),
                       private_root=os.path.join(self.tmp, 'priv'), upload_root=os.path.join(self.tmp, 'upl'))

    def passive(self, _session):
        return (self.port, '') if self.port else (0, 'none')

    def audit(self, action, call, **detail):
        self.audits.append((action, call, detail))

    def login_failed(self, user, reason):
        self.fails.append((user, reason))

    def open_upload(self, _session, name):
        self.uploads.append(name)
        return FakeRx(), ''

    def discard_upload(self, call, name):
        self.discards.append((call, name))
        return (True, '') if name == 'up.txt' else (False, 'No such upload')


class Base(unittest.TestCase):
    cfg = {}

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix='popt_ftp_sess_')
        os.makedirs(os.path.join(self.tmp, 'share', 'docs'))
        with open(os.path.join(self.tmp, 'share', 'a.txt'), 'wb') as fh:
            fh.write(b'x' * 3000)
        os.makedirs(os.path.join(self.tmp, 'upl', 'MD1ABC'))
        with open(os.path.join(self.tmp, 'upl', 'MD1ABC', 'up.txt'), 'wb') as fh:
            fh.write(b'u')
        self.ctx = Ctx(self.tmp, **self.cfg)
        self.s = F.FtpSession(self.ctx, PEER)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def say(self, line):
        return self.s.handle(line)

    def first(self, line):
        return self.say(line)[0]

    def login(self, user='MD1ABC', code='123456'):
        self.say(f'USER {user}')
        return self.first(f'PASS {code}')


class TestBeforeLogin(Base):
    def test_greeting_warns_and_has_no_version(self):
        g = self.s.greeting()
        self.assertTrue(g.startswith('220 '))
        self.assertIn('no encryption', g)
        self.assertIn('one-time code', g)
        self.assertNotIn('2.1', g)

    def test_only_few_commands(self):
        for cmd in ('PWD', 'LIST', 'RETR a.txt', 'CWD docs', 'EPSV', 'STOR x', 'DELE x', 'SIZE a.txt'):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.first(cmd).startswith('530 '))
        for cmd in ('NOOP', 'SYST', 'FEAT', 'HELP', 'OPTS UTF8 ON'):
            with self.subTest(cmd=cmd):
                self.assertFalse(self.say(cmd)[0].startswith('530'))

    def test_user_hint_says_code_not_password(self):
        self.assertIn('NOT your password', self.first('USER MD1ABC'))

    def test_pass_without_user(self):
        self.assertTrue(self.first('PASS 123456').startswith('503'))

    def test_feat(self):
        lines = self.say('FEAT')
        for feat in ('EPSV', 'PASV', 'SIZE', 'MDTM', 'REST STREAM', 'MLSD', 'UTF8'):
            self.assertIn(' ' + feat, lines)
        self.assertNotIn(' PORT', lines)


class TestLogin(Base):
    def test_code_login(self):
        self.assertEqual(self.login(), '230 Logged in as MD1ABC.')
        self.assertEqual(self.s.call, 'MD1ABC')
        self.assertIn(('login', 'MD1ABC', {}), self.ctx.audits)

    def test_wrong_code_same_answer_and_delay(self):
        self.assertEqual(self.login(code='654321'), F.R_530)
        self.assertEqual(self.s.delay, F.LOGIN_DELAY_S)
        self.assertEqual(self.ctx.fails, [('MD1ABC', 'code')])
        self.assertFalse(self.s.logged_in)

    def test_anonymous_off_same_answer(self):
        self.assertEqual(self.login('anonymous', 'me@example.org'), F.R_530)
        self.assertEqual(self.s.delay, F.LOGIN_DELAY_S)
        self.assertEqual(self.ctx.auth.asked, [], 'anonymous never goes to the code check')

    def test_file_area_off_refuses_everyone(self):
        self.ctx.conf['share_enabled'] = False
        self.assertEqual(self.login(), F.R_530)
        self.assertEqual(self.ctx.auth.asked, [])

    def test_user_twice_after_login(self):
        self.login()
        self.assertTrue(self.first('USER MD2DEF').startswith('503'))

    def test_quit(self):
        self.assertTrue(self.first('QUIT').startswith('221'))
        self.assertTrue(self.s.closing)


class TestAnonymous(Base):
    cfg = dict(ftp_anon_enabled=True)

    def test_anonymous_reads(self):
        self.assertTrue(self.login('anonymous', 'me@example.org').startswith('230'))
        self.assertTrue(self.s.anonymous)
        self.assertTrue(self.first('EPSV').startswith('229'))
        self.assertTrue(self.first('RETR a.txt').startswith('150'))

    def test_pass_text_kept_nowhere(self):
        self.login('ftp', 'me@example.org')
        self.assertNotIn('me@example.org', repr(self.ctx.audits) + repr(vars(self.s)))

    def test_anonymous_switch_off_ends_the_session(self):
        self.login('anonymous', 'x')
        self.ctx.conf['ftp_anon_enabled'] = False
        self.assertTrue(self.first('PWD').startswith('421'))
        self.assertTrue(self.s.closing)

    def test_anonymous_cannot_write(self):
        self.login('anonymous', 'x')
        self.say('EPSV')
        self.assertTrue(self.first('STOR /UPLOAD/x.txt').startswith('550'))
        self.assertTrue(self.first('DELE /UPLOAD/up.txt').startswith('550'))
        self.assertEqual(self.ctx.uploads + self.ctx.discards, [])


class TestPassive(Base):
    def setUp(self):
        super().setUp()
        self.login()

    def test_epsv(self):
        self.assertEqual(self.first('EPSV'), '229 Entering Extended Passive Mode (|||10094|)')

    def test_pasv_names_only_kernel_ip(self):
        self.assertEqual(self.first('PASV'), '227 Entering Passive Mode (198,51,100,2,39,110).')

    def test_port_and_eprt_refused(self):
        for cmd in ('PORT 192,0,2,7,4,1', 'EPRT |1|192.0.2.7|1025|', 'PORT 127,0,0,1,0,22'):
            with self.subTest(cmd=cmd):
                self.assertEqual(self.first(cmd), '502 Only passive mode (EPSV, PASV) over radio.')

    def test_epsv_ipv6_refused(self):
        self.assertTrue(self.first('EPSV 2').startswith('522'))

    def test_no_data_port(self):
        self.ctx.port = 0
        self.assertTrue(self.first('EPSV').startswith('425'))

    def test_transfer_needs_passive_first(self):
        self.assertTrue(self.first('RETR a.txt').startswith('425'))
        self.assertTrue(self.first('LIST').startswith('425'))
        self.assertIsNone(self.s.transfer)

    def test_list_lines(self):
        self.say('EPSV')
        self.assertTrue(self.first('LIST -la').startswith('150'))
        text = self.s.transfer.data.decode()
        self.assertIn(' docs\r\n', text)
        self.assertIn(' a.txt\r\n', text)
        self.assertTrue(text.splitlines()[0].startswith('d'))

    def test_mlsd_and_nlst(self):
        self.say('EPSV')
        self.say('MLSD')
        self.assertIn('type=file;size=3000;', self.s.transfer.data.decode())
        self.say('EPSV')
        self.say('NLST')
        self.assertIn('a.txt\r\n', self.s.transfer.data.decode())

    def test_finish_frees_the_passive_port(self):
        self.say('EPSV')
        self.say('LIST')
        self.assertEqual(self.s.finish(True, 10), ['226 Done.'])
        self.assertTrue(self.first('LIST').startswith('425'))


class TestRetr(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.say('EPSV')

    def test_retr(self):
        self.assertTrue(self.first('RETR a.txt').startswith('150 a.txt (3000 bytes)'))
        tr = self.s.transfer
        self.assertEqual((tr.kind, tr.offset, tr.size), ('retr', 0, 3000))
        self.assertEqual(self.s.finish(True, 3000), ['226 Done.'])
        self.assertEqual(self.ctx.budget.used('MD1ABC'), 3000)
        self.assertEqual(self.ctx.audits[-1][0], 'retr')

    def test_rest_resumes(self):
        self.assertTrue(self.first('REST 1000').startswith('350'))
        self.assertTrue(self.first('RETR a.txt').startswith('150 a.txt (2000 bytes)'))
        self.assertEqual(self.s.transfer.offset, 1000)

    def test_rest_holds_only_for_the_next_command(self):
        self.say('REST 1000')
        self.say('NOOP')
        self.say('RETR a.txt')
        self.assertEqual(self.s.transfer.offset, 0)

    def test_rest_beyond_the_end(self):
        self.say('REST 5000')
        self.assertTrue(self.first('RETR a.txt').startswith('554'))

    def test_file_too_large(self):
        self.ctx.conf['share_max_file_kb'] = 2
        self.assertTrue(self.first('RETR a.txt').startswith('552'))

    def test_budget(self):
        self.ctx.conf['ftp_call_kb_per_hour'] = 2
        self.assertTrue(self.first('RETR a.txt').startswith('452 Budget'))
        self.assertIsNone(self.s.transfer)
        self.assertEqual(self.ctx.audits[-1][0], 'budget')
        self.say('REST 1000')
        self.assertTrue(self.first('RETR a.txt').startswith('150'), 'counter check: the rest fits')

    def test_fetches_per_hour(self):
        self.ctx.conf['share_gets_per_hour'] = 1
        self.assertTrue(self.first('RETR a.txt').startswith('150'))
        self.s.finish(True, 3000)
        self.say('EPSV')
        self.assertTrue(self.first('RETR a.txt').startswith('452 Limit'))

    def test_broken_counts_what_was_sent(self):
        self.say('RETR a.txt')
        self.assertEqual(self.s.finish(False, 500, 'broken'), ['426 Transfer broken.'])
        self.assertEqual(self.ctx.budget.used('MD1ABC'), 500)

    def test_no_such_file(self):
        self.assertTrue(self.first('RETR ../../etc/passwd').startswith('550'))
        self.assertTrue(self.first('SIZE nope').startswith('550'))

    def test_size_and_mdtm(self):
        self.assertEqual(self.first('SIZE a.txt'), '213 3000')
        self.assertRegex(self.first('MDTM a.txt'), r'^213 \d{14}$')


class TestTree(Base):
    def test_pwd_cwd_cdup(self):
        self.login()
        self.assertEqual(self.first('PWD'), '257 "/" is the current directory.')
        self.assertTrue(self.first('CWD docs').startswith('250'))
        self.assertEqual(self.first('PWD'), '257 "/docs" is the current directory.')
        self.assertTrue(self.first('CDUP').startswith('250'))
        self.assertTrue(self.first('CWD nope').startswith('550'))

    def test_refused_commands(self):
        self.login()
        for cmd in ('MKD x', 'RMD docs', 'RNFR a.txt', 'RNTO b.txt', 'SITE CHMOD 777 a.txt', 'APPE a.txt', 'STOU'):
            with self.subTest(cmd=cmd):
                self.assertTrue(self.first(cmd).startswith('502'))

    def test_unknown_and_empty(self):
        self.login()
        self.assertTrue(self.first('XYZZY').startswith('502'))
        self.assertTrue(self.first('').startswith('500'))

    def test_type_mode_stru(self):
        self.login()
        self.assertTrue(self.first('TYPE I').startswith('200'))
        self.assertTrue(self.first('TYPE A').startswith('200'))
        self.assertTrue(self.first('TYPE E').startswith('504'))
        self.assertTrue(self.first('MODE B').startswith('504'))
        self.assertTrue(self.first('STRU R').startswith('504'))


class TestUpload(Base):
    def setUp(self):
        super().setUp()
        self.login()
        self.say('EPSV')

    def test_stor_into_upload(self):
        self.assertTrue(self.first('STOR /UPLOAD/new.txt').startswith('150'))
        self.assertEqual(self.ctx.uploads, ['new.txt'])
        self.assertEqual(self.s.finish(True, 10), ['226 Stored in /UPLOAD/ as new.txt (waits for the sysop).'])
        self.assertEqual(self.ctx.audits[-1][0], 'stor')

    def test_stor_elsewhere_refused(self):
        for path in ('new.txt', '/docs/new.txt', '/UPLOAD/../new.txt', '/PRIVAT/new.txt'):
            with self.subTest(path=path):
                self.assertTrue(self.first(f'STOR {path}').startswith('553'))
        self.assertEqual(self.ctx.uploads, [])

    def test_stor_resume_refused(self):
        self.say('REST 10')
        self.assertTrue(self.first('STOR /UPLOAD/new.txt').startswith('504'))

    def test_upload_switch_off(self):
        self.ctx.conf['share_upload_enabled'] = False
        self.assertTrue(self.first('STOR /UPLOAD/new.txt').startswith('553'))

    def test_file_area_off_ends_the_session(self):
        self.ctx.conf['share_enabled'] = False
        self.assertTrue(self.first('NOOP').startswith('421'))
        self.assertTrue(self.s.closing)

    def test_dele_own_upload(self):
        self.assertTrue(self.first('DELE /UPLOAD/up.txt').startswith('250'))
        self.assertEqual(self.ctx.discards, [('MD1ABC', 'up.txt')])
        self.assertTrue(self.first('DELE /UPLOAD/gone.txt').startswith('550'))

    def test_dele_outside_upload_refused(self):
        for path in ('a.txt', '/docs/x', '/UPLOAD/../a.txt'):
            with self.subTest(path=path):
                self.assertTrue(self.first(f'DELE {path}').startswith('550'))
        self.assertEqual(self.ctx.discards, [])


if __name__ == '__main__':
    unittest.main()
