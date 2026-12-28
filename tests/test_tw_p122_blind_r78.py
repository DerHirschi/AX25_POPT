"""
    DEV-Testwache R78 (KOORDINATION>TESTWACHE-108): PRIO 122 (user DB sync over AX.25) blind, before the build,
    only from doc/protokolle/bbs_netx.md 2.5 / 3.7 / 10 and userdb_sync.md (+ its test interface
    tests/uds1_hub_link.py). Red until built: behind POPT_FUNK_TW_P122_OPEN.

    UdbGetPorts (3.7, N9): UDB GET only over Telnet and AXIP; KISS, other radio ports, a NET/ROM circuit (also
        over an AXIP neighbour) and a local link of unknown origin refused with "UDB GET: only over Telnet or AXIP".
        Assumption (blind): the check comes before the file is built (ft_udb.fetch is replaced by a marker).
    FieldA (2.5, N7, 6.1): the receiver takes A only in the record of the sender itself with hops 0, host name
        with port 1-65535, never a private/loopback/CGNAT/IPv6 literal; stored under a key leaks.ADDR_KEY matches;
        never passed on (not in its offers, not in a full answer, not in the UDB GET file).
    Not blind-testable without a named interface (see the report): the sender opt-in udb_publish_axip, G by
        rule I, WP lines out (3.8), rank of mail parts (3.7) - proposed: a test interface as
        userdb_sync_testschnittstelle.md.
    Calls MD<n>xxx; addresses RFC 5737 / RFC 1918 / example.net names; ports 10093+n.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg_tmpdir import TmpDataDirMixin
import UserDB.UserDBmain, userdb_boot  # noqa: F401,E401  the USER_DB singleton loads here, not in a temp dir
from UserDB.sync import uds1, udb_file
from uds1_hub_link import Clock, Station, wire

OPEN = bool(os.environ.get('POPT_FUNK_TW_P122_OPEN'))
WHY = 'TW-P122 (DEV-UserDB, PRIO 122 in the build): blind tests, red until built; POPT_FUNK_TW_P122_OPEN=1 runs them'
REFUSED = 'UDB GET: only over Telnet or AXIP'
HOST = 'bbs.example.net:10093'


# ---------------------------------------------------------------------------------------------------- UDB GET
class _Port(SimpleNamespace):
    pass


@unittest.skipUnless(OPEN, WHY)
class UdbGetPorts(unittest.TestCase):
    """ 3.7 / N9 / 10: the CLI refuses UDB GET on every port type but Telnet and AXIP """

    def cmd(self, conn):
        from cli.cli_commands.cli_cmd_userDB import CliCmdUserDB
        from cfg.constant import CLI_TYP_BOX
        for name, value in (('my_call_str', 'MD1BOX'), ('to_call_str', 'MD2ABC')):
            if not hasattr(conn, name):
                setattr(conn, name, value)
        main = mock.MagicMock()
        main.cli_name = CLI_TYP_BOX
        main.connection = conn
        main.call_unproven.return_value = False
        main.sysop_right.return_value = True
        main.stat_identifier = SimpleNamespace(didadit=False)
        main._own_port = getattr(conn, 'own_port', None)
        return CliCmdUserDB(main)

    def run_get(self, conn):
        c = self.cmd(conn)
        with mock.patch.object(type(c), '_udb_get_enabled', return_value=True), \
                mock.patch('ax25.ax25_ft.ft_udb.fetch', return_value='BUILT'):
            return c._udb_file_cmd('GET', [])

    @staticmethod
    def ax25(port_typ, port_id=1):
        return SimpleNamespace(own_port=_Port(port_typ=port_typ, port_id=port_id), is_link=False,
                               to_call_str='MD2ABC', uid='MD2ABC:MD1BOX')

    def test_telnet_and_axip_allowed(self):
        for typ in ('TELNET', 'AXIP'):
            self.assertEqual(self.run_get(self.ax25(typ)), 'BUILT', typ)

    def test_radio_ports_refused(self):
        for typ in ('KISSSER', 'KISSTCP', '6PACK', 'AGWPE', 'MESHTASTIC'):
            out = self.run_get(self.ax25(typ))
            self.assertIn(REFUSED, out, typ)

    def netrom(self, neighbour_typ):
        from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPort
        s = NetRomL4Session.__new__(NetRomL4Session)
        s.port_id = 4
        s._popt_handler = mock.MagicMock()
        s._popt_handler.get_all_ports.return_value = {4: _Port(port_typ=neighbour_typ, port_id=4)}
        s.own_port = _DummyPort(s)
        s.is_link = False
        return s

    def test_netrom_circuit_refused_also_over_axip_neighbour(self):
        for typ in ('KISSSER', 'AXIP'):
            self.assertIn(REFUSED, self.run_get(self.netrom(typ)), f'NET/ROM over {typ} counts as AX.25')

    def test_local_link_of_unknown_origin_refused(self):
        from ax25.ax25_netrom.local_link import LocalLinkSession
        from ax25.ax25_netrom.l4_session import _DummyPort
        s = LocalLinkSession.__new__(LocalLinkSession)
        s.port_id = -1
        s._popt_handler = mock.MagicMock()
        s.own_port = _DummyPort(s)
        s.local_chain = ()
        s.is_link = False
        self.assertIn(REFUSED, self.run_get(s), 'a local link whose first connection is unknown')

    def test_unknown_port_type_refused(self):
        self.assertIn(REFUSED, self.run_get(SimpleNamespace(own_port=_Port(port_id=1), is_link=False)))


# ---------------------------------------------------------------------------------------------------- field A
def _with_a(data: bytes, field: str) -> bytes:
    """ the DATA message of the sender with one more part in the record lines: field = '<meta>\\tA<value>' put
        after the first record line of the call named in field (CALL|...); unsigned (partners without key) """
    call, extra = field.split('|', 1)
    msg = uds1.decode(data)
    if msg.kind not in uds1.RECORD_KINDS:
        return data
    params = {k: v for k, v in msg.params.items() if k not in ('s', 'z', 'n')}
    raw = uds1.encode(msg.kind, msg.sender, msg.base_ts, params, msg.records, compress=False)
    head, _, body = raw.partition(b'\n')
    lines = body.decode('utf-8').split('\n')
    for i, line in enumerate(lines):
        if line.split('\t', 1)[0] == call:
            lines[i] = line + '\t' + extra
            break
    else:
        lines.insert(0, f'{call}\t@0W\tNTW\t{extra}')
    return head + b'\n' + '\n'.join(lines).encode('utf-8')


def _values(obj) -> list:
    out = []
    for k, v in (vars(obj).items() if hasattr(obj, '__dict__') else ()):
        out.append((k, v))
    return out


@unittest.skipUnless(OPEN, WHY)
class FieldA(TmpDataDirMixin, unittest.TestCase):
    """ 2.5 A: receiver binding rules, never relayed """

    def setUp(self):
        super().setUp()
        self.clock = Clock()
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.a = Station(tmp, 'a', 'MD1AAA', self.clock)
        self.b = Station(tmp, 'b', 'MD2BBB', self.clock)
        self.c = Station(tmp, 'c', 'MD3CCC', self.clock)
        self.a.add_partner('MD2BBB')
        self.b.add_partner('MD1AAA')
        self.a.add_partner('MD3CCC')
        self.c.add_partner('MD1AAA')
        self.put(self.b, 'MD2BBB', Name='Bob')
        self.put(self.b, 'MD4DDD', Name='Dora')

    def put(self, st, call, **fields):
        st.db.update(call, fields, 'U', ts=int(self.clock()) - 100, create=True)

    def receive(self, extra):
        """ b offers to a, the offer carries extra; a applies everything; the entries of a """
        wire(self.a, self.b, mangle=lambda src, i, data: _with_a(data, extra) if src is self.b else data)
        self.clock.t += 5
        self.assertEqual(self.b.offer('MD1AAA'), '')
        revs = self.a.previews()
        self.assertTrue(revs, 'the offer arrived as a preview')
        for rev in revs:
            self.a.apply(rev['id'])
        return {call: self.a.db.get_entry(call, add_new=False) for call in ('MD2BBB', 'MD4DDD')}

    def holder(self, entries, needle):
        """ (call, key) of every stored value holding needle """
        return [(call, k) for call, ent in entries.items() if ent is not None
                for k, v in _values(ent) if isinstance(v, str) and needle in v]

    def test_own_record_hops0_name_with_port_taken_under_addr_key(self):
        from core.ui_port.leaks import ADDR_KEY
        held = self.holder(self.receive(f'MD2BBB|@0W\tA{HOST}'), 'bbs.example.net')
        self.assertTrue(held, 'A of the sender itself, hops 0: stored ("reported")')
        for _call, key in held:
            self.assertTrue(ADDR_KEY.search(key), f'stored under {key!r}: leaks.ADDR_KEY must match it')

    def test_record_of_another_call_dropped(self):
        held = self.holder(self.receive(f'MD4DDD|@0W\tA{HOST}'), 'bbs.example.net')
        self.assertEqual(held, [], 'A in the record of another call: dropped')

    def test_relayed_hops_or_origin_dropped(self):
        held = self.holder(self.receive(f'MD2BBB|@0W^1/MD5EEE\tA{HOST}'), 'bbs.example.net')
        self.assertEqual(held, [], 'A with hops > 0 / another origin: dropped')

    def test_bad_addresses_refused(self):
        for value in ('10.0.0.5:10093', '127.0.0.1:10093', '100.64.0.1:10093', '169.254.1.1:10093',
                      '224.0.0.1:10093', '[2001:db8::1]:10093', 'bbs.example.net', 'bbs.example.net:0',
                      'bbs.example.net:70000'):
            with self.subTest(value=value):
                self.tearDown_stations()
                held = self.holder(self.receive(f'MD2BBB|@0W\tA{value}'), value.split(':')[0].strip('['))
                self.assertEqual(held, [], f'{value}: refused')

    def tearDown_stations(self):
        self.setUp_fresh()

    def setUp_fresh(self):
        tmp = self.tmp_data_dir if hasattr(self, 'tmp_data_dir') else os.getcwd()
        self.clock.t += 3600
        n = int(self.clock.t)
        self.a = Station(tmp, f'a{n}', 'MD1AAA', self.clock)
        self.b = Station(tmp, f'b{n}', 'MD2BBB', self.clock)
        self.a.add_partner('MD2BBB')
        self.b.add_partner('MD1AAA')
        self.put(self.b, 'MD2BBB', Name='Bob')
        self.put(self.b, 'MD4DDD', Name='Dora')

    def test_never_relayed(self):
        self.receive(f'MD2BBB|@0W\tA{HOST}')
        wire(self.a, self.c)
        self.clock.t += 5
        self.assertEqual(self.a.offer('MD3CCC'), '')
        self.clock.t += 5
        self.c.fetch('MD1AAA', full=True)
        sent = [m for m in self.a.out if m]
        self.assertTrue(sent)
        for data in sent:
            try:
                msg = uds1.decode(data)
            except uds1.UDSError:
                continue
            for rec in msg.records:
                for f in rec.fields:
                    self.assertNotIn('example.net', f.value, f'A of {rec.call} passed on in {msg.kind}')
        for rev in self.c.previews():
            for item in self.c.preview_items(rev['id']):
                self.assertNotIn('example.net', str(getattr(item, 'value', '')))

    def test_not_in_udb_get_file(self):
        self.receive(f'MD2BBB|@0W\tA{HOST}')
        built = udb_file.build_file(self.a.db, 'MD1AAA', self.clock())
        blobs = [x for x in (built if isinstance(built, (tuple, list)) else (built,)) if isinstance(x, bytes)]
        self.assertTrue(blobs, 'the UDB GET file')
        for data in blobs:
            msg = udb_file.read_file(data, 'MD1AAA')
            for rec in msg.records:
                for f in rec.fields:
                    self.assertNotIn('example.net', f.value, 'A never in the UDB GET file')


if __name__ == '__main__':
    unittest.main()
