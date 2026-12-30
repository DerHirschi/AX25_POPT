"""
PRIO 91 S3f: UDB GET / UDB PRIVAT (BBS CLI) and the file transfer side (ax25/ax25_ft/ft_udb.py).

- the switch (ft_cfg udb_get_enabled, off ex works), the right udb_get and a proven call (never a telnet guest)
- the file is built in memory and sent with DIDADIT (announced) or AutoBIN, one fetch per call and day; the gate
  is freed when the transfer ends, also when it cannot start
- receiving: a complete *.uds file from the trusted call goes into the User-DB preview, never applied; a file
  from another call, a guest, an aborted transfer, a too large file: no preview
"""
import collections
import os
import threading
import tempfile
import types
import unittest
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401  the USER_DB singleton loads here, not in a test's temp dir
from UserDB.sync import hub as udb_hub, keys, session, state, udb_file

from ax25.ax25_ft import ft_udb

NOW = 1798000000.0
BBS = 'MD2BBB'


try:
    from tests.ft_loopback import FakeFtConn, FtLoopback, ft_env
except ImportError:             # run from tests/
    from ft_loopback import FakeFtConn, FtLoopback, ft_env


class Conn(FakeFtConn):
    """ an AX.25 connection as ft_udb and FileTransport see it """

    def __init__(self, call=BBS, incoming=False, guest=False, port_typ='TELNET'):
        super().__init__(BBS)
        self.own_port = types.SimpleNamespace(port_typ=port_typ)    # PRIO 122 S1: UDB GET only over Telnet/AXIP
        self.to_call_str = call
        self.to_call_str_add = call
        self.is_incoming_conn = incoming
        self.guest = guest


class Base(TmpDataDirMixin, unittest.TestCase):

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()
        tmp = getattr(self, 'tmp_data_dir', None) or tempfile.mkdtemp()
        self.hub = session.SyncHub(self.db, keys.SyncPartners(os.path.join(tmp, 'k.json')),
                                   state.SyncState(os.path.join(tmp, 's.json')), own_calls=lambda: ['MD1AAA'],
                                   clock=lambda: NOW, audit=lambda *a, **k: None)
        udb_hub.reset()
        udb_hub._HOLD['hub'] = self.hub
        self.addCleanup(udb_hub.reset)
        udb_file.GATE = udb_file.FetchGate()
        self.db.update('MD5ABC', {'name': 'Erika', 'qth': 'Musterstadt'}, 'U', ts=int(NOW) - 100, create=True)
        self.db.update('MD6PRI', {'name': 'Privat'}, 'U', ts=int(NOW) - 100, create=True)
        guest = mock.patch('ax25.ax25_ft.ft_rx_guard.is_guest', lambda conn: bool(getattr(conn, 'guest', False)))
        guest.start()
        self.addCleanup(guest.stop)
        spawn = mock.patch.object(ft_udb, '_spawn', lambda fnc: fnc())     # the build worker runs at once here
        spawn.start()
        self.addCleanup(spawn.stop)

    def sent(self, conn):
        """ (ft, data) of the one queued TX """
        self.assertEqual(len(conn.ft_queue), 1)
        ft = conn.ft_queue[0]
        return ft, ft._opener.open().read()


class TestParse(unittest.TestCase):

    def test_since(self):
        self.assertEqual(ft_udb.parse_since([]), (0, False, ''))
        self.assertEqual(ft_udb.parse_since(['since', '261201']), (1796083200, False, ''))
        self.assertEqual(ft_udb.parse_since(['261201', 'wp']), (1796083200, True, ''))
        for bad in (['since'], ['2612'], ['261301'], ['xx1201'], ['261201', '261202'], ['２６１２０１']):
            self.assertEqual(ft_udb.parse_since(bad)[2], 'syntax', bad)


class TestFetch(Base):

    def fetch(self, conn, call='MD5ABC', args=(), didadit=False, now=NOW):
        # deliver: the port thread at once (TestPortThread checks the hand-over itself)
        return ft_udb.fetch(conn, self.db, BBS, call, list(args), didadit, now,
                            deliver=lambda job: ft_udb.start_send(conn, job))

    def test_sends_public_file_and_frees_gate_at_the_end(self):
        conn = Conn('MD5ABC', incoming=True)
        reply = self.fetch(conn, didadit=True)
        self.assertEqual(reply, 'Building the user DB file, it is sent when it is ready')
        ft, data = self.sent(conn)
        self.assertEqual((ft.param_filename, ft.param_protocol),
                         ('MD2BBB_udb_261223.uds', 'DIDADIT'))
        msg = udb_file.read_file(data, BBS)
        self.assertEqual({r.call for r in msg.records}, {'MD5ABC', 'MD6PRI'})
        self.assertEqual(udb_file.GATE.begin('MD5ABC', NOW), udb_file.E_DAY)    # once a day, also after the end
        ft._udb_end('DONE')
        self.assertNotIn('MD5ABC', udb_file.GATE._running)

    def test_autobin_without_didadit(self):
        conn = Conn('MD5ABC', incoming=True)
        self.fetch(conn)
        ft, data = self.sent(conn)
        self.assertEqual(ft.param_protocol, 'AutoBin')
        self.assertEqual(ft._read_opened(ft._opener, ft._read_limit)[0], data)     # the load worker reads it

    def test_private_entry_never_in_the_file(self):
        ft_udb._privat.clear()
        self.assertEqual(ft_udb.set_private(self.db, 'MD6PRI-7', True), 'Your entry is never in a user DB file')
        conn = Conn('MD5ABC', incoming=True)
        self.fetch(conn)
        _ft, data = self.sent(conn)
        self.assertEqual({r.call for r in udb_file.read_file(data, BBS).records}, {'MD5ABC'})
        self.assertEqual(ft_udb.set_private(self.db, 'MD9NON', True), 'No entry for your call')
        self.assertIsNone(self.db.get_entry('MD9NON', add_new=False))

    def test_once_a_day_and_two_at_once(self):
        first, second = Conn('MD5ABC'), Conn('MD7ABC')
        self.fetch(first)
        self.assertEqual(self.fetch(Conn('MD5ABC')), 'Already fetched today, try again tomorrow')
        self.fetch(second, call='MD7ABC')
        self.assertEqual(self.fetch(Conn('MD8ABC'), call='MD8ABC'), 'Busy, try again later')
        self.assertEqual(self.fetch(Conn('MD9ABC'), call='MD9ABC', now=NOW + 60), 'Busy, try again later')
        # a fetch that never ends frees itself after RUN_MAX_S (gate timeout, 43654d4fb)
        self.assertNotEqual(self.fetch(Conn('MD9ABC'), call='MD9ABC', now=NOW + udb_file.RUN_MAX_S + 1),
                            'Busy, try again later')
        udb_file.GATE.end('MD9ABC')
        for conn in (first, second):
            conn.ft_queue[0]._udb_end('ABORT')
        self.assertEqual(self.fetch(Conn('MD5ABC'), now=NOW + 86400), 'Building the user DB file, it is sent when it is ready')       # next UTC day

    def test_gate_freed_when_it_cannot_start(self):
        conn = Conn('MD5ABC')
        conn.ft_queue.append(object())          # a transfer waits
        self.assertEqual(self.fetch(conn), 'A transfer is running, try again later')
        self.assertFalse(udb_file.GATE._running)
        with mock.patch.object(udb_file, 'build_file', side_effect=RuntimeError('x')):
            self.assertEqual(self.fetch(Conn('MD7ABC'), call='MD7ABC'), 'Building the user DB file, it is sent when it is ready')
        self.assertFalse(udb_file.GATE._running)
        with mock.patch.object(ft_udb, 'send_file', lambda conn, data, name, proto, on_end: (on_end(), (None, 'x'))[1]):
            self.assertEqual(self.fetch(Conn('MD8ABC'), call='MD8ABC'), 'Building the user DB file, it is sent when it is ready')
        self.assertFalse(udb_file.GATE._running)

    def test_syntax_and_wp(self):
        self.assertEqual(self.fetch(Conn(), args=['since', 'gestern']), 'Syntax: UDB GET [SINCE YYMMDD]')
        self.assertEqual(self.fetch(Conn(), args=['WP']), 'UDB GET WP: not available yet')
        self.assertFalse(udb_file.GATE._running)

    def test_without_a_way_back_nothing_starts(self):
        self.assertEqual(ft_udb.fetch(Conn('MD5ABC'), self.db, BBS, 'MD5ABC', [], False, NOW),
                         'User DB file not available')
        self.assertFalse(udb_file.GATE._running)

    def test_worker_only_hands_the_bytes_over(self):
        """ SECURITY>KOORDINATION-340 SOLL 1: the worker never touches the connection; the port thread starts
            the transfer from the handed-over job """
        jobs, ready = [], []
        conn = Conn('MD5ABC')
        with mock.patch.object(ft_udb, '_spawn', jobs.append), \
                mock.patch.object(ft_udb, 'send_file', side_effect=AssertionError('queued by the worker')):
            ft_udb.fetch(conn, self.db, BBS, 'MD5ABC', [], True, NOW, deliver=ready.append)
            jobs.pop()()                        # the worker
        self.assertEqual((len(ready), conn.ft_queue), (1, []))
        self.assertEqual((ready[0]['name'], ready[0]['proto']), ('MD2BBB_udb_261223.uds', 'DIDADIT'))
        self.assertIn('MD5ABC', udb_file.GATE._running)
        self.assertTrue(ft_udb.start_send(conn, ready[0]))      # the port thread
        ft, data = self.sent(conn)
        self.assertEqual(data, ready[0]['data'])
        ft._udb_end('DONE')
        self.assertFalse(udb_file.GATE._running)
        told = []
        with mock.patch.object(ft_udb, '_spawn', jobs.append):
            ft_udb.fetch(Conn('MD7ABC'), self.db, BBS, 'MD7ABC', [], False, NOW, tell=told.append,
                         deliver=mock.Mock(side_effect=RuntimeError('full')))
            jobs.pop()()
        self.assertFalse(udb_file.GATE._running)
        self.assertEqual(told, [ft_udb.BUILD_FAILED])

    def test_since_drops_older(self):
        self.db.update('MD5OLD', {'name': 'Alt'}, 'U', ts=int(NOW) - 10 * 86400, create=True)
        conn = Conn('MD5ABC')
        self.fetch(conn, args=['since', ft_udb.time_text(NOW - 86400)])
        _ft, data = self.sent(conn)
        self.assertNotIn('MD5OLD', {r.call for r in udb_file.read_file(data, BBS).records})

    def test_built_in_a_worker_not_in_the_port_thread(self):
        """ Security SOLL 4: fetch returns before the file is built; the gate stays taken meanwhile """
        jobs = []
        conn = Conn('MD5ABC')
        with mock.patch.object(ft_udb, '_spawn', jobs.append), \
                mock.patch.object(udb_file, 'build_file', side_effect=AssertionError('built in the port thread')):
            self.assertEqual(self.fetch(conn), 'Building the user DB file, it is sent when it is ready')
        self.assertEqual((len(jobs), conn.ft_queue), (1, []))
        self.assertIn('MD5ABC', udb_file.GATE._running)
        jobs[0]()                               # the worker
        ft, _data = self.sent(conn)
        self.assertIn('MD5ABC', udb_file.GATE._running)                  # until the transfer ends
        ft._udb_end('DONE')
        self.assertNotIn('MD5ABC', udb_file.GATE._running)
        with mock.patch.object(ft_udb, '_spawn', side_effect=RuntimeError('no thread')):
            self.assertEqual(self.fetch(Conn('MD7ABC'), call='MD7ABC'), 'User DB file not available')
        self.assertNotIn('MD7ABC', udb_file.GATE._running)



class TestSpawn(unittest.TestCase):

    def test_spawn_is_a_daemon_thread(self):
        import threading
        with mock.patch.object(threading, 'Thread') as thread:
            ft_udb._spawn(len)
        self.assertEqual(thread.call_args[1], dict(target=len, name='FT-UDB-build', daemon=True))
        thread.return_value.start.assert_called_once_with()


class _RealProperty:
    """ call_unproven exactly as ax25Connection defines it: the class property, not a stub """
    call_unproven = __import__('ax25.ax25_l3.ax25Connection', fromlist=['AX25Conn']).AX25Conn.call_unproven

    def __init__(self, alias=False, reconnect=False):
        self.to_call_str = 'MD1BBS'
        self.is_incoming_conn = False
        self.call_by_alias = alias
        self.call_by_reconnect = reconnect


class TestLinkCall(unittest.TestCase):
    """ Security SOLL 1: a call taken from an alias or a 'reconnected to' line is no origin """

    def conn(self, **kw):
        conn = Conn('MD1BBS')
        conn.is_incoming_conn = False
        for key, value in kw.items():
            setattr(conn, key, value)
        return conn

    def test_against_the_real_property(self):
        """ SECURITY>KOORDINATION-340 MUSS 1: ax25Connection.call_unproven is a property """
        from ax25.ax25_l3.ax25Connection import AX25Conn
        # anchored at the real class (SECURITY>KOORDINATION-342 KANN): should AX25Conn ever make it a method again,
        # this fails, and link_call must be changed with it
        self.assertIsInstance(AX25Conn.__dict__['call_unproven'], property)
        self.assertIs(_RealProperty.__dict__['call_unproven'], AX25Conn.__dict__['call_unproven'])
        self.assertIsInstance(type(_RealProperty()).call_unproven, property)
        with mock.patch('ax25.ax25_ft.ft_rx_guard.peer_calls', lambda conn: ('', [])), \
                mock.patch('ax25.ax25_ft.ft_rx_guard.is_guest', lambda conn: False):
            self.assertEqual(ft_udb.link_call(_RealProperty()), 'MD1BBS')                # a real C MD1BBS
            self.assertEqual(ft_udb.link_call(_RealProperty(alias=True)), '')
            self.assertEqual(ft_udb.link_call(_RealProperty(reconnect=True)), '')

    def test_unproven_call_gives_nothing(self):
        with mock.patch('ax25.ax25_ft.ft_rx_guard.peer_calls', lambda conn: ('', [])), \
                mock.patch('ax25.ax25_ft.ft_rx_guard.is_guest', lambda conn: False):
            self.assertEqual(ft_udb.link_call(self.conn(call_unproven=False)), 'MD1BBS')   # C MD1BBS
            for why in ('alias', 'reconnect'):
                with self.subTest(why):
                    self.assertEqual(ft_udb.link_call(self.conn(call_unproven=True)), '')
            self.assertEqual(ft_udb.link_call(self.conn(call_unproven=None)), '')        # unknown: no
            self.assertEqual(ft_udb.link_call(self.conn(call_unproven=lambda: False)), '')   # not a bool: no


class TestReceive(Base):

    def write(self, sender=BBS, name=None, data=None):
        data = data if data is not None else udb_file.build_file(self.db, sender, NOW)[0]
        path = os.path.join(tempfile.mkdtemp(), name or udb_file.file_name(sender, NOW))
        with open(path, 'wb') as f:
            f.write(data)
        self.addCleanup(os.remove, path)
        return path

    def ft(self, path, conn=None, direction='RX'):
        return types.SimpleNamespace(dir=direction, connection=conn or Conn(BBS),
                                     class_protocol=types.SimpleNamespace(final_path=path))

    def run_review(self, ft, result='DONE'):
        t = ft_udb.review_received(ft, result)
        if t is not None:
            t.join(10)
        return t

    def test_file_from_the_bbs_goes_into_a_preview(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertIsNotNone(self.run_review(self.ft(self.write())))
        self.assertEqual([r['kind'] for r in self.hub.reviews()], ['file'])
        self.assertIn('User-DB preview', '\n'.join(logs.output))
        self.assertIsNone(self.db.get_entry('MD5ABC', add_new=False).__dict__.get('_never_set_marker'))

    def test_nothing_applied_by_itself(self):
        with mock.patch.object(self.hub, 'apply') as apply:
            self.run_review(self.ft(self.write()))
        apply.assert_not_called()

    def test_refused(self):
        path = self.write()
        cases = {
            'other call': self.ft(path, Conn('MD3XYZ')),
            'guest': self.ft(path, Conn(BBS, guest=True)),
            'incoming without L2': self.ft(path, types.SimpleNamespace(to_call_str=BBS, to_call_str_add=None,
                                                                         is_incoming_conn=True)),
        }
        for what, ft in cases.items():
            with self.subTest(what), self.assertLogs('PoPT', 'WARNING'):
                self.run_review(ft)
        big = self.write(data=b'UDS1 FILE ' + b'x' * (ft_udb.FILE_READ_MAX + 10), name='MD2BBB_udb_x.uds')
        with self.assertLogs('PoPT', 'WARNING') as logs:
            self.run_review(self.ft(big))
        self.assertIn('too large', '\n'.join(logs.output))
        self.assertEqual(self.hub.reviews(), [])

    def test_not_a_user_db_file(self):
        path = self.write()
        self.assertIsNone(self.run_review(self.ft(path), 'ABORT'))
        self.assertIsNone(self.run_review(self.ft(path, direction='TX')))
        self.assertIsNone(self.run_review(self.ft(self.write(name='a.txt'))))
        self.assertIsNone(self.run_review(self.ft('')))
        self.assertEqual(self.hub.reviews(), [])

    def test_link_not_followed(self):
        if not hasattr(os, 'symlink'):
            self.skipTest('no symlinks')
        path = self.write()
        link = os.path.join(os.path.dirname(path), 'MD2BBB_udb_link.uds')
        os.symlink(path, link)
        self.addCleanup(os.remove, link)
        self.assertEqual(ft_udb.review(link, BBS)[0], 0)


class TestEndToEnd(Base):
    """ the BBS (lb.tx, MD1TX) answers UDB GET of MD2RX, the user's PoPT (lb.rx) receives the file: preview """

    def transfer(self, proto_didadit: bool, rx_l2='MD1TX'):
        import threading
        dl = tempfile.mkdtemp()
        self.addCleanup(__import__('shutil').rmtree, dl, True)
        lb = FtLoopback(pac_len=128)
        lb.rx.to_call_str = lb.rx.to_call_str_add = rx_l2
        lb.rx.is_incoming_conn = False          # the user connected to the BBS
        with ft_env(dl):
            reply = ft_udb.fetch(lb.tx, self.db, 'MD1TX', 'MD2RX', [], proto_didadit, NOW,
                                 deliver=lambda job: ft_udb.start_send(lb.tx, job))
            self.assertEqual(reply, 'Building the user DB file, it is sent when it is ready')
            self.assertTrue(lb.run())
        files = [f.lower() for f in os.listdir(dl)]       # AutoBIN writes the name in capitals
        for t in [t for t in threading.enumerate() if t.name == 'FT-UDB-review']:
            t.join(5)                           # the preview is made in a worker thread
        return files, self.hub.reviews()

    def test_autobin(self):
        files, reviews = self.transfer(False)
        self.assertEqual(files, ['md1tx_udb_261223.uds'])
        self.assertEqual([(r['kind'], r['partner']) for r in reviews], [('file', 'MD1TX')])
        self.assertNotIn('MD2RX', udb_file.GATE._running)           # the BBS freed its gate at the end

    def test_didadit(self):
        files, reviews = self.transfer(True)
        self.assertEqual(files, ['md1tx_udb_261223.uds'])
        self.assertEqual(len(reviews), 1)

    def test_counter_check_file_over_another_link(self):
        """ the header names MD1TX, the file came from MD3XYZ: received, but never offered """
        with self.assertLogs('PoPT', 'WARNING') as logs:
            files, reviews = self.transfer(False, rx_l2='MD3XYZ')
        self.assertEqual((files, reviews), (['md1tx_udb_261223.uds'], []))
        self.assertIn('not offered', '\n'.join(logs.output))


class FakeCli:
    def __init__(self, conn, cli_name='BOX', unproven=False, right=True, login=False):
        self.connection = conn
        self.popt_handler = None
        self.userDB = None
        self.userDB_ent = None
        self.cli_name = cli_name
        self.cli_lang = 0
        self.cli_encoding = ('utf-8',)
        self.parameter = []
        self.stat_identifier = types.SimpleNamespace(didadit=True)
        self.rights = []
        self._notices = collections.deque()
        self._notice_lock = threading.Lock()
        self._right = right
        self._unproven = unproven
        self._user_login_passed = login
        self._BaycomAuth_srv = None

    def sysop_right(self, right='', login_too=False):
        self.rights.append(right)
        return self._right

    def call_unproven(self):
        return self._unproven


class TestCli(Base):

    def cmd(self, words, port_typ='TELNET', **kw):
        from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
        conn = Conn('MD5ABC', incoming=True, port_typ=port_typ)
        conn.my_call_str = BBS
        cli = FakeCli(conn, **kw)
        cli.userDB = self.db
        cli.parameter = [w.encode() for w in words]
        mod = CliCmdUserDB(cli)
        reply = mod.cmd_udb().strip()
        self.mod = mod
        mod.cron()                              # the port thread: cliMain.cli_cron
        return reply, cli, conn

    def test_switch_off(self):
        with mock.patch.object(ft_udb, 'udb_get_enabled', lambda: False):
            reply, _cli, conn = self.cmd(['GET'])
        self.assertEqual(reply, '# UDB GET is not enabled here')
        self.assertEqual(conn.ft_queue, [])

    def test_only_over_telnet_or_axip(self):
        """ PRIO 122 S1 (bbs_netx.md 3.7): nothing built over AX.25 radio, the reply says why """
        with mock.patch.object(ft_udb, 'udb_get_enabled', lambda: True):
            for typ in ('KISSSER', 'AXUDP_X', ''):
                with self.subTest(typ), mock.patch.object(ft_udb, 'fetch', side_effect=AssertionError('built')):
                    reply, _cli, conn = self.cmd(['GET'], port_typ=typ)
                    self.assertEqual(reply, '# UDB GET: only over Telnet or AXIP')
                    self.assertEqual(conn.ft_queue, [])
            reply, _cli, conn = self.cmd(['GET'], port_typ='AXIP')
            self.assertEqual(reply, '# ' + 'Building the user DB file, it is sent when it is ready')

    def test_switch_read_from_the_bbs_config(self):
        cfg = mock.patch('cfg.popt_config.POPT_CFG')
        popt = cfg.start()
        self.addCleanup(cfg.stop)
        for value, on in ((None, False), (False, False), ('yes', False), (1, False), (True, True)):
            with self.subTest(value):
                popt.get_BBS_cfg.return_value = {} if value is None else {'udb_get_enabled': value}
                self.assertIs(ft_udb.udb_get_enabled(), on)
                self.assertEqual(self.cmd(['GET'])[0] == '# ' + 'Building the user DB file, it is sent when it is ready', on)
                udb_file.GATE = udb_file.FetchGate()
        popt.get_BBS_cfg.side_effect = OSError('x')
        self.assertIs(ft_udb.udb_get_enabled(), False)

    def test_get_with_switch_right_and_proven_call(self):
        with mock.patch.object(ft_udb, 'udb_get_enabled', lambda: True):
            reply, cli, conn = self.cmd(['GET'])
            self.assertEqual(reply, '# ' + 'Building the user DB file, it is sent when it is ready')
            self.assertEqual(cli.rights, ['udb_get'])
            self.assertEqual(len(conn.ft_queue), 1)
            for kw, why in ((dict(right=False), 'right'), (dict(unproven=True), 'guest'), (dict(cli_name='NODE'), 'node')):
                with self.subTest(why):
                    reply, _cli, conn = self.cmd(['get'], **kw)
                    self.assertEqual(conn.ft_queue, [])
                    self.assertIn(reply, ('# UDB GET: no right', '# UDB GET is not enabled here'))

    def test_privat(self):
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        reply, _cli, _conn = self.cmd(['PRIVAT'])
        self.assertEqual(reply, '# Your entry is never in a user DB file')
        self.assertIs(self.db.get_entry('MD5ABC', add_new=False).udb_private, True)
        ent = self.db.get_entry('MD5ABC', add_new=False)
        ent.bbs_pw = 'geheim12345'                  # E12.76: OFF needs a stored BBS password and its login
        self.addCleanup(setattr, ent, 'bbs_pw', '')
        self.assertEqual(self.cmd(['privat', 'off'], login=True)[0], '# Your entry may be in a user DB file again')
        self.assertIs(self.db.get_entry('MD5ABC', add_new=False).udb_private, False)
        self.assertEqual(self.cmd(['PRIVAT', 'maybe'])[0], '# Syntax: UDB PRIVAT [ON|OFF]')
        self.assertIn('proven call', self.cmd(['PRIVAT'], unproven=True)[0])
        self.assertIs(self.db.get_entry('MD5ABC', add_new=False).udb_private, False)

    def test_privat_braked_and_audited(self):
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        with self.assertLogs('PoPT', 'INFO') as logs:
            for i in range(ft_udb.PRIVAT_PER_HOUR):
                self.assertNotIn('Too many', ft_udb.set_private(self.db, 'MD5ABC-3', i % 2 == 0, NOW + i))
            self.assertEqual(ft_udb.set_private(self.db, 'MD5ABC', False, NOW + 10), 'Too many changes, try again later')
        self.assertIs(self.db.get_entry('MD5ABC', add_new=False).udb_private, False)     # last allowed: off
        self.assertEqual(sum('UI audit: UDB PRIVAT MD5ABC' in line for line in logs.output), ft_udb.PRIVAT_PER_HOUR + 1)
        self.assertNotIn('Too many', ft_udb.set_private(self.db, 'MD5ABC', True, NOW + 3601))     # an hour later
        ft_udb._privat.clear()
        ft_udb._privat.update({f'MD{i}X': [NOW + i / 1000] for i in range(ft_udb.PRIVAT_CALLS_MAX)})
        # Security KANN 2: forged calls never lock the others out, the oldest is pushed out
        self.assertEqual(ft_udb.set_private(self.db, 'MD6PRI', True, NOW + 1), 'Your entry is never in a user DB file')
        self.assertEqual(len(ft_udb._privat), ft_udb.PRIVAT_CALLS_MAX)
        self.assertNotIn('MD0X', ft_udb._privat)
        self.assertIn('MD6PRI', ft_udb._privat)

    def test_privat_on_saved_at_once(self):
        """ Security SOLL 2 (PRIO 67): ON is saved at once; a failed save gives an error line """
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        with mock.patch.object(self.db, 'save_data', return_value=None) as save:
            self.assertEqual(ft_udb.set_private(self.db, 'MD5ABC', True, NOW), 'Your entry is never in a user DB file')
            self.assertEqual(save.call_count, 1)
            ft_udb.set_private(self.db, 'MD5ABC', False, NOW + 1)
            self.assertEqual(save.call_count, 1)                    # OFF is no withdrawal: the normal save
        for kind in (dict(side_effect=OSError('disk')), dict(return_value=False)):
            with self.subTest(kind), mock.patch.object(self.db, 'save_data', **kind):
                self.assertEqual(ft_udb.set_private(self.db, 'MD6PRI', True, NOW + 2),
                                 'Error: not saved, please try again later')
            ft_udb._privat.clear()
        # the REAL udb_file.set_private (no stub): '' -> kept, 'none' -> no entry, 'save' -> error line
        self.assertEqual(udb_file.set_private(self.db, 'MD9NON', True), 'none')
        self.assertEqual(ft_udb.set_private(self.db, 'MD9NON', True, NOW + 4), 'No entry for your call')
        with mock.patch.object(self.db, 'save_data', return_value=True):
            self.assertEqual(udb_file.set_private(self.db, 'MD5ABC', True), '')
        with mock.patch.object(self.db, 'save_data', return_value=False):
            self.assertEqual(udb_file.set_private(self.db, 'MD5ABC', True), 'save')
        with mock.patch.object(self.db, 'save_data', return_value=False), self.assertLogs('PoPT', 'WARNING') as logs:
            self.assertEqual(ft_udb.set_private(self.db, 'MD6PRI', True, NOW + 6),
                             'Error: not saved, please try again later')
        self.assertIn('not kept (save)', '\n'.join(logs.output))
        with mock.patch.object(udb_file, 'set_private', return_value='later'):          # unknown: never kept
            self.assertEqual(ft_udb.set_private(self.db, 'MD5ABC', True, NOW + 5),
                             'Error: not saved, please try again later')

    def test_privat_off_needs_the_box_login_where_a_password_is_stored(self):
        """ Security SOLL 3: OFF of a call with a BBS password only after the password login """
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        ent = self.db.get_entry('MD5ABC', add_new=False)
        ent.udb_private = True
        ent.bbs_pw = 'geheim12345'
        self.addCleanup(setattr, ent, 'bbs_pw', '')
        reply, _cli, _conn = self.cmd(['PRIVAT', 'OFF'])
        self.assertEqual(reply, '# Log in to the box first: a password is stored for your call')
        self.assertIs(ent.udb_private, True)
        self.assertEqual(self.cmd(['PRIVAT', 'ON'])[0], '# Your entry is never in a user DB file')    # ON: always
        from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
        conn = Conn('MD5ABC', incoming=True)
        conn.my_call_str = BBS
        cli = FakeCli(conn)
        cli.userDB = self.db
        cli._user_login_passed = True
        cli.parameter = [b'PRIVAT', b'OFF']
        self.assertEqual(CliCmdUserDB(cli).cmd_udb().strip(), '# Your entry may be in a user DB file again')
        self.assertIs(ent.udb_private, False)

    def test_privat_off_without_password_refused(self):
        """ E12.76, handbook UDB PRIVAT: OFF only if a BBS password is stored for the call (and after the BBS login);
            before R83 it was allowed unchecked (Security SOLL 3) - the handbook counts """
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        ent = self.db.get_entry('MD5ABC', add_new=False)
        ent.udb_private = True
        audits = []
        sec = types.SimpleNamespace(audit=lambda *a, **k: audits.append((a, k)))
        with mock.patch('core.security.get_security', lambda: sec):
            self.assertEqual(self.cmd(['PRIVAT', 'OFF'])[0],
                             '# UDB PRIVAT OFF needs a BBS password for your call: ask the sysop')
            self.assertIs(ent.udb_private, True)
            # not even after a BBS login: without a password stored there is none (fail closed); nor with SYS
            from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
            conn = Conn('MD5ABC', incoming=True)
            conn.my_call_str = BBS
            cli = FakeCli(conn)
            cli.userDB = self.db
            cli._BaycomAuth_srv = types.SimpleNamespace(is_auth=True)
            cli.parameter = [b'PRIVAT', b'OFF']
            self.assertIn('needs a BBS password', CliCmdUserDB(cli).cmd_udb())
        self.assertIs(ent.udb_private, True)
        self.assertEqual(audits, [])                                    # nothing changed, nothing audited

    def _privat_cli(self, mode=None, login=False, origin='same'):
        from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
        conn = Conn('MD5ABC', incoming=True)
        conn.my_call_str = BBS
        if mode is not None:
            conn.telnet_login_mode = mode
        cli = FakeCli(conn)
        cli.userDB = self.db
        cli._user_login_passed = login
        if origin != 'same':
            cli._origin_conn = lambda: origin           # cliBOX: the connection behind a local link
        cli.parameter = [b'PRIVAT', b'ON']
        return CliCmdUserDB(cli).cmd_udb().strip()

    def test_privat_telnet_call_only_is_not_proven(self):
        """ E12.76: a Telnet login 'nur Rufzeichen' (or guest) proves no call - no PRIVAT ON/OFF; the BBS
            password login proves it; a Telnet login with password, radio and AXIP stay as before """
        ft_udb._privat.clear()
        self.addCleanup(ft_udb._privat.clear)
        refused = '# Login first: only a proven call may change its entry'
        done = '# Your entry is never in a user DB file'
        for mode in ('call', 'guest', 'CALL'):
            with self.subTest(mode):
                self.assertEqual(self._privat_cli(mode), refused)
        ft_udb._privat.clear()
        for mode, kw in (('password', {}), (None, {}), ('', {}), ('call', dict(login=True))):
            with self.subTest(mode=mode, **kw):
                self.assertEqual(self._privat_cli(mode, **kw), done)
                ft_udb._privat.clear()
        # behind a local link (NODE -> BBS): the origin counts; an unknown origin proves nothing
        behind = Conn('MD5ABC', incoming=True)
        behind.telnet_login_mode = 'call'
        self.assertEqual(self._privat_cli(None, origin=behind), refused)
        self.assertEqual(self._privat_cli(None, origin=None), refused)
        behind.telnet_login_mode = 'password'
        self.assertEqual(self._privat_cli(None, origin=behind), done)

    def test_worker_failure_tells_the_user_through_the_port_thread(self):
        """ KOORDINATION SOLL: build_file raises -> gate free at once, one line queued for cli_cron, nothing sent
            by the worker; counter-check: a good build queues no line and sends the file """
        jobs = []
        with mock.patch.object(ft_udb, 'udb_get_enabled', lambda: True), mock.patch.object(ft_udb, '_spawn', jobs.append):
            reply, cli, conn = self.cmd(['GET'])
            self.assertEqual(reply, '# Building the user DB file, it is sent when it is ready')
            sent_before = list(conn.sent) if hasattr(conn, 'sent') else None
            with mock.patch.object(udb_file, 'build_file', side_effect=RuntimeError('x')):
                jobs.pop()()                                    # the worker
            self.mod.cron()
            self.assertFalse(udb_file.GATE._running)
            self.assertEqual(list(cli._notices), [ft_udb.BUILD_FAILED])
            self.assertEqual(conn.ft_queue, [])
            if sent_before is not None:
                self.assertEqual(list(conn.sent), sent_before)  # the worker wrote nothing itself
            udb_file.GATE = udb_file.FetchGate()
            reply, cli, conn = self.cmd(['GET'])
            jobs.pop()()
            self.assertEqual(conn.ft_queue, [])                 # the worker queued no transfer
            self.mod.cron()                                     # the port thread starts it
            self.assertEqual(list(cli._notices), [])
            self.assertEqual(len(conn.ft_queue), 1)

    def test_udb_lookup_unchanged(self):
        self.assertIn('MD5ABC', self.cmd(['MD5*'])[0])


if __name__ == '__main__':
    unittest.main()


class TestRightUdbGet(unittest.TestCase):
    """ the function right udb_get, way A (KOORDINATION): like every function right ex works in no level - only
        the sysop after the login ('all'), or a level / call the sysop grants it to """

    def test_levels(self):
        try:
            from tests.test_rights_n54 import RightsCase, entry
        except ImportError:
            from test_rights_n54 import RightsCase, entry

        class Case(RightsCase):
            def runTest(self):
                pass
        case = Case()
        case.setUp()
        self.addCleanup(case.doCleanups)
        case.levels['extended']['no_login'].append('udb_get')          # the sysop gives it to 'extended'
        rm = case.manager({'MD1EXT': entry(rights='extended'), 'MD1ADM': entry(rights='admin'),
                           'MD1BAS': entry(rights='basic'), 'MD1GST': entry(rights='guest')})
        self.assertTrue(rm.is_cli_right('MD1EXT', 'udb_get', False))
        self.assertTrue(rm.is_cli_right('MD1ADM-7', 'udb_get', True))
        self.assertFalse(rm.is_cli_right('MD1ADM', 'udb_get', False))
        for call in ('MD1BAS', 'MD1GST', 'MD9NEW'):
            with self.subTest(call):
                self.assertFalse(rm.is_cli_right(call, 'udb_get', False))

    def test_in_no_level_ex_works(self):
        from cfg.default_config import getNew_RightLevelTab
        from core.rights.registry import default_registry
        self.assertFalse(any('udb_get' in lst for lv in getNew_RightLevelTab().values() for lst in lv.values()))
        spec = default_registry().get('userdb.get')
        self.assertEqual((spec.min_role, spec.needs_login), ('admin', True))

    def test_text_in_every_language(self):
        from cfg.string_tab import STR_TABLE
        texts = STR_TABLE['func_right_udb_get']
        self.assertEqual(len(texts), 11)
        self.assertTrue(all('udb_get' in t for t in texts))


class TestBbsSwitch(unittest.TestCase):
    """ E8: bbs_main.udb_get_enabled, off ex works; PRIO 122 S1: set in the user DB sync window, no longer in
        the BBS settings - a BBS save keeps the value as it is (runtime field of bbs_cfg_check) """

    def test_default_and_model(self):
        from bbs.bbs_cfg_check import merge_runtime
        from cfg.default_config import getNew_BBS_cfg
        from gui.bbs_gui.bbs_settings import general_model as gm
        pms = dict(getNew_BBS_cfg(), user='MD1BBS', udb_get_enabled=True)
        self.assertIs(getNew_BBS_cfg()['udb_get_enabled'], False)
        form = gm.form_from_cfg(pms)
        self.assertNotIn('udb_get_enabled', form)
        new, errors = gm.collect(pms, form)
        self.assertEqual(errors, [])
        self.assertIs(new['udb_get_enabled'], True)                       # kept, not set from the form
        stale = dict(pms, udb_get_enabled=False)                          # a settings window opened before
        self.assertIs(merge_runtime(stale, dict(pms, udb_get_enabled=True))['udb_get_enabled'], True)
        self.assertNotIn('udb_get_enabled', merge_runtime(dict(pms), {}))  # live without it: off (default)

    def test_texts_and_schema(self):
        from cfg.string_tab import STR_TABLE
        from cfg.schema import bbs
        for key in ('bbs_lbl_udb_get_enabled', 'bbs_tip_udb_get_enabled'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)
        self.assertIn('bbs_main.udb_get_enabled', repr(bbs._ALL))


class TestSwitchOnlyOnSite(unittest.TestCase):
    """ KOORDINATION: udb_get_enabled like guest_sp_sysop - an import never switches it on, PRP never sets it """

    def test_import_never_switches_on(self):
        from cfg import cfg_transfer as T
        for local, file_value, expected in ((False, True, False), ({}, True, False), (True, True, True),
                                            (True, False, False)):
            with self.subTest(local=local, file=file_value):
                old = local if isinstance(local, dict) else {'udb_get_enabled': local}
                new = {'udb_get_enabled': file_value, 'user': 'MD1BBS'}
                for path in T.IMPORT_NEVER_SWITCHED_ON['bbs_main']:
                    T._never_switched_on(old, new, path)
                self.assertEqual((new['udb_get_enabled'], new['user']), (expected, 'MD1BBS'))

    def test_prp_local_only(self):
        from prp.prp_admin.prp_admin_modules import cfg_rules_const as R
        self.assertIn('udb_get_enabled', R._LOCAL_ONLY_FIELDS['bbs_main'])
