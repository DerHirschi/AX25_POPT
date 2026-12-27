import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
PRIO 109 (DEV-FileTransfer, sketch berichte/SKIZZE_PRIO109_FS_FREIGABE.md, SECURITY>FILETRANSFER-23):
private files of the file area (ax25/ax25_ft/share_private.py, FS PRIVAT/, RELEASE ... TO, facade ft.private*)
and the notice of a waiting upload (category 'ft_upload').
Checked: who sees what (no login, login, foreign folders, SSID), the proof of the call (SOLL 1: call_unproven,
fail closed), no PRIVAT with remote lock or login brake (SOLL 2), YAPP RI never private, the facade over the
network path refuses '../' and absolute names, the notice carries no foreign data in its text.
Temp folders only, calls invented (MD<n>xxx).
"""
import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import share_private as sp
from ax25.ax25_ft import share_upload as su
from ax25.ax25_ft.share_area import ShareArea
from cli.cli_commands import cli_cmd_share as cs
from core.ui_port import commands, queries
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback as FtLoopback
from test_ft_share import FakeCli, write
from test_ft_upload import Auth, Rights

try:
    from tests.ft_facade_fake import Facade
except ImportError:
    from ft_facade_fake import Facade


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_priv_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.share = os.path.join(self.base, 'ft_share')
        self.qroot = os.path.join(self.base, 'ft_share_upload')
        self.proot = os.path.join(self.base, 'ft_share_private')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        write(os.path.join(self.share, 'readme.txt'), b'public')
        for target, value in ((su, ('UPLOAD_ROOT', self.qroot)), (sp, ('PRIVATE_ROOT', self.proot))):
            p = mock.patch.object(target, *value)
            p.start()
            self.addCleanup(p.stop)
        su._grants.clear()
        su._reserved.clear()
        cs._gets.clear()
        self.outside = os.path.join(self.base, 'secret.txt')
        write(self.outside, b'secret')

    def private(self, call, name, data=b'private data'):
        write(os.path.join(self.proot, call, name), data)


class TestCli(_Base):
    """ FS in the CLI: lb.rx is PoPT, the remote station is MD1TX """

    def make(self, auth=True, proven=True, file_sysop=False, **cfg):
        raw = dict(share_enabled=True, share_private_enabled=True, share_upload_enabled=True)
        raw.update(cfg)
        env = ft_env(self.dl, **raw)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        self.lb = FtLoopback(pac_len=128)
        self.cli = FakeCli(self.lb.rx)
        self.cli._BaycomAuth_srv = Auth(auth)
        self.cli.call_unproven = lambda: not proven
        self.cli.rights_manager = Rights(file_sysop)
        self.mod = cs.CliCmdShare(self.cli, area=ShareArea(self.share))
        return self.mod

    def fs(self, *args):
        self.cli.parameter = [a.encode() for a in args]
        return self.mod.cmd_fs()

    def mode(self, line):
        """ one line in the file surf mode (state 30) """
        self.cli.raw_input = line.encode() + b'\r'
        return self.mod.share_state()

    def test_switch_off_no_private(self):
        self.private('MD1TX', 'mine.txt')
        self.make(share_private_enabled=False)
        self.assertNotIn('PRIVAT', self.fs('DIR'))
        self.assertIn('No such directory', self.fs('CD', 'PRIVAT'))
        self.assertIn('No such file', self.fs('GET', 'PRIVAT/mine.txt'))

    def test_without_login_nothing(self):
        self.private('MD1TX', 'mine.txt')
        self.make(auth=False)
        self.assertNotIn('PRIVAT', self.fs('DIR'))
        self.assertIn('No such file', self.fs('INFO', 'PRIVAT/mine.txt'))
        self.assertIn('No such file', self.fs('GET', 'PRIVAT/mine.txt'))
        self.assertNotIn('mine.txt', self.fs('NEW'))
        self.assertEqual(self.lb.rx.ft_queue, [])

    def test_unproven_call_nothing(self):
        self.private('MD1TX', 'mine.txt')
        self.make(proven=False)
        self.assertNotIn('PRIVAT', self.fs('DIR'))
        self.assertIn('No such file', self.fs('GET', 'PRIVAT/mine.txt'))

    def test_login_sees_and_fetches_own_files(self):
        self.private('MD1TX', 'mine.txt')
        self.make()
        listing = self.fs('DIR')
        self.assertIn('PRIVAT', listing)
        self.assertIn('readme.txt', listing)
        self.assertIn('mine.txt', self.fs('DIR', 'PRIVAT'))
        self.assertIn('Size: 12 bytes', self.fs('INFO', 'PRIVAT/mine.txt'))
        self.assertIn('/PRIVAT/mine.txt', self.fs('NEW'))
        self.assertIn('Sending mine.txt', self.fs('GET', 'PRIVAT/mine.txt'))
        self.assertEqual(len(self.lb.rx.ft_queue), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.proot, 'MD1TX', 'mine.txt')))   # no deleting after GET

    def test_mode_cd_private_and_back(self):
        self.private('MD1TX', 'mine.txt')
        self.make()
        self.fs()
        out = self.mode('CD PRIVAT')
        self.assertTrue(out.endswith('FS:/PRIVAT>'), out)
        self.assertIn('mine.txt', self.mode('DIR'))
        self.assertIn('Size: 12', self.mode('INFO mine.txt'))
        self.assertIn('No such directory', self.mode('CD sub'))
        self.assertTrue(self.mode('CD ..').endswith('FS:/>'))

    def test_proof_gone_in_private_back_to_root(self):
        self.private('MD1TX', 'mine.txt')
        self.make()
        self.fs()
        self.mode('CD PRIVAT')
        self.cli._BaycomAuth_srv.is_auth = False          # logout / remote lock ends the SYS login
        out = self.mode('DIR')
        self.assertIn('Directory gone', out)
        self.assertTrue(out.endswith('FS:/>'), out)
        self.assertIn('No such file', self.mode('GET mine.txt'))

    def test_foreign_folders_never(self):
        self.private('MD2XYZ', 'theirs.txt')
        self.private('MD1TX', 'mine.txt')
        self.make()
        self.assertNotIn('theirs', self.fs('DIR', 'PRIVAT'))
        for name in ('PRIVAT/theirs.txt', 'PRIVAT/../MD2XYZ/theirs.txt', 'PRIVAT/../../secret.txt',
                     '../ft_share_private/MD2XYZ/theirs.txt'):
            self.assertIn('No such file', self.fs('GET', name), name)
        self.assertIn('No such directory', self.fs('CD', '../MD2XYZ'))
        self.assertNotIn('theirs', self.fs('NEW'))
        self.assertEqual(self.lb.rx.ft_queue, [])

    def test_empty_folder_not_listed(self):
        os.makedirs(os.path.join(self.proot, 'MD1TX'))
        self.make()
        self.assertNotIn('PRIVAT', self.fs('DIR'))
        self.assertIn('No such directory', self.fs('CD', 'PRIVAT'))

    def test_public_folder_privat_hidden_for_a_proven_station(self):
        write(os.path.join(self.share, 'Privat', 'pub.txt'), b'pub')
        self.make()
        self.assertNotIn('Privat', self.fs('DIR'))
        self.assertIn('No such directory', self.fs('CD', 'Privat'))
        self.assertNotIn('pub.txt', self.fs('NEW'))
        self.cli._BaycomAuth_srv.is_auth = False
        self.assertIn('Privat', self.fs('DIR'))                 # without the login: the public folder as before

    def test_yapp_ri_never_private(self):
        self.private('MD1TX', 'mine.txt')
        self.make(share_yapp_ri=True)
        conn = SimpleNamespace(cli=SimpleNamespace(get_allowed_cmds=lambda: ['FS']), to_call_str='MD1TX',
                               ft_queue=[])
        for spec in ('PRIVAT/mine.txt', '/PRIVAT/mine.txt', 'C:\\PRIVAT\\mine.txt'):
            ft, reason = cs.serve_yapp_ri(conn, spec, area=ShareArea(self.share))
            self.assertIsNone(ft, spec)
            self.assertEqual(reason, 'No such file', spec)

    def test_release_to_target(self):
        write(os.path.join(self.qroot, 'MD3UP', 'for you.txt'), b'gift')
        self.make(file_sysop=True)
        out = self.fs('RELEASE', 'MD3UP', 'for', 'you.txt', 'TO', 'md1tx-7')
        self.assertIn('Released for MD1TX as PRIVAT/for you.txt', out)
        self.assertTrue(os.path.isfile(os.path.join(self.proot, 'MD1TX', 'for you.txt')))
        self.assertFalse(os.path.exists(os.path.join(self.qroot, 'MD3UP', 'for you.txt')))
        self.assertEqual(os.stat(os.path.join(self.proot, 'MD1TX')).st_mode & 0o777, 0o700)
        self.assertNotIn('for you', self.fs('DIR'))         # not in the public area

    def test_cli_audit_passes_the_call(self):
        """ the CLI passes the call of the connection as `by`: RELEASE ... TO (file sysop), UDEL PRIVAT/ (owner) """
        sec = mock.MagicMock()
        with mock.patch('core.security.get_security', return_value=sec):
            write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'x')
            self.make(file_sysop=True)
            self.assertIn('Released for MD1TX', self.fs('RELEASE', 'MD3UP', 'up.bin', 'TO', 'MD1TX'))
            self.assertIn('Deleted', self.fs('UDEL', 'PRIVAT/up.bin'))
            self.assertIn('No such file', self.fs('UDEL', 'PRIVAT/up.bin'))      # refused: no line
        self.assertEqual([(c.args[1], c.kwargs['by']) for c in sec.audit.call_args_list],
                         [('private_release', 'MD1TX'), ('private_discard', 'MD1TX')])

    def test_release_to_refused(self):
        write(os.path.join(self.qroot, 'MD3UP', 'a.txt'), b'a')
        self.make(file_sysop=False)
        self.assertIn('Only for the file sysop', self.fs('RELEASE', 'MD3UP', 'a.txt', 'TO', 'MD1TX'))
        self.make(file_sysop=True, share_private_enabled=False)
        self.assertIn('not enabled', self.fs('RELEASE', 'MD3UP', 'a.txt', 'TO', 'MD1TX'))
        self.make(file_sysop=True)
        for target in ('..', '../X', 'MD1/X', ''):
            self.assertIn('Bad target call', self.fs('RELEASE', 'MD3UP', 'a.txt', 'TO', target or '-'), target)
        self.assertTrue(os.path.isfile(os.path.join(self.qroot, 'MD3UP', 'a.txt')))
        self.assertFalse(os.path.exists(self.proot) and os.listdir(self.proot))

    def test_udel_own_and_sysop(self):
        self.private('MD1TX', 'mine.txt')
        self.private('MD2XYZ', 'theirs.txt')
        self.make()
        self.assertIn('No such file', self.fs('UDEL', 'PRIVAT/theirs.txt'))
        self.assertIn('Only for the file sysop', self.fs('UDEL', 'PRIVAT', 'MD2XYZ', 'theirs.txt'))
        self.assertIn('Deleted', self.fs('UDEL', 'PRIVAT/mine.txt'))
        self.assertFalse(os.path.exists(os.path.join(self.proot, 'MD1TX', 'mine.txt')))
        self.make(file_sysop=True)
        self.assertIn('Deleted', self.fs('UDEL', 'PRIVAT', 'MD2XYZ', 'theirs.txt'))
        self.assertTrue(os.path.isfile(self.outside))


class TestProof(unittest.TestCase):
    """ private_call: SYS login, proven call (SOLL 1), no remote lock, no brake (SOLL 2), fail closed """

    def setUp(self):
        p = mock.patch.object(cs, '_load_cfg', return_value={'share_enabled': True, 'share_private_enabled': True})
        p.start()
        self.addCleanup(p.stop)
        p = mock.patch('UserDB.rights_manager.remote_control_locked', return_value=False)
        self.lock = p.start()
        self.addCleanup(p.stop)

    @staticmethod
    def cli(auth=True, unproven=False):
        return SimpleNamespace(_BaycomAuth_srv=SimpleNamespace(is_auth=auth), call_unproven=lambda: unproven)

    def test_proven_base_call_without_ssid(self):
        conn = SimpleNamespace(to_call_str='md1abc-7')
        self.assertEqual(cs.private_call(self.cli(), conn), 'MD1ABC')

    def test_refusals(self):
        conn = SimpleNamespace(to_call_str='MD1ABC')
        self.assertEqual(cs.private_call(self.cli(auth=False), conn), '')
        self.assertEqual(cs.private_call(self.cli(unproven=True), conn), '')
        self.assertEqual(cs.private_call(SimpleNamespace(_BaycomAuth_srv=SimpleNamespace(is_auth=True)), conn), '')
        self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='MD1ABC', call_unproven=True)), '')
        self.assertEqual(cs.private_call(self.cli(unproven=None), conn), '')      # no bool: unproven
        self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='../X')), '')

    def test_remote_lock(self):
        self.lock.return_value = True
        self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='MD1ABC')), '')

    def test_login_brake(self):
        from cli.cli_main import BaycomLoginServer
        with mock.patch.object(BaycomLoginServer, 'login_braked', return_value=True):
            self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='MD1ABC')), '')

    def test_brake_helper_is_there(self):
        """ SECURITY>FILETRANSFER-25 KANN 1: private_call asks the public BaycomLoginServer.login_braked; a rename
            would close PRIVAT/ and FS PACSAT for everybody (fail closed) - this test shows the dependency """
        from cli.cli_main import BaycomLoginServer
        self.assertTrue(callable(getattr(BaycomLoginServer, 'login_braked', None)))
        self.assertIs(BaycomLoginServer.login_braked('MD7NEW'), False)

    def test_unknown_brake_fails_closed(self):
        from cli.cli_main import BaycomLoginServer
        with mock.patch.object(BaycomLoginServer, 'login_braked', return_value=None):
            self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='MD1ABC')), '')

    def test_error_fails_closed(self):
        broken = SimpleNamespace(_BaycomAuth_srv=SimpleNamespace(is_auth=True), call_unproven=lambda: 1 / 0)
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertEqual(cs.private_call(broken, SimpleNamespace(to_call_str='MD1ABC')), '')

    def test_switches(self):
        for cfg in ({'share_enabled': False, 'share_private_enabled': True}, {'share_enabled': True}):
            with mock.patch.object(cs, '_load_cfg', return_value=cfg):
                self.assertEqual(cs.private_call(self.cli(), SimpleNamespace(to_call_str='MD1ABC')), '')


class TestAudit(_Base):
    """ KOORDINATION after SECURITY>FILETRANSFER-26: release into a private folder and the delete of a private file
        each write one security audit line (CLI file sysop, owner, GUI), names only; refused actions write none """
    def setUp(self):
        super().setUp()
        self.sec = mock.MagicMock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def lines(self):
        return [(c.args, c.kwargs) for c in self.sec.audit.call_args_list]

    def test_core(self):
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'SECRET-CONTENT')
        self.assertTrue(sp.release_to('MD3UP', 'up.bin', 'MD1ABC-2', by='MD9SYS')[0])
        self.assertTrue(sp.discard('MD1ABC', 'up.bin', by='MD1ABC')[0])
        self.assertEqual(self.lines(), [
            (('ft', 'private_release'), dict(call='MD9SYS', ip='', by='MD9SYS', owner='MD3UP', name='up.bin',
                                             target='MD1ABC', stored='up.bin')),
            (('ft', 'private_discard'), dict(call='MD1ABC', ip='', by='MD1ABC', target='MD1ABC', name='up.bin'))])
        self.assertNotIn('SECRET', repr(self.lines()))

    def test_refused_writes_nothing(self):
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'x')
        self.assertFalse(sp.release_to('MD3UP', 'none.bin', 'MD1ABC', by='MD9SYS')[0])
        self.assertFalse(sp.release_to('MD3UP', 'up.bin', '../X', by='MD9SYS')[0])
        self.assertFalse(sp.discard('MD1ABC', 'none.bin', by='MD1ABC')[0])
        self.assertEqual(self.lines(), [])

    def test_error_does_not_undo(self):
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'x')
        self.sec.audit.side_effect = RuntimeError('x')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(sp.release_to('MD3UP', 'up.bin', 'MD1ABC', by='MD9SYS')[0])
        self.assertTrue(os.path.isfile(os.path.join(self.proot, 'MD1ABC', 'up.bin')))

    def test_callers_pass_who(self):
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'x')
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={'share_private_enabled': True}):
            with Facade() as facade:
                self.assertEqual(facade.run('ft.private_release',
                                            {'call': 'MD3UP', 'name': 'up.bin', 'target': 'MD1ABC'}), (True, ''))
                self.assertEqual(facade.run('ft.private_discard', {'target': 'MD1ABC', 'name': 'up.bin'}),
                                 (True, ''))
        self.assertEqual([c[1]['by'] for c in self.lines()], ['local sysop', 'local sysop'])

    def test_net_admin_is_named(self):
        """ SECURITY>FILETRANSFER-28 SOLL 1: N172 lets a net admin reach the local_only commands - the audit names
            the account and its peer address, not 'local sysop' (counter check: the local client stays local) """
        from ax25.ax25_ft import ft_ui_port as fu
        from core.ui_port.clients import registry
        core = SimpleNamespace()
        net = registry(core).register('net', 'admin', 'MD1ABC')
        net.peer = '192.0.2.7'
        local = registry(core).register('local', 'admin')
        for n in range(2):
            write(os.path.join(self.qroot, 'MD3UP', f'up{n}.bin'), b'x')
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={'share_private_enabled': True}):
            fu._ft_private_release(core, 'MD3UP', 'up0.bin', 'MD2XYZ', client=net.id)
            fu._ft_private_discard(core, 'MD2XYZ', 'up0.bin', client=net.id)
            fu._ft_private_release(core, 'MD3UP', 'up1.bin', 'MD2XYZ', client=local.id)
        self.assertEqual([(c[1]['by'], c[1]['ip']) for c in self.lines()],
                         [('net:MD1ABC', '192.0.2.7'), ('net:MD1ABC', '192.0.2.7'), ('local sysop', '')])
        self.assertTrue(commands.COMMANDS['ft.private_release'].with_client)
        self.assertTrue(commands.COMMANDS['ft.private_discard'].with_client)



class TestCallDirName(unittest.TestCase):
    """ R73 RE-DOLLAR (AX25>FILETRANSFER-17): the quarantine / private folder name is a full match, '$' would let a
        trailing newline through """
    def test_full_match(self):
        self.assertEqual(su.call_dir_name('md1abc-7'), 'MD1ABC')
        self.assertIsNone(su._CALL_RE.fullmatch('MD1ABC\n'))
        with mock.patch.object(su, 'base_call', lambda call: call):     # even if the base call kept the newline
            self.assertEqual(su.call_dir_name('MD1ABC\n'), '')
            self.assertEqual(su.call_dir_name('MD1ABC'), 'MD1ABC')


class TestFacade(_Base):
    """ ft.private / ft.private_release / ft.private_discard: admin, local_only, names inside the root only """

    def test_registration(self):
        self.assertEqual((queries.QUERIES['ft.private'].role, queries.QUERIES['ft.private'].local_only), ('admin', True))
        self.assertTrue(queries.QUERIES['ft.private'].slow)
        for name in ('ft.private_release', 'ft.private_discard'):
            c = commands.COMMANDS[name]
            self.assertEqual((c.role, c.local_only), ('admin', True), name)
            with self.assertRaises(commands.CommandRefused):
                commands.check('net', 'operator', name, {})

    def test_list_release_discard_with_audit(self):
        self.private('MD1ABC', 'a.txt')
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'up')
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={'share_private_enabled': True}):
            with Facade() as facade:
                got = []
                facade.core_query_then('main', 'ft.private', lambda ok, error, answer: got.append(answer))
                self.assertEqual([(f['call'], f['name']) for f in got[0]['files']], [('MD1ABC', 'a.txt')])
                self.assertTrue(got[0]['private_enabled'])
                with self.assertLogs('PoPT', 'INFO') as logs:
                    self.assertEqual(facade.run('ft.private_release',
                                                {'call': 'MD3UP', 'name': 'up.bin', 'target': 'MD1ABC-2'}), (True, ''))
                    self.assertEqual(facade.run('ft.private_discard', {'target': 'MD1ABC', 'name': 'a.txt'}),
                                     (True, ''))
        text = '\n'.join(logs.output)
        self.assertIn("ft.private_release: MD3UP/'up.bin' -> MD1ABC/'up.bin'", text)
        self.assertIn("ft.private_discard: MD1ABC/'a.txt' deleted", text)
        self.assertEqual(os.listdir(os.path.join(self.proot, 'MD1ABC')), ['up.bin'])

    def test_release_needs_the_switch(self):
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'up')
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={}), Facade() as facade:
            ok, error = facade.run('ft.private_release', {'call': 'MD3UP', 'name': 'up.bin', 'target': 'MD1ABC'})
        self.assertFalse(ok)
        self.assertIn('not enabled', error)

    def test_network_admin_path_refuses_paths(self):
        """ SECURITY>FILETRANSFER-23: over the network (admin) the check passes, the names stay inside the root """
        self.private('MD1ABC', 'a.txt')
        write(os.path.join(self.qroot, 'MD3UP', 'up.bin'), b'up')
        bad = (('ft.private_discard', {'target': 'MD1ABC', 'name': '../../secret.txt'}),
               ('ft.private_discard', {'target': 'MD1ABC', 'name': self.outside}),
               ('ft.private_discard', {'target': '../MD1ABC', 'name': 'a.txt'}),
               ('ft.private_discard', {'target': 'MD1ABC', 'name': '..'}),
               ('ft.private_release', {'call': 'MD3UP', 'name': 'up.bin', 'target': '../../x'}),
               ('ft.private_release', {'call': 'MD3UP', 'name': '../up.bin', 'target': 'MD1ABC'}),
               ('ft.private_release', {'call': 'MD3UP', 'name': os.path.join(self.qroot, 'MD3UP', 'up.bin'),
                                       'target': 'MD1ABC'}),
               ('ft.private_release', {'call': '/etc', 'name': 'up.bin', 'target': 'MD1ABC'}))
        core = SimpleNamespace()
        with mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value={'share_private_enabled': True}):
            for name, args in bad:
                cmd, checked = commands.check('net', 'admin', name, args)
                with self.assertRaises(Exception, msg=(name, args)):
                    cmd.fnc(core, **checked)
        self.assertTrue(os.path.isfile(self.outside))
        self.assertTrue(os.path.isfile(os.path.join(self.proot, 'MD1ABC', 'a.txt')))
        self.assertTrue(os.path.isfile(os.path.join(self.qroot, 'MD3UP', 'up.bin')))

    def test_link_in_private_folder_stays(self):
        os.makedirs(os.path.join(self.proot, 'MD1ABC'))
        link = os.path.join(self.proot, 'MD1ABC', 'link.txt')
        try:
            os.symlink(self.outside, link)
        except (OSError, NotImplementedError) as ex:
            self.skipTest(f'no symlinks here: {ex}')
        self.assertEqual(sp.files('MD1ABC'), [])
        self.assertFalse(sp.discard('MD1ABC', 'link.txt')[0])
        self.assertTrue(os.path.islink(link) and os.path.isfile(self.outside))


class TestUploadNotice(unittest.TestCase):
    """ PRIO 109 (b): one notice per complete upload, no foreign data in the text """

    def rx(self, done=False):
        rx = object.__new__(su.UploadRxFile)
        rx.grant = su.UploadGrant('MD1ABC', 1000)
        rx.name = 'n' * 100 + '\x1b[2J.txt'
        rx.done = done
        return rx

    def test_one_notice_for_a_complete_upload(self):
        rx = self.rx()
        with mock.patch.object(su.RxFile, 'finalize', return_value='/q/MD1ABC/x'), \
                mock.patch('core.notify.publish') as publish:
            self.assertEqual(rx.finalize(), '/q/MD1ABC/x')
            rx.done = True
            rx.finalize()                                   # already done: no second notice
        publish.assert_called_once()
        args, kw = publish.call_args
        self.assertEqual(args[0], 'ft_upload')
        self.assertNotIn('MD1ABC', args[1])
        self.assertNotIn('nnn', args[1])
        self.assertEqual(kw['key'], 'ft_upload')
        self.assertTrue(kw['detail'].startswith('MD1ABC: '))
        self.assertLessEqual(len(kw['detail']), len('MD1ABC: ') + su.DETAIL_NAME_MAX)
        self.assertNotIn('\x1b', kw['detail'])

    def test_incomplete_upload_no_notice(self):
        with mock.patch.object(su.RxFile, 'finalize', return_value=''), mock.patch('core.notify.publish') as publish:
            self.assertEqual(self.rx().finalize(), '')
        publish.assert_not_called()

    def test_notice_error_never_raises(self):
        with mock.patch('core.notify.publish', side_effect=RuntimeError('x')):
            su.notify_waiting('MD1ABC', 'a.txt')

    def test_category_on_by_default_with_texts(self):
        from cfg.notify_cfg import CATEGORIES
        from cfg.notify_category_tr import CATEGORY_TR
        from cfg.schema.notify import CATEGORY_TEXTS
        from core.notify.texts import text
        self.assertIs(CATEGORIES['ft_upload'], True)
        self.assertIn('ft_upload', CATEGORY_TEXTS)
        self.assertEqual(len(CATEGORY_TR['ft_upload'][0]), 9)
        self.assertIn('Quarantäne', text('ft_upload', 'DE'))
        self.assertIn('quarantine', text('ft_upload', 'EN'))


if __name__ == '__main__':
    unittest.main()
