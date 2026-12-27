"""
Testwache R73, blind tests for FS PACSAT (PRIO 110), written from doc/protokolle/PACSAT_BROADCAST.md 3.6 point 14 and
10.1 (entry points) and file_transfer_popt.md 2.2, not from the code. Calls MD<n>xxx, temp folders only.
"""
import json
import os
import shutil
import tempfile
import unittest
from unittest import mock

from ax25.ax25_ft import share_upload, share_private
from ax25.ax25_ft.share_area import ShareArea
from ax25.ax25_ft.pacsat import pb_tx, pb_user, pfh
from cli.cli_commands import cli_cmd_share as cs
from ft_loopback import FtLoopback, ft_env

REFUSED = 'only with the right pacsat_tx'
KB = 1024
DAY = 1798416000.0        # 2026-12-27 12:00 UTC, a fixed noon


def write(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, 'wb') as fh:
        fh.write(data)


class Rights:
    def __init__(self, granted=('pacsat_tx',)):
        self.granted = set(granted)
        self.asked = []

    def is_cli_right(self, call, right, is_auth):
        self.asked.append(right)
        return right in self.granted and bool(is_auth)


class Cli:
    cli_name = 'NODE'
    cli_encoding = ('UTF-8', 'ignore')
    cli_lang = 0

    def __init__(self, conn, auth=True, unproven=False, rights=None):
        self.connection = conn
        self.popt_handler = None
        self.userDB = None
        self.userDB_ent = None
        self.parameter = []
        self.raw_input = b''
        self.state_index = 1
        self.stat_identifier = type('Sid', (), {'didadit': False})()
        self.cmds = []
        self._BaycomAuth_srv = type('A', (), {'is_auth': auth})()
        self._unproven = unproven
        self.rights_manager = rights if rights is not None else Rights()

    def call_unproven(self):
        return self._unproven

    def change_cli_state(self, state):
        self.state_index = state

    def set_parameter(self, val):
        self.parameter = val

    def help_page(self, name, sub='', fallback_en=True):
        return ''

    def get_ts_prompt(self):
        return '\rMD2RX>'

    def set_input(self, data):
        self.cmds.append(data)

    def exec_cmd(self):
        return ' OK\r'


class _Base(unittest.TestCase):
    CALL = 'MD1TX'

    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='tw_pacsat_')
        self.addCleanup(shutil.rmtree, self.base, True)
        self.root = os.path.join(self.base, 'pacsat')
        self.share = os.path.join(self.base, 'share')
        self.upl = os.path.join(self.base, 'upl')
        self.priv = os.path.join(self.base, 'priv')
        self.dl = os.path.join(self.base, 'dl')
        for d in (self.root, self.share, self.upl, self.priv, self.dl):
            os.makedirs(d)
        for obj, name, val in ((pb_tx, 'ROOT', self.root), (share_upload, 'UPLOAD_ROOT', self.upl),
                               (share_private, 'PRIVATE_ROOT', self.priv)):
            p = mock.patch.object(obj, name, val)
            p.start()
            self.addCleanup(p.stop)

    def cfg(self, **kw):
        from cfg.ft_cfg import normalize_ft_cfg
        raw = dict(pb_tx_enabled=True, pb_tx_ports=[0], share_enabled=True)
        raw.update(kw)
        return normalize_ft_cfg(raw)

    def book(self):
        with open(os.path.join(self.root, 'out_owner.json'), encoding='utf-8') as fh:
            return json.load(fh)

    def out_names(self):
        return sorted(f['name'] for f in pb_tx.out_files(self.root))


# ---- the right ----------------------------------------------------------------------------------------------------

class Right(unittest.TestCase):
    def test_pacsat_tx_explicit_only_and_login(self):
        from core.rights import registry
        r = registry.default_registry().get('pacsat.tx')
        self.assertTrue(r.explicit_only)
        self.assertTrue(r.needs_login)

    def test_not_given_by_a_role(self):
        """ 'all' / admin gets every registered right except the explicit_only ones """
        from core.rights import registry
        reg = registry.default_registry()
        rights = [r for r in (reg.get(n) for n in ('pacsat.tx', 'gpio.set')) if r is not None]
        self.assertTrue(all(r.explicit_only for r in rights))
        self.assertNotEqual(registry.cli_right('PACSAT') if hasattr(registry, 'cli_right') else None, 'all')


# ---- CLI: one command and prompt mode ----------------------------------------------------------------------------

class Cmd(_Base):
    def make(self, auth=True, unproven=False, rights=None, **cfg):
        cfg.setdefault('pb_tx_enabled', True)
        cfg.setdefault('pb_tx_ports', [0])
        cfg.setdefault('share_upload_enabled', True)
        cfg.setdefault('share_private_enabled', True)
        env = ft_env(self.dl, share_enabled=True, **cfg)
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        self.lb = FtLoopback(pac_len=128)
        self.cli = Cli(self.lb.rx, auth=auth, unproven=unproven, rights=rights)
        self.base_call = str(getattr(self.lb.rx, 'to_call_str', self.CALL)).split('-')[0]
        self.mod = cs.CliCmdShare(self.cli, area=ShareArea(self.share))
        write(os.path.join(self.share, 'news.txt'), b'N' * 100)
        return self.mod

    def fs(self, *args):
        self.cli.parameter = [a.encode() for a in args]
        return self.mod.cmd_fs()

    def line(self, text):
        self.cli.raw_input = text.encode() + b'\r'
        return self.mod.share_state()

    def test_ok_with_right(self):
        """ counter-check for every refusal below """
        self.make()
        out = self.fs('PACSAT', 'news.txt')
        self.assertIn('In the PACSAT broadcast as', out)
        self.assertEqual(self.out_names(), ['news.txt'])
        self.assertEqual(pb_user.owner_of('news.txt', root=self.root), self.base_call)

    def test_without_right_refused(self):
        self.make(rights=Rights(granted=()))
        self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_only_file_sysop_refused(self):
        self.make(rights=Rights(granted=('file_sysop',)))
        self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_without_sys_login_refused(self):
        self.make(auth=False)
        self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_unproven_call_refused(self):
        self.make(unproven=True)
        self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_prompt_mode_without_right_refused(self):
        self.make(rights=Rights(granted=()))
        self.fs()
        self.assertEqual(self.cli.state_index, cs.CliCmdShare.STATE_ID)
        self.assertIn(REFUSED, self.line('PACSAT news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_prompt_mode_with_right(self):
        self.make()
        self.fs()
        self.assertIn('In the PACSAT broadcast as', self.line('PACSAT news.txt'))
        self.assertEqual(self.out_names(), ['news.txt'])

    def test_prompt_mode_unproven_refused(self):
        self.make(unproven=True)
        self.fs()
        self.assertIn(REFUSED, self.line('PACSAT news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_login_braked_refused(self):
        """ R73 KOORDINATION: a braked SYS login refuses (anything but False); counter-check: False lets it through """
        import cli.cli_main.BaycomLoginServer as bls
        for braked in (True, 1, 'MD1TX', 30.0):
            with self.subTest(braked=braked):
                self.make()
                with mock.patch.object(bls, 'login_braked', lambda call, v=braked: v):
                    self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
                self.assertEqual(self.out_names(), [])
        with mock.patch.object(bls, 'login_braked', lambda call: False):
            self.assertIn('In the PACSAT broadcast as', self.fs('PACSAT', 'news.txt'))

    def test_login_braked_prompt_mode(self):
        import cli.cli_main.BaycomLoginServer as bls
        self.make()
        self.fs()
        with mock.patch.object(bls, 'login_braked', lambda call: True):
            self.assertIn(REFUSED, self.line('PACSAT news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_remote_lock_refused(self):
        """ R73 KOORDINATION: an active remote lock refuses; counter-check: unlocked goes """
        import UserDB.rights_manager as rm
        self.make()
        with mock.patch.object(rm, 'remote_control_locked', lambda: True):
            self.assertIn(REFUSED, self.fs('PACSAT', 'news.txt'))
            self.fs()
            self.assertIn(REFUSED, self.line('PACSAT news.txt'))
        self.assertEqual(self.out_names(), [])
        self.line('QUIT')
        with mock.patch.object(rm, 'remote_control_locked', lambda: False):
            self.assertIn('In the PACSAT broadcast as', self.fs('PACSAT', 'news.txt'))

    def test_server_off(self):
        self.make(pb_tx_enabled=False)
        self.assertIn('PACSAT broadcast is not enabled', self.fs('PACSAT', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_path_never_taken(self):
        write(os.path.join(self.base, 'secret.txt'), b'S')
        self.make()
        for bad in ('../secret.txt', '/etc/passwd', 'sub/../news.txt', os.path.join(self.base, 'secret.txt')):
            with self.subTest(bad=bad):
                self.assertIn('No such file', self.fs('PACSAT', bad))
        self.assertEqual(self.out_names(), [])

    def test_complete_upload_goes(self):
        self.make()
        write(os.path.join(self.upl, self.base_call, 'up.bin'), b'U' * 50)
        self.assertIn('In the PACSAT broadcast as', self.fs('PACSAT', 'UPL/up.bin'))
        self.assertEqual(self.out_names(), ['up.bin'])

    def test_incomplete_upload_refused(self):
        self.make()
        write(os.path.join(self.upl, self.base_call, 'half.bin.popt-part'), b'H' * 50)
        for name in ('UPL/half.bin', 'UPL/half.bin.popt-part'):
            with self.subTest(name=name):
                self.assertIn('No such file', self.fs('PACSAT', name))
        self.assertEqual(self.out_names(), [])

    def test_upload_of_other_call_refused(self):
        self.make()
        write(os.path.join(self.upl, 'MD9OTH', 'their.bin'), b'T' * 50)
        self.assertIn('No such file', self.fs('PACSAT', 'UPL/their.bin'))
        self.assertEqual(self.out_names(), [])

    def test_private_file(self):
        self.make()
        write(os.path.join(self.priv, self.base_call, 'mine.txt'), b'M' * 10)
        self.assertIn('In the PACSAT broadcast as', self.fs('PACSAT', 'PRIVAT/mine.txt'))
        self.assertEqual(self.out_names(), ['mine.txt'])

    def test_list_and_withdraw(self):
        self.make()
        self.assertIn('No broadcasts of yours', self.fs('PACSAT', 'LIST'))
        self.fs('PACSAT', 'news.txt')
        out = self.fs('PACSAT')
        self.assertIn('Your PACSAT broadcasts:', out)
        self.assertIn('news.txt', out)
        self.assertIn('Withdrawn', self.fs('PACSAT', 'DEL', 'news.txt'))
        self.assertEqual(self.out_names(), [])

    def test_too_large_cli(self):
        self.make()
        write(os.path.join(self.share, 'big.bin'), b'B' * (256 * KB + 1))
        self.assertIn('File too large (limit 256 KB)', self.fs('PACSAT', 'big.bin'))
        self.assertEqual(self.out_names(), [])


# ---- pb_user: limits, name, book ---------------------------------------------------------------------------------

class Limits(_Base):
    def put(self, name, size, call='MD1TX', now=DAY, **cfg):
        return pb_user.put(call, name, b'x' * size, self.cfg(**cfg), root=self.root, now=now)

    def test_defaults(self):
        c = self.cfg()
        self.assertEqual((c['pb_tx_user_max_kb'], c['pb_tx_user_per_day'], c['pb_tx_user_max_files'],
                          c['pb_tx_user_total_kb']), (256, 3, 4, 1024))

    def test_size_edge(self):
        ok, text = self.put('a.bin', 256 * KB)
        self.assertTrue(ok, text)
        ok, text = self.put('b.bin', 256 * KB + 1)
        self.assertFalse(ok)
        self.assertEqual(text, 'File too large (limit 256 KB)')

    def test_size_capped_by_server_max(self):
        ok, text = self.put('a.bin', 100 * KB + 1, pb_tx_max_size_kb=100)
        self.assertFalse(ok)
        self.assertIn('File too large', text)
        self.assertTrue(self.put('b.bin', 100 * KB, pb_tx_max_size_kb=100)[0])

    def test_empty(self):
        self.assertEqual(self.put('e.bin', 0), (False, 'File is empty'))

    def test_per_day_edge_and_withdraw_gives_nothing_back(self):
        for i in range(3):
            self.assertTrue(self.put(f'd{i}.bin', 10)[0])
        self.assertTrue(pb_user.withdraw('MD1TX', 'd0.bin', root=self.root, now=DAY)[0])
        self.assertEqual(self.put('d3.bin', 10), (False, 'Limit per day reached, try again tomorrow'))
        self.assertTrue(self.put('d4.bin', 10, call='MD2OTH')[0])          # per call
        self.assertTrue(self.put('d5.bin', 10, now=DAY + 86400)[0])        # next day

    def test_per_day_by_base_call_cli(self):
        """ the CLI passes the proven BASE call: SSIDs of one call share the day limit (pb_user takes the base call) """
        env = ft_env(self.dl, share_enabled=True, pb_tx_enabled=True, pb_tx_ports=[0])
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        write(os.path.join(self.share, 'n.txt'), b'n')
        outs = []
        for i, ssid in enumerate(('', '-1', '-15', '-7')):
            lb = FtLoopback(pac_len=128)
            base = str(lb.rx.to_call_str).split('-')[0]
            lb.rx.to_call_str = base + ssid
            cli = Cli(lb.rx)
            mod = cs.CliCmdShare(cli, area=ShareArea(self.share))
            write(os.path.join(self.share, f'n{i}.txt'), b'n')
            cli.parameter = [b'PACSAT', f'n{i}.txt'.encode()]
            outs.append(mod.cmd_fs())
        for out in outs[:3]:
            self.assertIn('In the PACSAT broadcast as', out)
        self.assertIn('Limit per day reached', outs[3])
        self.assertEqual(set(pb_user.owners(root=self.root).values()), {base})

    def test_files_edge(self):
        calls = ('MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD', 'MD5EEE')
        for i, call in enumerate(calls[:4]):
            self.assertTrue(self.put(f'f{i}.bin', 10, call=call)[0])
        self.assertEqual(self.put('f4.bin', 10, call=calls[4]),
                         (False, 'Too many broadcasts of users, try again later'))

    def test_files_at_most_server_max_minus_one(self):
        """ pb_tx_user_max_files is at most pb_tx_max_files - 1: one place stays for the sysop """
        kw = dict(pb_tx_max_files=3, pb_tx_user_max_files=10)
        self.assertTrue(self.put('m0.bin', 10, call='MD1AAA', **kw)[0])
        self.assertTrue(self.put('m1.bin', 10, call='MD2BBB', **kw)[0])
        self.assertEqual(self.put('m2.bin', 10, call='MD3CCC', **kw),
                         (False, 'Too many broadcasts of users, try again later'))

    def test_total_edge(self):
        calls = ('MD1AAA', 'MD2BBB', 'MD3CCC', 'MD4DDD')
        for i, call in enumerate(calls[:3]):
            self.assertTrue(self.put(f't{i}.bin', 256 * KB, call=call)[0])
        self.assertTrue(self.put('t3.bin', 256 * KB, call=calls[3])[0])         # exactly 1 MB
        self.assertTrue(pb_user.withdraw(calls[3], 't3.bin', root=self.root, now=DAY)[0])
        ok, text = self.put('t4.bin', 256 * KB + 0, call='MD5EEE', pb_tx_user_total_kb=1023)
        self.assertEqual((ok, text), (False, 'Broadcast space of users full, try again later'))

    def test_total_plus_one(self):
        calls = ('MD1AAA', 'MD2BBB', 'MD3CCC')
        for i, call in enumerate(calls):
            self.assertTrue(self.put(f'u{i}.bin', 256 * KB, call=call)[0])
        ok, text = self.put('u3.bin', 256 * KB + 1, call='MD4DDD', pb_tx_user_max_kb=300)
        self.assertEqual((ok, text), (False, 'Broadcast space of users full, try again later'))


class Name(_Base):
    def test_clean_name(self):
        for raw in ('a/b.txt', 'a\\b.txt', 'x\x00y', 'x\ry', 'x\ny', 'x\x1by', 'Grüße.txt', 'a' * 100):
            with self.subTest(raw=raw):
                out = pb_user.clean_name(raw)
                self.assertTrue(out)
                self.assertLessEqual(len(out), 64)
                self.assertTrue(all(32 <= ord(ch) < 127 for ch in out), repr(out))
                self.assertNotIn('/', out)
                self.assertNotIn('\\', out)

    def test_clean_name_keeps_good(self):
        self.assertEqual(pb_user.clean_name('news-2026_12.txt'), 'news-2026_12.txt')

    def test_put_returns_cleaned(self):
        ok, name = pb_user.put('MD1TX', '../e\x1bvil/x.txt', b'abc', self.cfg(), root=self.root, now=DAY)
        self.assertTrue(ok, name)
        self.assertEqual(name, pb_user.clean_name('../e\x1bvil/x.txt'))
        self.assertEqual(self.out_names(), [name])
        self.assertFalse(os.path.exists(os.path.join(self.base, 'x.txt')))


class Source(_Base):
    def source(self, name):
        """ _source is a method of the server (10.1); an instance without start, the root patched as in setUp """
        from ax25.ax25_ft.pacsat.pb_tx import PacsatServer
        srv = object.__new__(PacsatServer)
        srv.root = self.root
        return PacsatServer._source(srv, name)

    def test_source_is_base_call(self):
        ok, name = pb_user.put('MD1TX', 'src.txt', b'abc', self.cfg(), root=self.root, now=DAY)
        self.assertTrue(ok, name)
        self.assertEqual(pb_user.owner_of(name, root=self.root), 'MD1TX')
        self.assertEqual(self.book()['files'][name]['call'], 'MD1TX')
        from ax25.ax25_ft.pacsat.pb_tx import PacsatServer
        self.assertEqual(self.source(name), ((pfh.ID_SOURCE, b'MD1TX'),))

    def test_sysop_file_has_no_source(self):
        from ax25.ax25_ft.pacsat.pb_tx import PacsatServer
        self.assertEqual(self.source('sysop.txt'), ())

    def test_pfh_source_roundtrip(self):
        ok, name = pb_user.put('MD1TX', 'r.txt', b'abc', self.cfg(), root=self.root, now=DAY)
        from ax25.ax25_ft.pacsat.pb_tx import PacsatServer
        raw = pfh.build_pfh(b'abc', file_number=1, name='r', ext='txt', extra_items=self.source(name))
        self.assertEqual(pfh.parse_pfh(raw)[0].source, 'MD1TX')

    def test_cli_source_from_proof_not_input(self):
        """ the CLI takes the call of the connection, never a call in the command """
        env = ft_env(self.dl, share_enabled=True, pb_tx_enabled=True, pb_tx_ports=[0])
        env.__enter__()
        self.addCleanup(env.__exit__, None, None, None)
        lb = FtLoopback(pac_len=128)
        cli = Cli(lb.rx)
        mod = cs.CliCmdShare(cli, area=ShareArea(self.share))
        write(os.path.join(self.share, 'n.txt'), b'n')
        cli.parameter = [b'PACSAT', b'n.txt', b'MD9FAK']
        mod.cmd_fs()
        own = str(lb.rx.to_call_str).split('-')[0]
        if os.path.exists(os.path.join(self.root, 'out_owner.json')):
            self.assertNotIn('MD9FAK', json.dumps(self.book()))
        if pb_user.owner_of('n.txt', root=self.root):
            self.assertEqual(pb_user.owner_of('n.txt', root=self.root), own)


class Book(_Base):
    def test_book_written(self):
        pb_user.put('MD1TX', 'b.txt', b'abc', self.cfg(), root=self.root, now=DAY)
        book = self.book()
        self.assertEqual(book['files']['b.txt']['size'], 3)
        self.assertEqual(book['days'][next(iter(book['days']))]['MD1TX'], 1)

    def test_broken_book_fail_closed(self):
        for broken in (b'{', b'[]', b'{"files": 1}', b'\xff\xfe', b''):
            with self.subTest(broken=broken):
                path = os.path.join(self.root, 'out_owner.json')
                write(path, broken)
                ok, text = pb_user.put('MD1TX', 'x.txt', b'abc', self.cfg(), root=self.root, now=DAY)
                self.assertEqual((ok, text), (False, 'PACSAT list not readable, ask the sysop'))
                self.assertEqual(self.out_names(), [])
                with open(path, 'rb') as fh:
                    self.assertEqual(fh.read(), broken)              # never reset

    def test_withdraw_rules(self):
        pb_user.put('MD1TX', 'w.txt', b'abc', self.cfg(), root=self.root, now=DAY)
        self.assertEqual(pb_user.withdraw('MD2OTH', 'w.txt', root=self.root), (False, 'No such broadcast'))
        self.assertTrue(pb_user.withdraw('MD2OTH', 'w.txt', sysop=True, root=self.root)[0])
        self.assertEqual(self.out_names(), [])

    def test_sysop_file_not_withdrawable_by_user(self):
        write(os.path.join(self.root, 'out', 'sys.txt'), b's')
        self.assertEqual(pb_user.owner_of('sys.txt', root=self.root), '')
        self.assertEqual(pb_user.withdraw('MD1TX', 'sys.txt', root=self.root), (False, 'No such broadcast'))


if __name__ == '__main__':
    unittest.main()
