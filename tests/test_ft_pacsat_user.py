import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
R72 PRIO 110 (DEV-FileTransfer; sketch berichte/SKIZZE_PRIO110_PACSAT_CLI.md, SECURITY>FILETRANSFER-24,
KOORDINATION>FILETRANSFER-64): FS PACSAT - users with the right pacsat_tx put files into the PACSAT broadcast.
Checked: the right and the proof (fail closed), PACSAT TX off, only listed files (never a path, only complete
uploads: SOLL 1), the name on the air cleaned (SOLL 2), the limits, the book (owner, day counter, broken = no put,
KANN 4), PFH source = the proven base call (F2), withdraw own / sysop, owner in pacsat.state, the notice.
Temp folders only, calls invented (MD<n>xxx).
"""
import json
import os
import shutil
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_ft import share_private as sp
from ax25.ax25_ft import share_upload as su
from ax25.ax25_ft.pacsat import pb_tx, pb_user, pfh
from ax25.ax25_ft.share_area import ShareArea
from cli.cli_commands import cli_cmd_share as cs
from ft_loopback import ft_env
from test_ft_didadit import PrepLoopback as FtLoopback
from test_ft_share import FakeCli, write
from test_ft_upload import Auth

CFG = dict(pb_tx_user_max_kb=256, pb_tx_user_per_day=3, pb_tx_user_max_files=4, pb_tx_user_total_kb=1024,
           pb_tx_max_size_kb=2048, pb_tx_max_files=16)


class Rights:
    def __init__(self, pacsat=True, file_sysop=False):
        self.pacsat, self.file_sysop = pacsat, file_sysop

    def is_cli_right(self, call, right, is_auth):
        return is_auth and ((right == cs.RIGHT_PACSAT_TX and self.pacsat)
                            or (right == cs.RIGHT_FILE_SYSOP and self.file_sysop))


class _Base(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_pbu_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = os.path.join(self.base, 'ft_pacsat')
        self.share = os.path.join(self.base, 'ft_share')
        self.qroot = os.path.join(self.base, 'ft_share_upload')
        self.proot = os.path.join(self.base, 'ft_share_private')
        for target, value in ((pb_tx, ('ROOT', self.root)), (su, ('UPLOAD_ROOT', self.qroot)),
                              (sp, ('PRIVATE_ROOT', self.proot))):
            p = mock.patch.object(target, *value)
            p.start()
            self.addCleanup(p.stop)
        self.outside = os.path.join(self.base, 'secret.txt')
        write(self.outside, b'secret')

    def out(self):
        return sorted(f['name'] for f in pb_tx.out_files(self.root))

    def book(self):
        with open(os.path.join(self.root, pb_user.BOOK), encoding='utf-8') as fh:
            return json.load(fh)


class TestBook(_Base):
    def put(self, call='MD1ABC', name='a.txt', data=b'x' * 100, **cfg):
        return pb_user.put(call, name, data, dict(CFG, **cfg), 'FS:/', self.root)

    def test_put_owner_and_withdraw(self):
        self.assertEqual(self.put(), (True, 'a.txt'))
        self.assertEqual(pb_user.owners(self.root), {'a.txt': 'MD1ABC'})
        self.assertEqual([f['name'] for f in pb_user.files_of('MD1ABC', self.root)], ['a.txt'])
        self.assertEqual(pb_user.files_of('MD2XYZ', self.root), [])
        self.assertEqual(pb_user.withdraw('MD2XYZ', 'a.txt', root=self.root), (False, 'No such broadcast'))
        self.assertEqual(pb_user.withdraw('MD1ABC', 'a.txt', root=self.root), (True, ''))
        self.assertEqual(self.out(), [])

    def test_sysop_withdraws_any_but_not_his_own_files(self):
        write(os.path.join(self.root, 'out', 'sysop.txt'), b'sysop')
        self.put()
        self.assertFalse(pb_user.withdraw('MD9SYS', 'sysop.txt', sysop=True, root=self.root)[0])
        self.assertTrue(pb_user.withdraw('MD9SYS', 'a.txt', sysop=True, root=self.root)[0])
        self.assertEqual(self.out(), ['sysop.txt'])

    def test_limits(self):
        self.assertIn('too large', self.put(data=b'x' * (256 * 1024 + 1))[1])
        self.assertIn('too large', self.put(data=b'x' * 2048, pb_tx_user_max_kb=8, pb_tx_max_size_kb=1)[1])
        self.assertEqual(self.put(data=b'')[1], 'File is empty')
        for n in range(3):
            self.assertTrue(self.put(name=f'd{n}.txt')[0])
        self.assertIn('per day', self.put(name='d3.txt')[1])
        pb_user.withdraw('MD1ABC', 'd0.txt', root=self.root)
        self.assertIn('per day', self.put(name='d4.txt')[1], 'withdrawing gives nothing back')
        self.assertTrue(self.put(call='MD2XYZ', name='e.txt')[0])          # per call
        self.assertIn('Too many', self.put(call='MD3AAA', name='f.txt', pb_tx_user_max_files=3)[1])
        self.assertIn('Too many', self.put(call='MD3AAA', name='f.txt', pb_tx_max_files=4)[1], 'sysop keeps one')
        self.assertIn('space', self.put(call='MD3AAA', name='g.txt', data=b'x' * 1024, pb_tx_user_total_kb=1)[1])

    def test_day_counter_survives_and_ages(self):
        now = time.time()
        for n in range(3):
            pb_user.put('MD1ABC', f'd{n}.txt', b'x', CFG, '', self.root, now=now)
        self.assertIn('per day', pb_user.put('MD1ABC', 'd9.txt', b'x', CFG, '', self.root, now=now)[1])
        for n in range(3):
            pb_user.withdraw('MD1ABC', f'd{n}.txt', root=self.root, now=now)
        self.assertTrue(pb_user.put('MD1ABC', 'n.txt', b'x', CFG, '', self.root, now=now + 86400)[0])
        self.assertLessEqual(len(self.book()['days']), pb_user.DAYS_KEEP)

    def test_broken_book_fails_closed(self):
        self.put()
        path = os.path.join(self.root, pb_user.BOOK)
        for broken in ('{not json', '[]', '{"files": {"a.txt": 5}}', '{"days": {"2026-12-27": {"MD1ABC": "x"}}}'):
            with open(path, 'w', encoding='utf-8') as fh:
                fh.write(broken)
            with self.subTest(broken=broken), self.assertLogs('PoPT', 'WARNING'):
                self.assertIn('not readable', self.put(name='b.txt')[1])
            with open(path, encoding='utf-8') as fh:
                self.assertEqual(fh.read(), broken, 'never reset')
        self.assertEqual(self.out(), ['a.txt'])
        self.assertEqual(pb_user.owners(self.root), {})

    def test_owner_needs_the_same_file(self):
        self.put()
        os.remove(os.path.join(self.root, 'out', 'a.txt'))
        write(os.path.join(self.root, 'out', 'a.txt'), b'sysop file, other size')
        self.assertEqual(pb_user.owners(self.root), {}, 'a file the sysop put in later is his')
        self.put(name='c.txt')
        pb_user.forget('c.txt', self.root)
        self.assertNotIn('c.txt', self.book()['files'])

    def test_name_on_the_air_cleaned(self):
        for raw, clean in (('Karte Ölmühle.png', 'Karte_Olmuhle.png'), ('../../etc/passwd', 'etc_passwd'),
                           ('a\x1b[2Jb\x00.txt', 'a_[2Jb_.txt'), ('.hidden', 'hidden'), ('‮exe.txt', 'exe.txt'),
                           ('', 'file')):
            got = pb_user.clean_name(raw)
            self.assertTrue(all(32 < ord(c) < 127 for c in got) and '/' not in got and '\\' not in got, got)
            self.assertEqual(got, clean, raw)
        long = pb_user.clean_name('n' * 300 + '.txt')
        self.assertEqual(len(long), pb_user.NAME_MAX)
        self.assertTrue(long.endswith('.txt'))

    def test_out_add_data_takes_no_path(self):
        for name in ('../x', '/etc/x', '.x', '', 'a/b'):
            with self.assertRaises(ValueError, msg=name):
                pb_tx.out_add_data(name, b'x', 10, self.root)
        self.assertEqual(pb_tx.out_add_data('a.txt', b'x', 10, self.root), 'a.txt')
        self.assertEqual(pb_tx.out_add_data('a.txt', b'y', 10, self.root), 'a_1.txt')     # never overwritten

    def test_notice_without_foreign_data(self):
        with mock.patch('core.notify.publish') as publish:
            self.put(name='geheim.txt')
        args, kw = publish.call_args
        self.assertEqual(args[0], 'pacsat_user')
        self.assertNotIn('MD1ABC', args[1])
        self.assertNotIn('geheim', args[1])
        self.assertEqual(kw['detail'], 'MD1ABC: geheim.txt')
        self.assertEqual(kw['key'], 'pacsat_user')

    def test_audit_line(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.put(name='x.txt')
            pb_user.withdraw('MD1ABC', 'x.txt', root=self.root)
        text = '\n'.join(logs.output)
        self.assertIn("PACSAT: MD1ABC put 'x.txt' (100 bytes) from FS:/", text)
        self.assertIn("PACSAT: MD1ABC withdrew 'x.txt' of MD1ABC", text)


class TestPfhSource(_Base):
    def test_source_is_the_owner(self):
        pb_user.put('MD1ABC', 'a.txt', b'x' * 10, CFG, '', self.root)
        write(os.path.join(self.root, 'out', 'sysop.txt'), b'sysop')
        srv = object.__new__(pb_tx.PacsatServer)
        srv.root = self.root
        self.assertEqual(srv._source('a.txt'), ((pfh.ID_SOURCE, b'MD1ABC'),))
        self.assertEqual(srv._source('sysop.txt'), ())
        raw = pfh.build_pfh(b'x' * 10, file_number=1, name='A', ext='TXT', extra_items=srv._source('a.txt'))
        self.assertEqual(pfh.parse_pfh(raw)[0].source, 'MD1ABC')


class TestCli(_Base):
    """ FS PACSAT in the CLI: lb.rx is PoPT, the remote station is MD1TX """

    def make(self, auth=True, proven=True, pacsat=True, file_sysop=False, **cfg):
        raw = dict(share_enabled=True, share_private_enabled=True, share_upload_enabled=True, pb_tx_enabled=True,
                   pb_tx_ports=[0])
        raw.update(cfg)
        env = ft_env(os.path.join(self.base, 'dl'), **raw)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        self.lb = FtLoopback(pac_len=128)
        self.cli = FakeCli(self.lb.rx)
        self.cli._BaycomAuth_srv = Auth(auth)
        self.cli.call_unproven = lambda: not proven
        self.cli.rights_manager = Rights(pacsat, file_sysop)
        self.mod = cs.CliCmdShare(self.cli, area=ShareArea(self.share))
        write(os.path.join(self.share, 'karten', 'jo40.png'), b'png' * 10)
        write(os.path.join(self.share, 'readme.txt'), b'readme')
        return self.mod

    def fs(self, *args):
        self.cli.parameter = [a.encode() for a in args]
        return self.mod.cmd_fs()

    def test_refused_without_right_login_proof_or_server(self):
        for kw, text in ((dict(pacsat=False), 'pacsat_tx'), (dict(auth=False), 'pacsat_tx'),
                         (dict(proven=False), 'pacsat_tx'), (dict(pb_tx_enabled=False), 'not enabled'),
                         (dict(pb_tx_ports=[]), 'not enabled')):
            self.make(**kw)
            with self.subTest(kw=kw):
                self.assertIn(text, self.fs('PACSAT', 'readme.txt'))
        self.assertEqual(self.out(), [])

    def mode(self, line):
        """ one line in the file surf mode (prompt FS:/>, no 'FS' before the command) """
        self.cli.raw_input = line.encode() + b'\r'
        return self.mod.share_state()

    def test_without_the_right_nothing_also_in_the_mode(self):
        """ RECHTE (via KOORDINATION): PACSAT is a sub command of FS - the CLI gate does not see it, the handler
            checks pacsat_tx before any effect, for put, LIST and DEL, with and without the 'FS' prefix """
        self.make(pacsat=False)
        pb_user.put('MD1TX', 'mine.txt', b'x', CFG, '', self.root)        # an own broadcast from before
        self.fs()                                                         # enter the mode
        for line in ('PACSAT readme.txt', 'PACSAT LIST', 'PACSAT', 'PACSAT DEL mine.txt', 'pacsat readme.txt'):
            with self.subTest(line=line):
                out = self.mode(line)
                self.assertIn('pacsat_tx', out)
                self.assertNotIn('mine.txt', out)
        for args in (('PACSAT', 'readme.txt'), ('PACSAT', 'LIST'), ('PACSAT', 'DEL', 'mine.txt')):
            self.assertIn('pacsat_tx', self.fs(*args), args)
        self.assertEqual(self.out(), ['mine.txt'])
        self.assertEqual(pb_user.owners(self.root), {'mine.txt': 'MD1TX'})

    def test_remote_lock_and_brake(self):
        self.make()
        with mock.patch('UserDB.rights_manager.remote_control_locked', return_value=True):
            self.assertIn('pacsat_tx', self.fs('PACSAT', 'readme.txt'))
        from cli.cli_main import BaycomLoginServer
        with mock.patch.object(BaycomLoginServer, 'login_braked', return_value=True):
            self.assertIn('pacsat_tx', self.fs('PACSAT', 'readme.txt'))
        self.assertEqual(self.out(), [])

    def test_put_list_withdraw(self):
        self.make()
        out = self.fs('PACSAT', 'readme.txt')
        self.assertIn('In the PACSAT broadcast as readme.txt', out)
        self.assertEqual(self.out(), ['readme.txt'])
        self.assertEqual(pb_user.owners(self.root), {'readme.txt': 'MD1TX'})
        self.assertIn('readme.txt', self.fs('PACSAT', 'LIST'))
        self.assertIn('readme.txt', self.fs('PACSAT'))
        self.assertIn('Withdrawn', self.fs('PACSAT', 'DEL', 'readme.txt'))
        self.assertEqual(self.out(), [])

    def test_from_subfolder_private_and_own_upload(self):
        self.make()
        self.fs('CD', 'karten')
        self.assertIn('jo40.png', self.fs('PACSAT', 'jo40.png'))
        write(os.path.join(self.proot, 'MD1TX', 'mine.txt'), b'mine')
        self.fs('CD', '/')
        self.assertIn('mine.txt', self.fs('PACSAT', 'PRIVAT/mine.txt'))
        write(os.path.join(self.qroot, 'MD1TX', 'up.bin'), b'upload')
        self.assertIn('up.bin', self.fs('PACSAT', 'UPL/up.bin'))
        self.assertEqual(self.out(), ['jo40.png', 'mine.txt', 'up.bin'])
        self.assertEqual(self.book()['files']['up.bin']['from'], 'UPL')

    def test_only_complete_own_uploads(self):
        self.make()
        write(os.path.join(self.qroot, 'MD1TX', 'half.bin.popt-part'), b'half')
        write(os.path.join(self.qroot, 'MD2XYZ', 'theirs.bin'), b'theirs')
        for name in ('UPL/half.bin.popt-part', 'UPL/half.bin', 'UPL/theirs.bin', 'UPL/../MD2XYZ/theirs.bin'):
            self.assertIn('No such file', self.fs('PACSAT', name), name)
        self.assertEqual(self.out(), [])

    def test_never_a_path_or_a_link(self):
        self.make()
        try:
            os.symlink(self.outside, os.path.join(self.share, 'link.txt'))
        except (OSError, NotImplementedError):
            pass
        write(os.path.join(self.proot, 'MD2XYZ', 'theirs.txt'), b'theirs')
        for name in ('../secret.txt', self.outside, 'link.txt', 'PRIVAT/theirs.txt', 'PRIVAT/../MD2XYZ/theirs.txt',
                     '../ft_pacsat/out_owner.json', 'karten/../../secret.txt'):
            self.assertIn('No such file', self.fs('PACSAT', name), name)
        self.assertEqual(self.out(), [])

    def test_foreign_withdraw_and_sysop(self):
        self.make()
        pb_user.put('MD2XYZ', 'theirs.txt', b'x', CFG, '', self.root)
        self.assertIn('No such broadcast', self.fs('PACSAT', 'DEL', 'theirs.txt'))
        self.make(pacsat=False, file_sysop=True)
        self.assertIn('Withdrawn', self.fs('PACSAT', 'DEL', 'theirs.txt'))
        self.assertEqual(self.out(), [])


class TestAudit(_Base):
    """ SECURITY>FILETRANSFER-26 SOLL 1: put, withdraw and a sysop withdraw each write one security audit line,
        names and sizes only, never the content """
    def setUp(self):
        super().setUp()
        self.sec = mock.MagicMock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def lines(self):
        return [(c.args, c.kwargs) for c in self.sec.audit.call_args_list]

    def test_put_withdraw_sysop(self):
        pb_user.put('MD1ABC', 'a.txt', b'SECRET-CONTENT', CFG, 'FS:/maps', self.root)
        pb_user.put('MD1ABC', 'b.txt', b'SECRET-CONTENT', CFG, 'UPL', self.root)
        pb_user.withdraw('MD1ABC', 'a.txt', root=self.root)
        pb_user.withdraw('MD9SYS', 'b.txt', sysop=True, root=self.root)
        self.assertEqual(self.lines(), [
            (('ft', 'pacsat_put'), dict(call='MD1ABC', name='a.txt', size=14, origin='FS:/maps')),
            (('ft', 'pacsat_put'), dict(call='MD1ABC', name='b.txt', size=14, origin='UPL')),
            (('ft', 'pacsat_withdraw'), dict(call='MD1ABC', name='a.txt', by='MD1ABC', owner='MD1ABC', sysop=False)),
            (('ft', 'pacsat_withdraw'), dict(call='MD9SYS', name='b.txt', by='MD9SYS', owner='MD1ABC', sysop=True))])
        self.assertNotIn('SECRET', repr(self.lines()))

    def test_refused_writes_nothing_and_errors_do_not_break(self):
        self.assertFalse(pb_user.withdraw('MD1ABC', 'none.txt', root=self.root)[0])
        self.assertEqual(self.lines(), [])
        self.sec.audit.side_effect = RuntimeError('x')
        with self.assertLogs('PoPT', 'WARNING'):
            self.assertTrue(pb_user.put('MD1ABC', 'a.txt', b'x', CFG, '', self.root)[0])

    def test_gui_remove(self):
        from ax25.ax25_ft.pacsat import pb_ui_port
        pb_user.put('MD1ABC', 'a.txt', b'x', CFG, '', self.root)
        pb_ui_port._out_remove(SimpleNamespace(), 'a.txt')
        self.assertEqual(self.lines()[-1], (('ft', 'pacsat_withdraw'),
                                            dict(call='', name='a.txt', by='local sysop', ip='', owner='MD1ABC',
                                                 sysop=True)))

    def test_gui_remove_by_a_net_admin(self):
        """ SECURITY>FILETRANSFER-28: pacsat.out_remove by a net admin names the account and the address """
        from ax25.ax25_ft.pacsat import pb_ui_port
        from core.ui_port import commands
        from core.ui_port.clients import registry
        core = SimpleNamespace()
        net = registry(core).register('net', 'admin', 'MD1ABC')
        net.peer = '192.0.2.7'
        pb_user.put('MD2XYZ', 'a.txt', b'x', CFG, '', self.root)
        pb_ui_port._out_remove(core, 'a.txt', client=net.id)
        self.assertEqual((self.lines()[-1][1]['by'], self.lines()[-1][1]['ip']), ('net:MD1ABC', '192.0.2.7'))
        self.assertTrue(commands.COMMANDS['pacsat.out_remove'].with_client)


class TestFacade(_Base):
    def test_state_shows_owner_and_remove_forgets(self):
        from ax25.ax25_ft.pacsat import pb_ui_port
        pb_user.put('MD1ABC', 'a.txt', b'x', CFG, '', self.root)
        write(os.path.join(self.root, 'out', 'sysop.txt'), b'sysop')
        rows = {r['name']: r['owner'] for r in pb_ui_port._out_rows()}
        self.assertEqual(rows, {'a.txt': 'MD1ABC', 'sysop.txt': ''})
        with self.assertLogs('PoPT', 'INFO') as logs:
            pb_ui_port._out_remove(SimpleNamespace(), 'a.txt')
        self.assertIn("PACSAT: sysop removed 'a.txt' of MD1ABC", '\n'.join(logs.output))
        self.assertNotIn('a.txt', self.book()['files'])

    def test_view_shows_the_call(self):
        from gui.ft import ft_pacsat_view as view
        rows = view.own_rows({'out': [{'name': 'a.txt', 'size': 1, 'time': 0, 'owner': 'MD1ABC'},
                                      {'name': 'b.txt', 'size': 1, 'time': 0, 'owner': ''}]}, lambda k: k)
        self.assertEqual(rows['a.txt'][0], 'a.txt (MD1ABC)')
        self.assertEqual(rows['b.txt'][0], 'b.txt')

    def test_category_on_by_default(self):
        from cfg.notify_cfg import CATEGORIES
        from cfg.notify_category_tr import CATEGORY_TR
        from cfg.schema.notify import CATEGORY_TEXTS
        self.assertIs(CATEGORIES['pacsat_user'], True)
        self.assertIn('pacsat_user', CATEGORY_TEXTS)
        self.assertEqual(len(CATEGORY_TR['pacsat_user'][0]), 9)


if __name__ == '__main__':
    unittest.main()
