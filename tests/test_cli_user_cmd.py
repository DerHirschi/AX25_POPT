"""USER / UDB commands (cli_cmd_userDB.py) and the row collector (cli/cli_user_collect.py)."""
import re
import os
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace

from cli import cli_user_collect as C
from cli_fake import make_cli


class Conn(SimpleNamespace):
    """ AX.25 connection / L4 session stand-in with the fields the collector reads. """
    def __init__(self, to, my='MD1NOD', port=0, incoming=True, state=5, uid='', cli='NODE', **kw):
        super().__init__(to_call_str=to, my_call_str=my, own_port=SimpleNamespace(port_id=port, port_typ='KISS'),
                         is_incoming_conn=incoming, l3_state_id=state, uid=uid or 'AX-' + to,
                         cli=SimpleNamespace(cli_name=cli), LINK_Connection=None, axip_add=(),
                         time_start=datetime.now() - timedelta(seconds=90), rx_byte_count=10,
                         tx_byte_count=20, vr=1, n2=0, tx_buf_unACK={}, bbs_connection=None, cli_type='',
                         dest_alias='', via_call='')
        self.__dict__.update(kw)


class LocalSession(Conn):
    def is_local_link(self):
        return True


def link(a, b):
    a.LINK_Connection, b.LINK_Connection = b, a


def handler(conns, l4=(), digis=(), conv=(), engine=None):
    port = SimpleNamespace(connections={c.uid: c for c in conns}, digi_rows=lambda: list(digis))
    loconv = SimpleNamespace(user_rows=lambda: list(conv))
    return SimpleNamespace(port_manager=SimpleNamespace(ax25_ports={0: port}),
                           connection_manager=SimpleNamespace(l4_sessions={c.uid: c for c in l4}),
                           get_routing_engine=lambda: engine, get_loConverse=lambda: loconv)


def in_thread(fnc, *args, **kw):
    """ Runs fnc in a worker thread (the CLI runs in the port thread, never in the Tk main thread) """
    import threading
    out = []
    th = threading.Thread(target=lambda: out.append(fnc(*args, **kw)))
    th.start()
    th.join(5)
    return out[0]


class TestCollect(unittest.TestCase):
    def test_pairs_and_targets(self):
        user = Conn('MD1ABC')
        down = Conn('MD1JKL', port=1, incoming=False, state=2)
        link(user, down)
        node = Conn('MD1DEF')
        circ = Conn('MD9XYZ', uid='NR-1', incoming=False, dest_alias='DBX')
        link(node, circ)
        loc_user = Conn('MD1KLM', cli='NODE')
        up_side = LocalSession('MD2BOX', uid='LL-1', incoming=False)
        target = LocalSession('MD1KLM', uid='LL-2', incoming=True, cli='BOX')
        link(loc_user, up_side)
        term = Conn('MD5OUT', incoming=False)
        fwd = Conn('MD3BBS', incoming=False, bbs_connection=object())
        rows = C.collect(handler([user, down, node, loc_user, term, fwd], l4=[circ, up_side, target]),
                         own_conn=user, telnet_ips={}, aliases={'MD2BOX': 'BBS'})
        got = {r['up']: (r['target'], r['state'], r.get('sysop_only', False), r['own']) for r in rows}
        self.assertEqual(got['MD1ABC'], ('1 MD1JKL', 'setup', False, True))
        self.assertEqual(got['MD1DEF'], ('Circuit(DBX:MD9XYZ)', 'con', False, False))
        self.assertEqual(got['MD1KLM'], ('Local(BBS:MD2BOX)', 'con', False, False))
        outs = [r for r in rows if r['state'] == 'out']
        self.assertEqual(sorted((r['target'], r['sysop_only']) for r in outs),
                         [('MD3BBS', True), ('MD5OUT', False)])
        # TNN A U3: outgoing - Src is our call, Dst the station called (was Src = Dst = own call)
        self.assertEqual(sorted(r['dst'] for r in outs), ['MD3BBS', 'MD5OUT'])
        self.assertTrue(all(r['up'] != r['dst'] for r in outs))
        self.assertEqual(len(rows), 5)          # halves of pairs and local hops left out

    def test_cli_target_and_states(self):
        rows = C.collect(handler([Conn('MD1AAA', cli='BOX'), Conn('MD1BBB', cli='NO-CLI', state=6)]),
                         telnet_ips={}, aliases={})
        got = {r['up']: (r['target'], r['st']) for r in rows}
        self.assertEqual(got, {'MD1AAA': ('BBS', 'IXF'), 'MD1BBB': ('Term', 'REJ')})

    def test_axip_and_telnet_address(self):
        rows = C.collect(handler([Conn('MD1AXP', axip_add=('192.0.2.5', 10093)), Conn('MD1TEL')]),
                         telnet_ips={'MD1TEL': '192.0.2.9'}, aliases={})
        got = {r['up']: (r['kind'], r.get('host')) for r in rows}
        self.assertEqual(got, {'MD1AXP': ('l2', '192.0.2.5:10093'), 'MD1TEL': ('host', '192.0.2.9')})

    def test_digis_and_converse_channel(self):
        conv_user = Conn('MD1CNV', cli='CONV')
        digi = dict(src='MD5AAA', dst='MD5BBB', port=0, st='IXF', rx_bytes=5, tx_bytes=6, time=30)
        rows = C.collect(handler([conv_user], digis=[digi],
                                 conv=[dict(call='MD1CNV', channel=5, conn=conv_user, since=0, via='local')]),
                         telnet_ips={}, aliases={})
        got = {r['up']: (r['target'], r.get('digi', False)) for r in rows}
        self.assertEqual(got, {'MD1CNV': ('Conv 5', False), 'MD5AAA': ('MD5BBB', True)})
        from cli import cli_user_list as U
        self.assertEqual(len(U.user_list(rows, ())), 2)                   # digi not in the short form
        self.assertTrue(any('MD5AAA' in line for line in U.user_list(rows, ('L',))))

    def test_gui_fields(self):
        # extra fields for the GUI system schema (DEV-GUI, GUI>CLI-3); USER ignores them
        user = Conn('MD1ABC', via_calls=['MD1DIG'])
        down = Conn('MD1JKL', port=1, incoming=False)
        link(user, down)
        axip = Conn('MD1AXP', port=2, own_port=SimpleNamespace(port_id=2, port_typ='AXIP'))
        circ = Conn('MD9XYZ', uid='NR-1', incoming=True)
        loc = LocalSession('MD2BOX', uid='LL-1', incoming=False)
        loc_user = Conn('MD1KLM')
        link(loc_user, loc)
        term = Conn('MD5OUT', incoming=False)
        fwd = Conn('MD3BBS', incoming=False, bbs_connection=object())
        digi = dict(src='MD5AAA', dst='MD5BBB', port=0, st='IXF')
        rows = C.collect(handler([user, down, axip, loc_user, term, fwd], l4=[circ, loc], digis=[digi]),
                         telnet_ips={'MD1TEL': '192.0.2.9'}, aliases={})
        rows += C.collect(handler([Conn('MD1TEL')]), telnet_ips={'MD1TEL': '192.0.2.9'}, aliases={})
        got = {r['up']: (r['uid'], r['digis'], r['path'], r['bbs']) for r in rows}
        self.assertEqual(got['MD1ABC'], ('AX-MD1ABC', ['MD1DIG'], ['port:0', 'port:1'], False))
        self.assertEqual(got['MD1AXP'][2], ['port:2', 'axip'])
        self.assertEqual(got['MD9XYZ'][2], ['netrom'])
        self.assertEqual(got['MD5AAA'][2], ['port:0', 'digi'])
        self.assertEqual(got['MD1TEL'][2], ['telnet'])
        self.assertEqual(got['MD1KLM'][2], ['port:0', 'local'])
        by_uid = {r['uid']: r for r in rows}
        self.assertEqual(by_uid['AX-MD5OUT']['path'], ['port:0', 'host'])
        self.assertTrue(by_uid['AX-MD3BBS']['bbs'])

    def test_netrom_user_rows(self):
        # engine.user_rows() (DEV-NetRom): state, window, counters and RTT of L4 circuits
        incoming = Conn('MD1ABC', uid='NR-1', incoming=True)
        user = Conn('MD1DEF')
        out = Conn('MD9XYZ', uid='NR-2', incoming=False, dest_alias='DBX')
        link(user, out)
        rows_l4 = [dict(session=incoming, kind='l4', node='NOD:MD1NOD', user='MD1ABC', st='CON', win=4, rx=0,
                        tx=2, rtt=1.5, time=60, chain=(), hidden=False),
                   dict(session=out, kind='l4', node='DBX:MD9XYZ', user='MD1DEF', st='SET', win=4, rx=0,
                        tx=0, rtt=0.0, time=1, chain=(), hidden=False)]
        engine = SimpleNamespace(user_rows=lambda timeout=0.2: rows_l4, local_stations=lambda: [])
        rows = in_thread(C.collect, handler([user], l4=[incoming, out], engine=engine), telnet_ips={})
        got = {r['up']: r for r in rows}
        self.assertEqual([got['MD1ABC'][k] for k in ('st', 'win', 'rx', 'tx', 'rtt', 'via')],
                         ['CON', 4, 0, 2, 1.5, 'NOD:MD1NOD'])
        self.assertEqual(got['MD1DEF']['state'], 'setup')

    def test_netrom_user_rows_timeout(self):
        # KOORDINATION>CLI-43/44, NETROM>CLI-12: user_rows(timeout) waits at most timeout for db.lock;
        # the Tk main thread never waits (0), a port thread 0.2 s or l4_timeout; None = lock busy
        import threading
        calls = []
        incoming = Conn('MD1ABC', uid='NR-1', incoming=True)
        rows_l4 = [dict(session=incoming, kind='l4', node='NOD:MD1NOD', user='MD1ABC', st='CON', win=4, rx=0,
                        tx=2, rtt=1.5, time=60, chain=(), hidden=False)]
        engine = SimpleNamespace(user_rows=lambda timeout: calls.append(timeout) or rows_l4,
                                 local_stations=lambda: [])
        h = handler([], l4=[incoming], engine=engine)
        self.assertIs(threading.current_thread(), threading.main_thread())
        rows = C.collect(h, telnet_ips={}, l4_timeout=5)
        self.assertEqual(calls, [0])                                        # main thread: no waiting
        self.assertEqual([(r['up'], r['win']) for r in rows], [('MD1ABC', 4)])
        rows = in_thread(C.collect, h, telnet_ips={})
        self.assertEqual(calls, [0, 0.2])
        self.assertEqual([(r['up'], r['win']) for r in rows], [('MD1ABC', 4)])
        in_thread(C.collect, h, telnet_ips={}, l4_timeout=0)
        self.assertEqual(calls, [0, 0.2, 0])
        engine.user_rows = lambda timeout: None                             # db.lock stayed busy
        rows = in_thread(C.collect, h, telnet_ips={})
        self.assertEqual([(r['up'], r['st'], r['win']) for r in rows], [('MD1ABC', 'CON', None)])

    def test_netrom_user_rows_broken(self):
        def boom(timeout=0.2):
            raise RuntimeError('changed interface')
        incoming = Conn('MD1ABC', uid='NR-1', incoming=True)
        engine = SimpleNamespace(user_rows=boom, local_stations=lambda: [])
        rows = C.collect(handler([], l4=[incoming], engine=engine), telnet_ips={})
        self.assertEqual([(r['up'], r['st'], r['win']) for r in rows], [('MD1ABC', 'CON', None)])

    def test_broken_sources(self):
        self.assertEqual(C.collect(SimpleNamespace()), [])


class FakeDB:
    """ Contract of USER_DB.public_info / sysop_info / search (DEV-UserDB R1, 796ffbfc) """
    PUBLIC = {'MD1ABC': dict(call='MD1ABC', name='Max', qth='Musterstadt', loc='JO40AB', typ='USER',
                             distance=12.0)}
    SYSOP = dict(entry='MD1ABC', email='max@example.org', info='secret', rights_level='admin', connects=7,
                 last_conn='2026-12-19 20:14', blocked=True, axip='192.0.2.1:10093')

    def __init__(self):
        self.db = {'MD1ABC': 1, 'MD1ABD': 1, 'MD2XYZ': 1}

    def public_info(self, call, hide_private=False):      # N206 (R74): no private entry in this fake
        info = self.PUBLIC.get(str(call).upper().split('-')[0])
        return dict(info, call=str(call).upper()) if info else None

    def sysop_info(self, call):
        info = self.public_info(call)
        return dict(info, **self.SYSOP) if info else None

    def search(self, prefix, limit=20, hide_private=False):
        calls = sorted(c for c in self.db if c.startswith(prefix.upper().rstrip('*')))
        return calls[:limit], len(calls)


class TestCommands(unittest.TestCase):
    def _cli(self, typ='NODE', sysop=False):
        cli_obj, sent = make_cli(typ, sysop=sysop)
        cli_obj._user_db_cmds._user_db = FakeDB()
        return cli_obj

    def _call(self, cli_obj, name, *params):
        cli_obj.set_parameter([p.encode() for p in params])
        return cli_obj._command_set[name][1]()

    def test_u_is_user(self):
        cli_obj = self._cli()
        from cli.cli_help.registry import resolve_cmd
        self.assertEqual(resolve_cmd('U', list(cli_obj._command_set), lambda c: cli_obj._command_set[c][0]),
                         ['USER'])

    def test_user_lists_connections(self):
        cli_obj = self._cli()
        out = self._call(cli_obj, 'USER')
        self.assertIn('MD1NODE', out)
        self.assertIn('0 users', out)

    def test_user_call_adds_db_line_without_secrets(self):
        out = self._call(self._cli(), 'USER', 'MD1ABC')
        self.assertIn('MD1ABC  Max  Musterstadt  JO40AB 12km', out)
        self.assertNotIn('example.org', out)
        self.assertIsNone(re.search(r'\d+\.\d+\.\d+\.\d+', out))

    def test_udb(self):
        cli_obj = self._cli()
        self.assertIn('3 calls', self._call(cli_obj, 'UDB'))
        out = self._call(cli_obj, 'UDB', 'MD1ABC')
        self.assertIn('Typ USER', out)
        for secret in ('example.org', 'secret', '192.0.2.1'):
            self.assertNotIn(secret, out)
        out = self._call(cli_obj, 'UDB', 'MD1*')
        self.assertIn('MD1*: 2 calls', out)
        self.assertIn('MD1ABC MD1ABD', out)
        self.assertNotIn('MD2XYZ', out)

    def test_sysop_line(self):
        # sysop_info for the sysop: one more line; AXIP and the info text never (readable over radio)
        for cmd in ('USER', 'UDB'):
            out = self._call(self._cli(sysop=True), cmd, 'MD1ABC')
            self.assertIn('BLOCKED  Rights admin  Conn 7  Last 2026-12-19 20:14\r        Mail max@example.org', out)
            for secret in ('192.0.2.1', '10093', 'secret'):
                self.assertNotIn(secret, out)
            self.assertNotIn('Rights', self._call(self._cli(sysop=False), cmd, 'MD1ABC'))

    def test_unknown_call(self):
        self.assertNotIn('Max', self._call(self._cli(), 'UDB', 'MD9ZZZ'))

    def test_box_short_only(self):
        out = self._call(self._cli('BOX'), 'USER', '+')
        self.assertNotIn('L2 Po', out)


@unittest.skipUnless(os.path.exists(os.path.join(os.path.dirname(__file__), 'userdb_fixtures.py')),
                     'needs DEV-UserDB R1 (796ffbfc)')
class TestGoldenUserDB(unittest.TestCase):
    """ USER/UDB with the real User-DB and the invented entries of DEV-UserDB (tests/userdb_fixtures.py) """
    def setUp(self):
        import tempfile
        from unittest.mock import patch
        from userdb_fixtures import write_userdb_fixture, OWN_LOCATOR
        self._old = os.getcwd()
        self._tmp = tempfile.TemporaryDirectory()
        os.chdir(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)
        self.addCleanup(os.chdir, self._old)
        os.makedirs('data', exist_ok=True)
        write_userdb_fixture()
        patcher = patch('UserDB.UserDBmain.POPT_CFG.get_guiCFG_locator', return_value=OWN_LOCATOR)
        patcher.start()
        self.addCleanup(patcher.stop)
        from UserDB.UserDBmain import UserDB
        self.db = UserDB()

    def _out(self, sysop, *params):
        cli_obj, _sent = make_cli('NODE', sysop=sysop)
        cli_obj._user_db_cmds._user_db = self.db
        cli_obj.set_parameter([p.encode() for p in params])
        return cli_obj._command_set['UDB'][1]()

    def test_public_never_secrets(self):
        from userdb_fixtures import USERDB_FIXTURE, SECRETS
        for call in USERDB_FIXTURE:
            out = self._out(False, call)
            for secret in SECRETS:
                self.assertNotIn(secret, out, call)
        self.assertIn('MD1ABC  Max  Musterstadt  JO40AB', self._out(False, 'MD1ABC'))
        self.assertIn('Anna', self._out(False, 'MD2XYZ-3'))

    def test_sysop_sees_more_but_no_axip(self):
        out = self._out(True, 'MD1ABC')
        self.assertIn('Rights admin', out)
        self.assertIn('Mail md1abc@example.org', out)
        for secret in ('192.0.2.17', 'secret-pw', 'auth-secret', 'hash$abc', 'sysop-note'):
            self.assertNotIn(secret, out)
        self.assertIn('BLOCKED', self._out(True, 'MD5SYS'))

    def test_search(self):
        self.assertIn('MD1*: 2 calls', self._out(False, 'MD1*'))


if __name__ == '__main__':
    unittest.main()
