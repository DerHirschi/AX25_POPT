"""
S2 order 3 (KOORDINATION>CORE-61, GUI-2>KOORDINATION-112/113): connect dialog, Priv login and the port group
monitor stream through the facade (core/ui_port/conn_port.py, core/ui_port/dualport.py).
Fake core, no Tk; the dual port frames go through the real AX.25 codec. Inventions only (MD<n>xxx, RFC 5737).
"""
import datetime
import threading
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port import COMMANDS, QUERIES, CommandRefused, LocalClient, NetSession, QueryRefused
from core.ui_port import dualport
from core.ui_port.dualport import SeqRing, compact_side, decode_side
from core.ui_port.plain import thaw
from device_fakes import ui_frame_bytes
from test_ui_port_s2_facade import Conn, Rec, fake_core

NEW_QUERIES = {'free_ssids', 'mh_axip', 'chan_priv', 'port_groups', 'dualport_monitor'}
NEW_COMMANDS = {'userdb.set_axip', 'chan.connect', 'chan.priv_login', 'portgroup.monitor_clear'}


class Base(unittest.TestCase):
    def setUp(self):
        self.core = fake_core({3: Conn(3)})
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()     # queries run inline (tasker thread)
        self.client = LocalClient(self.core, role='operator')
        self.admin = LocalClient(self.core)
        self.rec = Rec()
        self.client.subscribe(self.rec, kinds={'job_done'})
        self.admin.subscribe(self.rec, kinds={'job_done'})

    def run_job(self, client, name, /, **args):
        client.call(name, **args)
        self.core.ui_jobs.run_fast()
        return [f for k, f in self.rec.got if k == 'job_done'][-1]


class TestRegistered(unittest.TestCase):
    def test_all_there_and_local_only(self):
        """ addresses, passwords, connects: from the network only when Security says so (S3) """
        self.assertLessEqual(NEW_QUERIES, set(QUERIES))
        self.assertLessEqual(NEW_COMMANDS, set(COMMANDS))
        for name in NEW_QUERIES:
            self.assertTrue(QUERIES[name].local_only, name)
        for name in NEW_COMMANDS:       # PRIO 108 c: chan.connect from the net (below admin: net_chan)
            self.assertEqual(COMMANDS[name].local_only, name != 'chan.connect', name)
        self.assertEqual((QUERIES['chan_priv'].role, COMMANDS['chan.priv_login'].role), ('admin', 'admin'))
        self.assertEqual(COMMANDS['chan.connect'].role, 'operator')

    def test_net_admin_gets_none_of_them(self):
        core = fake_core({3: Conn(3)})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        net = NetSession(core, 'operator')
        for name in NEW_COMMANDS - {'chan.connect'}:     # PRIO 108 c: tests/test_net_chan_prio108.TestConnect
            with self.subTest(name), self.assertRaises(CommandRefused):
                net.call(name)
        for name in NEW_QUERIES:
            with self.subTest(name), self.assertRaises(QueryRefused):
                net.query(name)


class TestPortsSnapshot(Base):
    def test_virtual_field(self):
        ports = self.core.port_manager.ax25_ports
        ports[2] = SimpleNamespace(portname='TELNET', port_typ='TELNET', device_is_running=True, is_virtual_port=True)
        ports[4] = SimpleNamespace(portname='X', port_typ='KISSTCP', device_is_running=False,
                                   is_virtual_port=mock.Mock())         # only a real True counts
        self.core.ui_snapshots.refresh()
        got = self.client.query('ports')
        self.assertEqual({p: row['virtual'] for p, row in got.items()}, {1: False, 2: True, 4: False})


class TestConnectDialog(Base):
    def setUp(self):
        super().setUp()
        self.cm = self.core.connection_manager = mock.Mock()
        self.core.get_MH = mock.Mock()

    def test_free_ssids(self):
        self.cm.get_free_ssid_s_fm_call.return_value = [0, 2, 15]
        self.assertEqual(self.client.query('free_ssids', call='MD1XYZ'), [0, 2, 15])
        self.cm.get_free_ssid_s_fm_call.assert_called_once_with('MD1XYZ')

    def test_mh_axip(self):
        self.core.get_MH.get_AXIP_fm_DB_MH.return_value = ('192.0.2.7', 10093)
        self.assertEqual(self.client.query('mh_axip', call='MD2ABC'), ['192.0.2.7', 10093])
        self.core.get_MH.get_AXIP_fm_DB_MH.return_value = ('', 0)
        self.assertEqual(self.client.query('mh_axip', call='MD3ABC'), ['', 0])

    def test_userdb_set_axip(self):
        with mock.patch('UserDB.UserDBmain.USER_DB') as db:
            db.set_AXIP.return_value = True
            done = self.run_job(self.client, 'userdb.set_axip', call='MD2ABC', host='192.0.2.7', port=10093)
            self.assertTrue(done['ok'], done)
            db.set_AXIP.assert_called_once_with('MD2ABC', ('192.0.2.7', 10093))
            db.set_AXIP.return_value = False
            done = self.run_job(self.client, 'userdb.set_axip', call='MD9ABC', host='192.0.2.7', port=10093)
            self.assertEqual((done['ok'], done['error']), (False, 'MD9ABC: no UserDB entry'))
            for port in (-1, 70000):
                self.assertFalse(self.run_job(self.client, 'userdb.set_axip', call='MD2ABC', host='192.0.2.7',
                                              port=port)['ok'])
            self.assertEqual(db.set_AXIP.call_count, 2)
        with self.assertRaises(CommandRefused):
            self.client.call('userdb.set_axip', call='MD2ABC', host='192.0.2.7', port='10093')

    def test_connect_ok(self):
        self.cm.new_outgoing_connection.return_value = (object(), '\r*** Link Setup to MD2ABC > Port 1\r')
        done = self.run_job(self.client, 'chan.connect', ch_id=4, dest_call='MD2ABC', own_call='MD1XYZ-2',
                            via=['MD5ABC'], port_id=1, axip_host='192.0.2.7', axip_port=10093)
        self.assertTrue(done['ok'], done)
        self.cm.new_outgoing_connection.assert_called_once_with(
            dest_call='MD2ABC', own_call='MD1XYZ-2', via_calls=['MD5ABC'], port_id=1, axip_add=('192.0.2.7', 10093),
            exclusive=True, link_conn=None, channel=4)

    def test_connect_defaults(self):
        self.cm.new_outgoing_connection.return_value = (object(), '')
        self.run_job(self.client, 'chan.connect', ch_id=1, dest_call='MD2ABC', own_call='MD1XYZ', port_id=0)
        kw = self.cm.new_outgoing_connection.call_args.kwargs
        self.assertEqual((kw['via_calls'], kw['axip_add']), ([], ('', 0)))

    def test_connect_refused_carries_the_text(self):
        self.cm.new_outgoing_connection.return_value = (False, '\r*** Busy. No free SSID available.\r')
        done = self.run_job(self.client, 'chan.connect', ch_id=4, dest_call='MD2ABC', own_call='MD1XYZ', port_id=1)
        self.assertEqual((done['ok'], done['error']), (False, '*** Busy. No free SSID available.'))

    def test_connect_bad_input(self):
        for args in ({'ch_id': 0}, {'via': ['MD5ABC', '']}, {'via': ['MD5ABC'] * 9}, {'via': [5]}):
            full = dict(ch_id=4, dest_call='MD2ABC', own_call='MD1XYZ', port_id=1)
            full.update(args)
            with self.subTest(args):
                try:
                    done = self.run_job(self.client, 'chan.connect', **full)
                except CommandRefused:
                    continue
                self.assertFalse(done['ok'])
        self.cm.new_outgoing_connection.assert_not_called()

    def test_viewer_may_not_connect(self):
        with self.assertRaises(CommandRefused):
            LocalClient(self.core, role='viewer').call('chan.connect', ch_id=4, dest_call='MD2ABC',
                                                       own_call='MD1XYZ', port_id=1)


class TestPriv(Base):
    def setUp(self):
        super().setUp()
        conn = self.core.conns[3]
        conn.user_db_ent = SimpleNamespace(sys_pw='geheim-erfunden', sys_pw_parm=[3, 40, 'PRIV'])
        conn.cli = mock.Mock()
        self.conn = conn

    def test_read(self):
        self.assertEqual(self.admin.query('chan_priv', ch_id=3),
                         {'to_call': 'MD2ABC', 'sys_pw': 'geheim-erfunden', 'attempts': 3, 'fill': 40,
                          'login_cmd': 'PRIV'})
        self.assertIsNone(self.admin.query('chan_priv', ch_id=5))
        self.conn.user_db_ent = False
        self.assertIsNone(self.admin.query('chan_priv', ch_id=3))

    def test_read_fills_short_parm(self):
        self.conn.user_db_ent.sys_pw_parm = [7]
        got = self.admin.query('chan_priv', ch_id=3)
        self.assertEqual((got['attempts'], got['fill'], got['login_cmd']), (7, 80, 'SYS'))

    def test_operator_may_not(self):
        with self.assertRaises(QueryRefused):
            self.client.query('chan_priv', ch_id=3)
        with self.assertRaises(CommandRefused):
            self.client.call('chan.priv_login', ch_id=3, sys_pw='x', attempts=5, fill=80, login_cmd='SYS')

    def test_store_then_login(self):
        order = []
        ent = self.conn.user_db_ent
        self.conn.cli.start_baycom_login.side_effect = lambda: order.append(('login', ent.sys_pw))
        done = self.run_job(self.admin, 'chan.priv_login', ch_id=3, sys_pw='neu-erfunden', attempts=5, fill=80,
                            login_cmd='SYS')
        self.assertTrue(done['ok'], done)
        self.assertEqual((ent.sys_pw, ent.sys_pw_parm), ('neu-erfunden', [5, 80, 'SYS']))
        self.assertEqual(order, [('login', 'neu-erfunden')])

    def test_no_password_no_login(self):
        self.run_job(self.admin, 'chan.priv_login', ch_id=3, sys_pw='', attempts=5, fill=80, login_cmd='SYS')
        self.conn.cli.start_baycom_login.assert_not_called()
        self.assertEqual(self.conn.user_db_ent.sys_pw, '')

    def test_no_connection_or_bad_values(self):
        done = self.run_job(self.admin, 'chan.priv_login', ch_id=5, sys_pw='x', attempts=5, fill=80, login_cmd='S')
        self.assertFalse(done['ok'])
        self.assertIn('no connection', done['error'])
        done = self.run_job(self.admin, 'chan.priv_login', ch_id=3, sys_pw='x', attempts=0, fill=80, login_cmd='S')
        self.assertFalse(done['ok'])
        self.assertEqual(self.conn.user_db_ent.sys_pw, 'geheim-erfunden')     # nothing stored
        self.conn.cli.start_baycom_login.assert_not_called()


class TestSeqRing(unittest.TestCase):
    def test_read_since(self):
        ring = SeqRing(maxlen=5)
        self.assertEqual(ring.read(0), {'seq': 0, 'entries': [], 'dropped': 0, 'more': False})
        ring.extend('abc')
        got = ring.read(0)
        self.assertEqual(got, {'seq': 3, 'entries': ['a', 'b', 'c'], 'dropped': 0, 'more': False})
        self.assertEqual(ring.read(got['seq']), {'seq': 3, 'entries': [], 'dropped': 0, 'more': False})
        ring.extend('defgh')                                     # 8 entries, 5 kept: d..h (4..8)
        self.assertEqual(ring.read(3), {'seq': 8, 'entries': list('defgh'), 'dropped': 0, 'more': False})
        self.assertEqual(ring.read(1), {'seq': 8, 'entries': list('defgh'), 'dropped': 2, 'more': False})

    def test_limit_and_more(self):
        ring = SeqRing()
        ring.extend(range(7))
        got = ring.read(0, limit=3)
        self.assertEqual((got['seq'], got['entries'], got['more']), (3, [0, 1, 2], True))
        got = ring.read(got['seq'], limit=3)
        self.assertEqual((got['seq'], got['entries'], got['more']), (6, [3, 4, 5], True))
        self.assertEqual(ring.read(6, limit=3)['more'], False)

    def test_clear_is_not_dropped(self):
        ring = SeqRing()
        ring.extend('abc')
        ring.clear()
        self.assertEqual(ring.read(1), {'seq': 3, 'entries': [], 'dropped': 0, 'more': False})
        ring.extend('d')
        self.assertEqual(ring.read(3), {'seq': 4, 'entries': ['d'], 'dropped': 0, 'more': False})

    def test_reader_from_before_a_restart(self):
        ring = SeqRing()
        ring.extend('ab')
        self.assertEqual(ring.read(500)['entries'], ['a', 'b'])


class _Port:
    """ a member of a port group with the DEV-AX25 buffer methods (take/clear under a lock) """

    def __init__(self, port_id, primary=None):
        self.port_id = port_id
        self.dualPort_primaryPort = primary or self
        self.dualPort_secondaryPort = None
        self.portGroup_ports = {}
        self.dualPort_monitor_buf = []
        self.cleared = 0

    def check_dualPort(self):
        return True

    def is_dualPort_primary(self):
        return self.dualPort_primaryPort is self

    def dualPort_monitor_take(self):
        out, self.dualPort_monitor_buf = self.dualPort_monitor_buf, []
        return out

    def dualPort_monitor_clear(self):
        self.dualPort_monitor_buf = []
        self.cleared += 1


def _side(raw, tx=False, when=datetime.datetime(2026, 12, 24, 15, 30, 5)):
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    frame = AX25Frame()
    frame.decode_ax25frame(raw)
    frame.rx_time = when
    return {'tx': tx, 'ax25frame': dict(frame.get_frame_conf()), 'frame_rawData': bytes(raw)}


class TestDualPort(Base):
    def setUp(self):
        super().setUp()
        prim = _Port(5)
        sec = _Port(6, primary=prim)
        prim.dualPort_secondaryPort = sec
        prim.portGroup_ports = sec.portGroup_ports = {5: prim, 6: sec}
        self.prim, self.sec = prim, sec
        ports = {5: prim, 6: sec, 1: self.core.port_manager.ax25_ports[1]}
        self.core.port_manager = SimpleNamespace(ax25_ports=ports,
                                                 get_all_dualPorts_primary=lambda: {5: prim})
        self.raw = ui_frame_bytes('MD1ABC', 'MD2XYZ', b'hallo')

    def test_port_groups(self):
        self.assertEqual(self.client.query('port_groups'), {5: {'primary': 5, 'secondary': 6, 'members': [5, 6]}})

    def test_stream_compact_and_decodable(self):
        self.prim.dualPort_monitor_buf = [[_side(self.raw), _side(self.raw)], [{}, _side(self.raw, tx=True)]]
        got = self.client.query('dualport_monitor', port_id=6, since=0)        # any member
        self.assertEqual((got['seq'], got['dropped'], got['more'], len(got['entries'])), (2, 0, False, 2))
        prim_side, sec_side = got['entries'][0]
        self.assertEqual(prim_side, {'tx': False, 'raw': self.raw.hex(),
                                     'time': datetime.datetime(2026, 12, 24, 15, 30, 5).timestamp(), 'mod': 8,
                                     'dist': {}, 'pb': ''})      # R63: distances and PACSAT line of the core
        self.assertIsNone(got['entries'][1][0])
        self.assertTrue(got['entries'][1][1]['tx'])
        conf = decode_side(prim_side)
        self.assertEqual((conf['from_call_str'], conf['to_call_str'], conf['payload']), ('MD1ABC', 'MD2XYZ', b'hallo'))
        self.assertEqual(conf['rx_time'], datetime.datetime(2026, 12, 24, 15, 30, 5))
        from ax25.ax25_util.ax25monitor import monitor_frame_inp
        self.assertIn('15:30:05', monitor_frame_inp(conf, {'port_name': 'P5'}))

    def test_two_readers_see_the_same(self):
        self.prim.dualPort_monitor_buf = [[_side(self.raw), {}]]
        first = self.client.query('dualport_monitor', port_id=5, since=0)
        self.prim.dualPort_monitor_buf = [[{}, _side(self.raw)]]
        second = self.admin.query('dualport_monitor', port_id=5, since=0)       # a window opened later
        self.assertEqual(second['entries'][:1], first['entries'])
        self.assertEqual(second['seq'], 2)
        self.assertEqual(self.client.query('dualport_monitor', port_id=5, since=first['seq'])['entries'],
                         second['entries'][1:])

    def test_clear_for_every_window(self):
        self.prim.dualPort_monitor_buf = [[_side(self.raw), {}]]
        seen = self.client.query('dualport_monitor', port_id=5, since=0)
        done = self.run_job(self.client, 'portgroup.monitor_clear', port_id=6)
        self.assertTrue(done['ok'], done)
        self.assertEqual(self.prim.cleared, 1)
        self.assertEqual(self.admin.query('dualport_monitor', port_id=5, since=0),
                         {'seq': seen['seq'], 'entries': [], 'dropped': 0, 'more': False})

    def test_not_a_group(self):
        with self.assertRaises(ValueError):
            self.client.query('dualport_monitor', port_id=1, since=0)
        with self.assertRaises(ValueError):
            self.client.query('dualport_monitor', port_id=99, since=0)

    def test_answer_is_wire_data(self):
        from core.ui_port import wire
        self.prim.dualPort_monitor_buf = [[_side(self.raw), _side(self.raw, tx=True)]]
        got = self.client.query('dualport_monitor', port_id=5, since=0)
        self.assertEqual(wire.loads(wire.dumps(got)), got)

    def test_compact_side_edge_cases(self):
        self.assertIsNone(compact_side({}))
        self.assertEqual(compact_side({'tx': True, 'ax25frame': {'modulo': 128}, 'frame_rawData': b'\x01'}),
                         {'tx': True, 'raw': '01', 'time': None, 'mod': 128, 'dist': {}, 'pb': ''})
        self.assertEqual(decode_side(None), {})
        self.assertEqual(decode_side({'raw': '01', 'mod': 8}), {})               # too short: nothing, no error

    def test_rings_per_core(self):
        self.assertIs(dualport.rings(self.core), dualport.rings(self.core))
        other = fake_core()
        self.addCleanup(other.ui_jobs.stop, 2.0)
        self.assertIsNot(dualport.rings(other), dualport.rings(self.core))


from ax25.ax25_l3.ax25_L3_StateTab import AX25L3_STATE_TAB  # noqa: E402
STATE_5 = AX25L3_STATE_TAB[5][1]


class _Rtt:
    rtt_last, rtt_average = 1.234, 2.5


class TestChannelStates(Base):
    """ part 2 (KOORDINATION>CORE-62 point 1, GUI>KOORDINATION-294 Q1/Q2) """

    def setUp(self):
        super().setUp()
        c = self.core.conns[3]
        c.l3_state_id, c.n2, c.parm_N2, c.vs, c.vr = 5, 1, 20, 3, 2
        c.get_unACK_buff_len, c.parm_MaxFrameAuto, c.modulo = 2, True, 8
        c.t1, c.t3, c._parm_T3, c.get_param_T2 = 1700000010.5, 1700000180.0, 180, 0.7
        c.get_port_cfg = {'parm_T2_auto': False, 'parm_T2': 1500}
        c.time_start = datetime.datetime(2026, 12, 24, 14, 59)
        c.RTT_Timer, c.get_tx_buff_len, c.tx_byte_count, c.rx_byte_count = _Rtt(), 10, 2048, 4096
        c.pipe, c.ft_obj, c.link_holder_on = None, None, True
        c.cli = SimpleNamespace(sysop_priv=True, time_start=datetime.datetime(2026, 12, 24, 15, 0), cli_name='NODE')
        c.port_name, c.LINK_Connection = 'P1', SimpleNamespace(ch_index=7)
        c.user_db_ent = SimpleNamespace(Name='Erika', QTH='Musterstadt', LOC='JO00AA', Distance=12.34, TYP='SYSOP',
                                        Software='PoPT', Encoding='UTF-8')
        c.cli_remote, c.link_holder_interval, c.link_holder_timer = False, 30, 1700001000.0
        c.link_holder_text = 'Test\rline 2'
        self.conn = c

    def test_state_row(self):
        self.core.ui_snapshots.refresh()
        row = self.client.query('channel_states')[3]
        self.assertEqual(row['state'], STATE_5)
        expect = {'n2': 1, 'n2_max': 20, 'vs': 3, 'vr': 2, 'unack': 2, 'max_frame': 3, 'max_frame_auto': True,
                  'pac_len': 128, 'modulo': 8, 't1_at': 1700000010.5, 't3_at': 1700000180.0, 't3_parm': 180,
                  't2_ms': 700, 't2_auto': False, 'rtt_last': 1.23, 'rtt_avg': 2.5, 'tx_buff': 10,
                  'tx_bytes': 2048, 'rx_bytes': 4096, 'rnr': False, 'link': False, 'pipe': False, 'ft_dir': '',
                  'sysop_priv': True, 'link_holder': True, 'comp': None, 'my_call': 'MD1XYZ'}
        self.assertEqual({k: row[k] for k in expect}, expect)

    def test_state_row_r54_fields(self):
        """ KOORDINATION>CORE-68 (GUI>KOORDINATION-297) """
        self.conn.cli_remote = True
        self.core.ui_snapshots.refresh()
        row = self.client.query('channel_states')[3]
        self.assertEqual({k: row[k] for k in ('cli_remote', 't2_set_ms', 'rtt_best', 'rtt_worst')},
                         {'cli_remote': True, 't2_set_ms': 1500, 'rtt_best': 999.0, 'rtt_worst': 0.0})
        self.assertEqual(row['conn_start'], datetime.datetime(2026, 12, 24, 14, 59).timestamp())

    def test_userdb_typ_and_encoding(self):
        ent = SimpleNamespace(call_str='MD2ABC', TYP='', Encoding='UTF-8')
        with mock.patch('UserDB.UserDBmain.USER_DB') as db:
            db.get_entry.side_effect = lambda call, add_new: ent if call == 'MD2ABC' else None
            db.update.return_value = ['typ']
            self.assertTrue(self.run_job(self.client, 'userdb.set_typ', call='MD2ABC', typ='BBS')['ok'])
            db.update.assert_called_once_with('MD2ABC', {'typ': 'BBS'}, 'M')
            db.update.return_value = []
            self.assertIn('not taken', self.run_job(self.client, 'userdb.set_typ', call='MD2ABC', typ='XX')['error'])
            self.assertIn('no UserDB entry',
                          self.run_job(self.client, 'userdb.set_typ', call='MD9ABC', typ='BBS')['error'])
            self.assertTrue(self.run_job(self.client, 'userdb.set_encoding', call='MD2ABC', encoding='CP437')['ok'])
            self.assertEqual(ent.Encoding, 'CP437')
            with self.assertLogs(level='ERROR'):
                self.assertFalse(self.run_job(self.client, 'userdb.set_encoding', call='MD2ABC',
                                              encoding='EBCDIC')['ok'])
        self.assertEqual(ent.Encoding, 'CP437')
        self.assertTrue(COMMANDS['userdb.set_typ'].local_only and COMMANDS['userdb.set_encoding'].local_only)

    def test_version_only_on_change_and_fast_refresh(self):
        from core.ui_port.chan_port import STATES_REFRESH_S
        snaps = self.core.ui_snapshots
        snaps.refresh(now=100.0)
        v1 = snaps.get('channel_states')[0]
        snaps.refresh(now=100.0 + STATES_REFRESH_S + 0.01)              # nothing changed
        self.assertEqual(snaps.get('channel_states')[0], v1)
        self.conn.vs = 4
        snaps.refresh(now=100.0 + STATES_REFRESH_S + 0.02)               # built shortly before: not due yet
        self.assertEqual(snaps.get('channel_states')[0], v1)
        snaps.refresh(now=100.0 + 3 * STATES_REFRESH_S)
        self.assertEqual(snaps.get('channel_states')[0], v1 + 1)
        self.assertEqual(snaps.get('channel_states')[1][3]['vs'], 4)
        self.assertLess(STATES_REFRESH_S, 0.5)

    def test_channels_q1_fields(self):
        self.core.ui_snapshots.refresh()
        row = self.client.query('channels')[3]
        self.assertEqual({k: row[k] for k in ('time_start', 'link_ch', 'pipe', 'port_name')},
                         {'time_start': datetime.datetime(2026, 12, 24, 15, 0).timestamp(), 'link_ch': 7,
                          'pipe': False, 'port_name': 'P1'})
        self.assertNotIn('user_name', row)                      # user data: channel_detail (operator) only

    def test_via_and_ft_last_tx(self):
        """ GUI>KOORDINATION-302 (6): digipeater path in channel_states, last_tx in the ft rows of channel_detail """
        self.conn.via_calls = ['MD3ABC', 'MD4ABC-2']
        self.core.ui_snapshots.refresh()
        self.assertEqual(list(self.client.query('channel_states')[3]['via']), ['MD3ABC', 'MD4ABC-2'])
        ft = SimpleNamespace(last_tx=1234.5)
        self.conn.ft_obj = ft
        rows = [{'key': id(ft), 'wait': 20}, {'key': 1, 'wait': 0}]
        with mock.patch('ax25.ax25_ft.ft_status.active_rows', return_value=rows):
            got = self.client.query('channel_detail', ch_id=3)['ft']
        self.assertEqual([(r['wait'], r['last_tx']) for r in got], [(20, 1234.5), (0, 0.0)])

    def test_channels_uid_incoming_and_state_encoding(self):
        """ GUI>KOORDINATION-301 (3): uid/incoming in channels; the encoding (UserDB) only in the local
        channel_states """
        self.conn.uid, self.conn.is_incoming_connection = 'MD2ABC:MD1XYZ', lambda: True
        self.core.ui_snapshots.refresh()
        row = self.client.query('channels')[3]
        self.assertEqual((row['uid'], row['incoming']), ('MD2ABC:MD1XYZ', True))
        self.assertNotIn('encoding', row)
        self.assertEqual(self.client.query('channel_states')[3]['encoding'], 'UTF-8')
        self.assertTrue(QUERIES['channel_states'].local_only)

    def test_channel_detail(self):
        got = self.client.query('channel_detail', ch_id=3)
        self.assertEqual(got['userdb'], {'name': 'Erika', 'qth': 'Musterstadt', 'loc': 'JO00AA', 'distance': 12.3,
                                         'typ': 'SYSOP', 'software': 'PoPT', 'encoding': 'UTF-8'})
        self.assertEqual((got['cli_name'], got['cli_remote'], got['link_holder_min'], got['link_holder_at'],
                          got['link_ch'], got['ft']), ('NODE', False, 30, 1700001000.0, 7, []))
        self.assertEqual((got['link_holder_on'], got['link_holder_text']), (True, 'Test\nline 2'))   # GUI-309 2
        self.assertIsNone(self.client.query('channel_detail', ch_id=9))
        self.conn.user_db_ent = False
        self.assertIsNone(self.client.query('channel_detail', ch_id=3)['userdb'])

    def test_local_only(self):
        self.assertTrue(QUERIES['channel_states'].local_only)
        self.assertTrue(QUERIES['channel_detail'].local_only)


class _ActConn:
    def __init__(self):
        self.sent, self.disco, self.irtt, self.t2auto, self.t2 = [], 0, 0, None, None
        self.user_db_ent = SimpleNamespace(Encoding='CP437')
        self.modulo, self.parm_PacLen, self.parm_MaxFrame = 8, 128, 3
        self.link_holder_on, self.link_holder_interval, self.link_holder_timer = False, 30, 99.0
        self.cli_remote = True
        self.ch_index, self.my_call_str, self.to_call_str = 3, 'MD1XYZ', 'MD2ABC'

    def send_data(self, data, use_prp=False):
        self.sent.append((data, use_prp))

    def conn_disco(self):
        self.disco += 1

    def calc_irtt(self):
        self.irtt += 1

    def set_T2auto(self, on):
        self.t2auto = on

    def set_T2var(self, ms):
        self.t2 = min(max(ms, 10), 5000)


class TestMainWindowCommands(Base):
    """ part 3 (KOORDINATION>CORE-62, GUI>KOORDINATION-294 C1-C6) """

    def setUp(self):
        super().setUp()
        self.conn = self.core.conns[3] = _ActConn()
        from core.ui_port.commands import owner_key
        self.conn.built_by_client = owner_key(self.core, self.client.client_id)     # its own (CORE-86, R72)
        self.core.connection_manager = mock.Mock()
        self.port = mock.Mock()
        self.core.port_manager = SimpleNamespace(ax25_ports={1: self.port}, unblock_all_ports=mock.Mock(),
                                                 block_all_ports=mock.Mock(), rx_echo_on=False)

    def ok(self, client, name, /, **args):
        done = self.run_job(client, name, **args)
        self.assertTrue(done['ok'], done)

    def failed(self, client, name, /, **args):
        done = self.run_job(client, name, **args)
        self.assertFalse(done['ok'], done)
        return done['error']

    def test_all_local_only(self):
        from core.ui_port import actions
        names = [n for n, c in COMMANDS.items() if c.fnc.__module__ == actions.__name__]
        self.assertEqual(len(names), 18)        # R67: chan.set_courtesy; R69 S4: gui.own_password_set (net only)
        #                                         R83-1 B6: chan.set_encoding (local only)
        net = {'gui.own_password_set',          # PRIO 108: the QSO commands (below admin: core/ui_port/net_chan.py)
               'chan.send', 'chan.disconnect', 'chan.disconnect_all', 'chan.linkholder', 'chan.cli_remote'}
        for name in names:
            self.assertEqual(COMMANDS[name].local_only, name not in net, name)
        self.assertEqual((COMMANDS['core.quit'].role, COMMANDS['core.restart'].role), ('admin', 'admin'))

    def test_chan_send_encoding(self):
        self.ok(self.client, 'chan.send', ch_id=3, text='Grüße\nzwei')
        self.assertEqual(self.conn.sent, [('Grüße\rzwei'.encode('cp437'), True)])
        self.ok(self.client, 'chan.send', ch_id=3, text='ä', encoding='utf-8', use_prp=False)
        self.assertEqual(self.conn.sent[-1], ('ä'.encode('utf-8'), False))
        self.conn.user_db_ent = None
        self.ok(self.client, 'chan.send', ch_id=3, text='ä')
        self.assertEqual(self.conn.sent[-1][0], 'ä'.encode('utf-8'))
        self.assertIn('unknown encoding', self.failed(self.client, 'chan.send', ch_id=3, text='x', encoding='nope'))
        self.assertIn('no connection', self.failed(self.client, 'chan.send', ch_id=9, text='x'))

    def test_ui_send_chunks(self):
        self.ok(self.client, 'ui.send', port_id=1, own_call='MD1XYZ', dest='md2abc md5abc', text='x' * 300, pid=0xCF)
        calls = self.port.send_UI_frame.call_args_list
        self.assertEqual([len(c.kwargs['text']) for c in calls], [256, 44])
        self.assertEqual((calls[0].kwargs['add_str'], calls[0].kwargs['pid'], calls[0].kwargs['cmd_poll']),
                         ('MD2ABC MD5ABC', 0xCF, (True, False)))
        self.assertIn('no port', self.failed(self.client, 'ui.send', port_id=7, own_call='MD1XYZ', dest='X', text='x'))
        self.failed(self.client, 'ui.send', port_id=1, own_call='MD1XYZ', dest='X', text='x', pid=300)

    def test_disconnect(self):
        self.ok(self.client, 'chan.disconnect', ch_id=3)
        self.assertEqual(self.conn.disco, 1)
        self.ok(self.client, 'chan.disconnect_all')             # below admin: its own connections only (CORE-86)
        self.core.connection_manager.disco_all_Conn.assert_not_called()
        self.assertEqual(self.conn.disco, 2)
        self.ok(self.admin, 'chan.disconnect_all')
        self.core.connection_manager.disco_all_Conn.assert_called_once_with()

    def test_channel_parameters(self):
        self.ok(self.client, 'chan.set_t2', ch_id=3, auto=True)
        self.assertEqual((self.conn.t2auto, self.conn.t2), (True, None))
        self.ok(self.client, 'chan.set_t2', ch_id=3, ms=9000)
        self.assertEqual((self.conn.t2auto, self.conn.t2), (False, 5000))
        self.failed(self.client, 'chan.set_t2', ch_id=3)
        self.ok(self.client, 'chan.set_paclen', ch_id=3, pac_len=999)
        self.assertEqual(self.conn.parm_PacLen, 256)
        self.ok(self.client, 'chan.set_maxframe', ch_id=3, max_frame=7)
        self.failed(self.client, 'chan.set_maxframe', ch_id=3, max_frame=8)
        self.conn.modulo = 128
        self.ok(self.client, 'chan.set_maxframe', ch_id=3, max_frame=32)
        self.assertEqual(self.conn.parm_MaxFrame, 32)
        self.assertGreaterEqual(self.conn.irtt, 3)

    def test_linkholder_and_cli_remote(self):
        self.ok(self.client, 'chan.linkholder', ch_id=3, on=True, interval_min=10)
        self.assertEqual((self.conn.link_holder_on, self.conn.link_holder_interval, self.conn.link_holder_timer),
                         (True, 10, 0))
        self.ok(self.client, 'chan.linkholder', ch_id=3, on=False)
        self.assertEqual((self.conn.link_holder_on, self.conn.link_holder_interval), (False, 10))
        self.assertFalse(hasattr(self.conn, 'link_holder_text'))           # text None: unchanged
        self.ok(self.client, 'chan.linkholder', ch_id=3, on=False, text='hold\nline 2\r\n')
        self.assertEqual(self.conn.link_holder_text, 'hold\rline 2\r')    # as the window's text field did
        for bad in ('', 'x' * 513):
            self.assertIn('text 1-512', self.failed(self.client, 'chan.linkholder', ch_id=3, on=True, text=bad))
        self.assertEqual(self.conn.link_holder_text, 'hold\rline 2\r')
        self.ok(self.client, 'chan.cli_remote', ch_id=3, on=False)
        self.assertFalse(self.conn.cli_remote)

    def test_linkholder_first_text_at_once(self):
        """ KOORDINATION>CORE-93 a (decision A): switched on, the first text goes out in the next core round, as the
        old window (timer=time.time()) and the side frame (timer=0) did - not after the interval """
        from ax25.ax25_l3.ax25Connection import AX25Conn
        sent = []
        self.conn.tx_buf_rawData = SimpleNamespace(buffer_write=sent.append)
        self.ok(self.client, 'chan.linkholder', ch_id=3, on=True, interval_min=30, text='hold')
        AX25Conn._link_holder_cron(self.conn)                           # the connection's next round
        self.assertEqual(sent, ['hold'.encode('cp437')])
        self.assertGreater(self.conn.link_holder_timer, time.time() + 29 * 60)     # then every 30 min
        AX25Conn._link_holder_cron(self.conn)
        self.assertEqual(len(sent), 1)

    def test_ports_and_echo(self):
        self.ok(self.client, 'port.unblock_all')
        self.core.port_manager.unblock_all_ports.assert_called_once_with()
        self.ok(self.client, 'port.block_all')
        self.core.port_manager.block_all_ports.assert_called_once_with(1)
        self.ok(self.client, 'monitor.rx_echo', on=True)
        self.assertTrue(self.core.port_manager.rx_echo_on)

    def test_bell_alarm(self):
        self.ok(self.client, 'alarm.reset', name='bell')
        self.core.api.reset_noty_bell_PH.assert_called_once_with()

    def test_quit_is_a_stop_request(self):
        self.assertIn('cannot end', self.failed(self.admin, 'core.quit'))
        stop = mock.Mock(**{'is_set.return_value': False})
        self.core._stop_request = stop
        self.ok(self.admin, 'core.quit')
        stop.request.assert_called_once()
        with self.assertRaises(CommandRefused):
            self.client.call('core.quit')                       # operator: no

    def test_restart(self):
        self.core.request_restart = mock.Mock(return_value=True)
        self.ok(self.admin, 'core.restart')
        self.core.request_restart.assert_called_once_with(by='ui')
        self.core.request_restart.return_value = False
        self.assertIn('no restart', self.failed(self.admin, 'core.restart'))

    def test_save_declined(self):
        """ GUI>KOORDINATION-295 b: the core decides about the config save """
        self.core.ui_save_declined = mock.Mock(return_value=True)
        self.ok(self.client, 'core.save_declined')
        self.core.ui_save_declined.assert_called_once_with()


class _Buf:
    """ conn.rx_tx_buf_guiData (ListBuffer) """

    def __init__(self, items=()):
        self.items = list(items)

    @property
    def is_empty(self):
        return not self.items

    def buffer_read_all(self):
        out, self.items = self.items, []
        return out


class TestStreams(Base):
    """ part 4 (KOORDINATION>CORE-62, GUI>KOORDINATION-294 Q3/Q4, sketch 3.5) """

    def setUp(self):
        super().setUp()
        from core.ui_port import streams as st_mod
        self.st_mod = st_mod
        self.conn = self.core.conns[3]
        self.conn.uid = 'MD2ABC:MD1XYZ'
        self.conn.rx_tx_buf_guiData = _Buf([('SYS', '*** Connected'), ('RX', 'Grüße'.encode('cp437'))])
        self.got = Rec()
        self.client.subscribe(self.got, kinds={'qso_new', 'mon_new'})

    def round(self):
        self.st_mod.ui_round(self.core)
        for sub in self.core.ui_events.subscribers():
            if sub.owner is threading.current_thread():
                sub.drain()

    def test_qso_off_until_read(self):
        self.round()
        self.assertEqual(len(self.conn.rx_tx_buf_guiData.items), 2)          # left to the Tk window
        self.assertIsNone(getattr(self.core, 'ui_streams', None))

    def test_qso_in_order_with_notes(self):
        got = self.client.query('qso', ch_id=3, since=0)                  # switches on, drains at once
        self.assertEqual([e['dir'] for e in got['entries']], ['SYS', 'RX'])
        self.assertEqual(self.st_mod.decode_qso(got['entries'][1], 'cp437'), 'Grüße')
        self.assertEqual(got['entries'][1]['uid'], 'MD2ABC:MD1XYZ')
        self.conn.rx_tx_buf_guiData.items.append(('TX', b'hallo\r'))
        self.run_job(self.client, 'qso.note', ch_id=3, text='*** Error. No valid Address.')
        self.round()
        nxt = self.client.query('qso', ch_id=3, since=got['seq'])
        self.assertEqual([(e['dir'], self.st_mod.decode_qso(e)) for e in nxt['entries']],
                         [('TX', 'hallo\r'), ('SYS', '*** Error. No valid Address.')])
        self.assertEqual([f for k, f in self.got.got if k == 'qso_new'][-1], {'ch_id': 3, 'seq': nxt['seq']})

    def test_qso_new_once_per_round(self):
        self.client.query('qso', ch_id=3, since=0)
        self.round()
        n = len([1 for k, _ in self.got.got if k == 'qso_new'])
        self.round()
        self.assertEqual(len([1 for k, _ in self.got.got if k == 'qso_new']), n)     # nothing new: no event

    def test_prp_and_channel_0(self):
        from cfg.constant import TAG_QSO_PRP_STATUS_TX
        self.conn.rx_tx_buf_guiData.items = [(TAG_QSO_PRP_STATUS_TX, 'PRP ok')]
        zero = Conn(0)
        zero.rx_tx_buf_guiData = _Buf([('RX', b'x')])
        self.core.conns[0] = zero
        got = self.client.query('qso', ch_id=3, since=0)
        self.assertEqual([(e['dir'], e['text']) for e in got['entries']], [('PRP_TX', 'PRP ok')])
        self.assertEqual(zero.rx_tx_buf_guiData.items, [(  'RX', b'x')])          # channel 0: the QSO store's

    def test_monitor_stream(self):
        conf = _side(ui_frame_bytes('MD1ABC', 'MD2XYZ', b'mon'))['ax25frame']
        conf.update(tx=True, port=1, prp_mon={'dup': False, 'items': [{'k': 'head', 'got': b'\x01'}], 'rest': b''},
                    axip_add=('192.0.2.7', 10093))
        st = self.st_mod.streams(self.core)
        admin = LocalClient(self.core)      # A12 (CORE-271): the monitor is admin (the local GUI is admin)
        got_admin = Rec()
        admin.subscribe(got_admin, kinds={'mon_new'})
        st.feed_monitor(conf)                                              # off: nothing kept
        self.assertEqual(admin.query('monitor', since=0)['entries'], [])
        st.feed_monitor(conf)
        got = admin.query('monitor', since=0)
        self.assertEqual(got['seq'], 1)
        entry = got['entries'][0]
        self.assertEqual((entry['port'], entry['tx'], entry['axip']), (1, True, ['192.0.2.7', 10093]))
        back = self.st_mod.decode_mon(entry)
        self.assertEqual((back['from_call_str'], back['payload'], back['tx'], back['port']), ('MD1ABC', b'mon', True, 1))
        self.assertEqual(back['prp_mon'], {'dup': False, 'items': [{'k': 'head', 'got': b'\x01'}], 'rest': b''})
        self.round()
        self.assertIn(('mon_new', {'seq': 1}), got_admin.got)
        self.assertNotIn('mon_new', [kind for kind, _f in self.got.got])     # the operator: the event as the query
        from core.ui_port import wire
        self.assertEqual(wire.loads(wire.dumps(got)), got)

    def test_monitor_feed_never_raises(self):
        st = self.st_mod.streams(self.core)
        st.mon_on = True
        st.feed_monitor({'ax25_raw': object()})
        st.feed_monitor({})
        self.assertEqual(st.mon.seq, 1)

    def test_pack_unpack(self):
        value = {'b': b'\x00\xff', 't': datetime.datetime(2026, 12, 24, 16, 0), 'l': (1, [b'a'])}
        packed = self.st_mod.pack(value)
        from core.ui_port.plain import plain
        self.assertEqual(plain(packed), packed)
        self.assertEqual(self.st_mod.unpack(packed), {'b': b'\x00\xff', 't': datetime.datetime(2026, 12, 24, 16, 0),
                                                       'l': [1, [b'a']]})
        with self.assertRaises(TypeError):
            self.st_mod.pack({'x': object()})

    def test_events_known_and_roles(self):
        from core.ui_port.events import COALESCE, KINDS
        from core.ui_port.roles import KIND_ROLE
        self.assertEqual((KINDS['qso_new'], KINDS['mon_new']), (('ch_id', 'seq'), ('seq',)))
        self.assertEqual((COALESCE['qso_new'], KIND_ROLE['qso_new'], KIND_ROLE['mon_new']),
                         ('ch_id', 'operator', 'admin'))
        # PRIO 108: qso reaches the net (below admin only the channels of net_chan), qso.note stays local; A12
        # (KOORDINATION>CORE-271): the monitor reaches the net for an admin (audited, addresses masked)
        self.assertTrue(COMMANDS['qso.note'].local_only)
        self.assertEqual((QUERIES['monitor'].local_only, QUERIES['monitor'].role), (False, 'admin'))
        self.assertFalse(QUERIES['qso'].local_only)
        self.assertTrue(QUERIES['qso'].with_client)


class TestStateQueries(Base):
    """ part 5 (GUI>KOORDINATION-294 Q9/Q14) """

    def test_core_state(self):
        self.core.get_ph_end = lambda: False
        self.core.can_restart = True
        self.core.port_manager.rx_echo_on = True
        self.core.ui_snapshots.refresh()
        self.assertEqual(self.client.query('core_state'), {'ending': False, 'can_restart': True, 'rx_echo': True,
                                                           'glb_port_blocking': 0, 'dx_alarm': False})
        self.core.port_manager._glb_port_blocking = 2           # GUI>KOORDINATION-302 (5)
        self.core.get_ph_end = lambda: True
        self.core.ui_snapshots.mark_dirty('core_state')
        self.core.ui_snapshots.refresh()
        self.assertTrue(self.client.query('core_state')['ending'])
        self.assertEqual(self.client.query('core_state')['glb_port_blocking'], 2)

    def test_core_state_dx_alarm(self):
        # CORE-103: the window's resync reads the DX alarm from core_state, not from the api
        self.core.api.get_dxAlarm.return_value = True
        self.core.ui_snapshots.refresh()
        self.assertTrue(self.client.query('core_state')['dx_alarm'])
        self.core.api.get_dxAlarm.return_value = False
        self.core.ui_events.publish('alarm', name='dx', on=False)    # the alarm event marks it dirty
        self.core.ui_events.drain_owned()
        self.core.ui_snapshots.refresh()
        self.assertFalse(self.client.query('core_state')['dx_alarm'])

    def test_core_state_dx_alarm_unreadable(self):
        self.core.api.get_dxAlarm.side_effect = AttributeError('no MH yet')
        self.core.ui_snapshots.refresh()
        self.assertFalse(self.client.query('core_state')['dx_alarm'])

    def test_port_calls(self):
        self.core.api.get_stat_calls_fm_port.return_value = ['MD1XYZ', 'MD1XYZ-7']
        self.assertEqual(self.client.query('port_calls', port_id=1), ['MD1XYZ', 'MD1XYZ-7'])
        self.core.api.get_stat_calls_fm_port.assert_called_once_with(1)
        self.assertTrue(QUERIES['port_calls'].local_only and QUERIES['core_state'].local_only)

    def test_text_expand(self):
        self.assertEqual(self.client.query('text.expand', text='kein Dollar'), 'kein Dollar')
        with mock.patch('cli.StringVARS.replace_StringVARS', return_value='Hallo MD2ABC') as rep:
            self.assertEqual(self.client.query('text.expand', text='Hallo $destCall', ch_id=3), 'Hallo MD2ABC')
        self.assertIs(rep.call_args.kwargs['connection'], self.core.conns[3])
        self.assertIs(rep.call_args.kwargs['port_handler'], self.core)
        self.assertTrue(QUERIES['text.expand'].local_only)


class TestStartAndSave(unittest.TestCase):
    """ KOORDINATION>CORE-64 (GUI>KOORDINATION-295 a/b) on the real PoPTCore methods """

    def test_prime_builds_without_subscribing(self):
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        snaps = core.ui_snapshots
        self.assertIsNone(snaps.get('ports')[1])
        got = []
        core.ui_events.subscribe(lambda k, f: got.append(k), kinds={'snapshot_changed'})
        self.assertGreater(snaps.prime(), 0)
        self.assertEqual(snaps.get('ports')[0], 1)
        self.assertIsNone(snaps._sub)                     # the core tasker subscribes on its first refresh
        self.assertEqual(snaps.prime(), 0)                # once
        snaps.refresh()
        self.assertEqual(snaps.get('ports')[0], 1)        # same value: same version, no event
        core.ui_events.drain_owned()
        self.assertNotIn('ports', [k for k in got])

    def test_set_gui_primes(self):
        from core.popt_core import PoPTCore
        core = SimpleNamespace(ui_snapshots=mock.Mock(), _keep_tk_sub=mock.Mock(),
                               _security_load_to_monitor=mock.Mock(), _show_cfg_notice=None)
        with mock.patch('core.popt_core.cfg_notices'):
            PoPTCore.set_gui(core, gui=SimpleNamespace(ui_event_sub=None))
        core.ui_snapshots.prime.assert_called_once_with()

    def test_save_declined_decision(self):
        from core.popt_core import PoPTCore
        with mock.patch('core.popt_core.POPT_CFG') as cfg:
            self.assertTrue(PoPTCore.ui_save_declined(SimpleNamespace(_closing=False)))
            self.assertFalse(PoPTCore.ui_save_declined(SimpleNamespace(_closing=True)))     # close_popt saves
        self.assertEqual(cfg.request_save.call_count, 1)


class TestPortSettingsCommands(Base):
    """ KOORDINATION>CORE-65 (CONFIG>KOORDINATION-140 A1-A5) """

    def setUp(self):
        super().setUp()
        from core.ui_port import port_cfg_port
        self.port = SimpleNamespace(connections={1: object(), 2: object()}, portname='P1', port_typ='KISSSER',
                                    device_is_running=True, _port_cfg={'parm_kiss_multi_ch': True,
                                                                       'parm_kiss_multi_master': 0},
                                    is_dualPort_primary=lambda: True)
        self.pm = mock.Mock(ax25_ports={1: self.port})
        self.core.port_manager = self.pm
        self.core.connection_manager = mock.Mock()
        self.cfg = mock.Mock()
        self.cfg.get_port_CFG_fm_id.side_effect = lambda pid: {'parm_ext_instance': 'dw1'} if pid == 1 else {}
        p = mock.patch.object(port_cfg_port, '_cfg', return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)
        self.applied = Rec()
        self.admin.subscribe(self.applied, kinds={'port_cfg_applied'})          # admin only

    def wait_done(self):
        """ port.delete is slow: it runs in the job thread """
        import time
        end = time.monotonic() + 5.0
        while time.monotonic() < end:
            self.core.ui_events.drain_owned()
            got = [f for k, f in self.rec.got if k == 'job_done']
            if got:
                return got[-1]
            time.sleep(0.01)
        self.fail('no job_done')

    def results(self):
        for sub in self.core.ui_events.subscribers():
            if sub.owner is threading.current_thread():
                sub.drain()
        return [f for k, f in self.applied.got if k == 'port_cfg_applied']

    def test_apply_live_and_reinit(self):
        self.pm.apply_port_cfg.return_value = 'live'
        self.assertTrue(self.run_job(self.admin, 'port.apply_cfg', port_id=1)['ok'])
        self.pm.reinit_port.assert_not_called()
        self.pm.apply_port_cfg.return_value = 'reinit'
        self.assertTrue(self.run_job(self.admin, 'port.apply_cfg', port_id=1, reinit=False)['ok'])
        self.pm.reinit_port.assert_not_called()
        self.assertTrue(self.run_job(self.admin, 'port.apply_cfg', port_id=1)['ok'])
        self.pm.reinit_port.assert_called_once_with(1)
        self.assertEqual([(r['result'], r['connections']) for r in self.results()],
                         [('live', 2), ('reinit_needed', 2), ('reinit', 2)])

    def test_unknown_port_and_role(self):
        self.assertIn('no saved config', self.run_job(self.admin, 'port.apply_cfg', port_id=9)['error'])
        self.assertIn('no saved config', self.run_job(self.admin, 'port.reinit', port_id=9)['error'])
        with self.assertRaises(CommandRefused):
            self.client.call('port.reinit', port_id=1)                     # operator: no
        for name in ('port.apply_cfg', 'port.reinit', 'port.delete'):
            self.assertTrue(COMMANDS[name].local_only and COMMANDS[name].role == 'admin', name)

    def test_reinit(self):
        self.assertTrue(self.run_job(self.admin, 'port.reinit', port_id=1)['ok'])
        self.pm.reinit_port.assert_called_once_with(1)

    def test_delete(self):
        self.cfg.del_port_CFG_fm_id.return_value = True
        with mock.patch('cfg.cfg_fnc.del_port_data') as del_data, \
                mock.patch('core.ext_process.direwolf_setup.release_port_instance') as release:
            self.admin.call('port.delete', port_id=1)
            done = self.wait_done()
        self.assertTrue(done['ok'], done)
        self.core.connection_manager.disco_conn_fm_port.assert_called_once_with(1)
        self.pm.close_port.assert_called_once_with(1)
        del_data.assert_called_once_with(1)
        self.assertEqual(release.call_args[0][1], 'dw1')
        self.cfg.request_save.assert_called_once_with()
        self.assertEqual(self.results()[-1]['result'], 'deleted')

    def test_delete_refused(self):
        self.cfg.del_port_CFG_fm_id.return_value = False
        with mock.patch('cfg.cfg_fnc.del_port_data') as del_data:
            self.admin.call('port.delete', port_id=1)
            done = self.wait_done()
        self.assertFalse(done['ok'])
        del_data.assert_not_called()

    def test_ports_snapshot_fields(self):
        self.core.ui_snapshots.refresh()
        row = self.client.query('ports')[1]
        self.assertEqual({k: row[k] for k in ('connections', 'multi_ch_master', 'dual_primary', 'mcast')},
                         {'connections': 2, 'multi_ch_master': 0, 'dual_primary': True, 'mcast': False})


class TestSettingsCommands(Base):
    """ KOORDINATION>CORE-66 part 3 (CONFIG>KOORDINATION-140 H17/K23, -141 25/26) """

    def setUp(self):
        super().setUp()
        from core.ui_port import settings_port
        self.cfg = mock.Mock()
        p = mock.patch.object(settings_port, '_cfg', return_value=self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def test_all_admin_local(self):
        for name in ('core.autosave_reinit', 'stat.delete', 'web.apply', 'dx.set_cfg'):
            self.assertTrue(COMMANDS[name].local_only and COMMANDS[name].role == 'admin', name)

    def test_autosave(self):
        self.assertTrue(self.run_job(self.admin, 'core.autosave_reinit')['ok'])
        self.core.api.set_autosave_param.assert_called_once_with()

    def test_stat_delete(self):
        import time
        self.cfg.del_stat_CFG_fm_call.side_effect = lambda call: call == 'MD1XYZ'
        for call, ok in (('MD1XYZ', True), ('MD9XYZ', False)):
            self.rec.got.clear()
            self.admin.call('stat.delete', call=call)
            end = time.monotonic() + 5.0
            while not [1 for k, _ in self.rec.got if k == 'job_done'] and time.monotonic() < end:
                self.core.ui_events.drain_owned()
                time.sleep(0.01)
            self.assertEqual([f['ok'] for k, f in self.rec.got if k == 'job_done'], [ok])

    def test_web_apply(self):
        import time
        for status, ok in (({'http': {}}, True), (None, False)):
            self.rec.got.clear()
            with mock.patch('web.service.apply_web', return_value=status) as apply:
                self.admin.call('web.apply')
                end = time.monotonic() + 5.0
                while not [1 for k, _ in self.rec.got if k == 'job_done'] and time.monotonic() < end:
                    self.core.ui_events.drain_owned()
                    time.sleep(0.01)
            apply.assert_called_once_with('ui')
            self.assertEqual([f['ok'] for k, f in self.rec.got if k == 'job_done'], [ok])

    def test_dx_set_cfg(self):
        dx = mock.Mock()
        with mock.patch('automation.dx_mode_view.get_dx', return_value=dx):
            self.assertTrue(self.run_job(self.admin, 'dx.set_cfg', changes={'auto_on_dx_alarm': True})['ok'])
        dx.set_cfg.assert_called_once_with({'auto_on_dx_alarm': True}, by='ui', save=False)
        self.cfg.request_save.assert_called_once_with()
        with mock.patch('automation.dx_mode_view.get_dx', return_value=None):
            self.cfg.get_dx_mode_cfg.return_value = {'a': 1}
            self.assertTrue(self.run_job(self.admin, 'dx.set_cfg', changes={'b': 2})['ok'])
        self.cfg.set_dx_mode_cfg.assert_called_once_with({'a': 1, 'b': 2})


class TestMhQueries(Base):
    """ GUI>KOORDINATION-294 Q5/Q6 """

    def setUp(self):
        super().setUp()
        ent = SimpleNamespace(own_call='MD2ABC', last_seen=datetime.datetime(2026, 12, 24, 15, 0), distance=12.5,
                              port='P1', port_id=1, pac_n=7, route=['MD3DIG'])
        self.mh = mock.Mock()
        self.mh.output_sort_entr.return_value = [ent]
        self.mh.is_dx_alarm_f_call.side_effect = lambda call: call == 'MD2ABC'
        self.mh.get_bandwidth_all.return_value = (4, {1: [0.0, 12.5]})
        self.core.get_mh = lambda: self.mh

    def test_mh_recent(self):
        self.core.ui_snapshots.refresh()
        self.assertEqual(thaw(self.client.query('mh_recent')),
                         [{'call': 'MD2ABC', 'last_seen': datetime.datetime(2026, 12, 24, 15, 0).timestamp(),
                           'distance': 12.5, 'port': 'P1', 'port_id': 1, 'pac_n': 7, 'route': ['MD3DIG'],
                           'dx_alarm': True}])
        self.mh.output_sort_entr.assert_called_with(20)

    def test_mh_bandwidth_radio_ports_only(self):
        from core.ui_port import mh_port
        with mock.patch('cfg.popt_config.POPT_CFG') as cfg:
            cfg.get_port_CFG_fm_id.side_effect = lambda pid: {1: {'parm_PortTyp': 'KISSSER', 'parm_baud': 9600},
                                                              2: {'parm_PortTyp': 'AXIP'}}.get(pid, {})
            self.core.port_manager.ax25_ports = {1: object(), 2: object()}
            self.assertEqual(mh_port.radio_bauds(self.core), {1: 9600})
            self.assertEqual(self.client.query('mh_bandwidth'), {'generation': 4, 'ports': {1: [0.0, 12.5]}})
        self.mh.get_bandwidth_all.assert_called_with({1: 9600})
        self.assertTrue(QUERIES['mh_bandwidth'].local_only and QUERIES['mh_recent'].local_only)

    def test_ports_radio_baud_calls(self):
        port = SimpleNamespace(portname='P1', port_typ='KISSSER', device_is_running=True,
                               _port_cfg={'parm_PortTyp': 'KISSSER', 'parm_baud': 9600})
        self.core.port_manager = SimpleNamespace(ax25_ports={1: port})
        self.core.api.get_stat_calls_fm_port.return_value = ['MD1XYZ']
        self.core.ui_snapshots.refresh()
        row = thaw(self.client.query('ports'))[1]
        self.assertEqual((row['radio'], row['baud'], row['calls']), (True, 9600, ['MD1XYZ']))
        self.assertEqual((row['device_state'], row['device_retries']), ('', 0))       # no device_status

    def test_ports_device_state(self):
        """ GUI>KOORDINATION-302 (4): ax25Port.device_status; a broken one gives '' / 0 """
        good = SimpleNamespace(portname='P1', port_typ='KISSTCP', device_is_running=False, _port_cfg={},
                               device_status=lambda: {'state': 'reconnecting', 'error': 'x', 'retries': 3,
                                                      'next_try': 5.0})
        bad = SimpleNamespace(portname='P2', port_typ='KISSTCP', device_is_running=False, _port_cfg={},
                              device_status=lambda: 1 / 0)
        self.core.port_manager = SimpleNamespace(ax25_ports={1: good, 2: bad})
        self.core.ui_snapshots.refresh()
        rows = self.client.query('ports')
        self.assertEqual((rows[1]['device_state'], rows[1]['device_retries']), ('reconnecting', 3))
        self.assertEqual((rows[2]['device_state'], rows[2]['device_retries']), ('', 0))
        self.assertNotIn('error', rows[1])                      # the error text may carry a device path / address


class TestDxPort(Base):
    """ GUI>KOORDINATION-294 Q13 """

    def setUp(self):
        super().setUp()
        self.dx = mock.Mock(_clock=lambda: 100.0, was_active=0.0)
        self.dx.status.return_value = {'ports': [1], 'by': 'hand', 'since': 50.0, 'until': 400.0, 'left_s': 300,
                                       'tail_until': 130.0, 'auto': True, 'auto_reasons': ['dx_alarm']}
        p = mock.patch('automation.dx_mode_view.get_dx', side_effect=lambda core: self.dx)
        p.start()
        self.addCleanup(p.stop)

    def test_state(self):
        self.core.ui_snapshots.refresh()
        self.assertEqual(thaw(self.client.query('dx_state')),
                         {'available': True, 'active': True, 'ports': [1], 'by': 'hand', 'left_s': 300,
                          'tail_left_s': 30, 'auto': True, 'auto_reasons': ['dx_alarm'],
                          'since': 50.0, 'end': 130.0, 'was_active': 0.0})

    def test_state_since_end_was_active(self):
        """ GUI>KOORDINATION-302 (7), GUI-2>CORE-5 (2): epochs; end the maximum time without a tail; off: 0 """
        self.dx.status.return_value = dict(self.dx.status.return_value, tail_until=0.0)
        self.dx.was_active = 1700.0
        self.core.ui_snapshots.refresh()
        state = self.client.query('dx_state')
        self.assertEqual((state['since'], state['end'], state['was_active']), (50.0, 400.0, 1700.0))
        self.dx.status.return_value = {'ports': [], 'by': '', 'since': 0.0, 'until': 0.0, 'left_s': 0,
                                       'tail_until': 0.0, 'auto': False, 'auto_reasons': []}
        self.core.ui_snapshots.mark_dirty('dx_state')
        self.core.ui_snapshots.refresh()
        state = self.client.query('dx_state')
        self.assertEqual((state['active'], state['since'], state['end']), (False, 0.0, 0.0))

    def test_max_min_reason_ack(self):
        """ GUI-2>CORE-5 (1, 3), GUI>KOORDINATION-302 (7) """
        self.dx.start.return_value = True
        self.assertTrue(self.run_job(self.client, 'dx.start', ports=[1], max_min=0)['ok'])
        self.dx.start.assert_called_with(ports=[1], by='hand', max_min=0)
        self.assertIn('max_min', self.run_job(self.client, 'dx.start', max_min=1441)['error'])
        self.dx.stop.return_value = True
        self.assertTrue(self.run_job(self.client, 'dx.stop', reason='Contest\nende')['ok'])
        self.dx.stop.assert_called_with(by='hand', reason='Contest ende')
        self.assertTrue(self.run_job(self.client, 'dx.ack_hint')['ok'])
        self.dx.ack_was_active.assert_called_once_with()
        self.assertTrue(COMMANDS['dx.ack_hint'].local_only)

    def test_start_stop(self):
        self.dx.start.return_value = True
        self.assertTrue(self.run_job(self.client, 'dx.start')['ok'])
        self.dx.start.assert_called_once_with(ports=None, by='hand', max_min=None)
        self.assertTrue(self.run_job(self.client, 'dx.start', ports=[1, 2])['ok'])
        self.dx.start.assert_called_with(ports=[1, 2], by='hand', max_min=None)
        self.dx.stop.return_value = False
        self.assertIn('not on', self.run_job(self.client, 'dx.stop')['error'])
        for name in ('dx.start', 'dx.stop'):
            self.assertTrue(COMMANDS[name].local_only, name)
        self.assertTrue(QUERIES['dx_state'].local_only)

    def test_no_dx(self):
        self.dx = None
        self.core.ui_snapshots.refresh()
        self.assertFalse(self.client.query('dx_state')['available'])
        self.assertIn('no DX mode', self.run_job(self.client, 'dx.stop')['error'])


class TestQsoDrainChannel0WithWindow(unittest.TestCase):
    """ GUI>KOORDINATION-301 (1): with the QSO stream on, the core drains channel 0 into the QSO store with a
    window too; without the stream the window still does it (as before) """

    def core(self, streamed):
        from core.popt_core import PoPTCore
        c0, c3 = SimpleNamespace(ch_index=0), SimpleNamespace(ch_index=3)
        store = mock.Mock()
        store.drain_conn.return_value = 1
        core = SimpleNamespace(_gui=object(), ui_streams=SimpleNamespace(qso_on=streamed), _qso_store=store,
                               port_manager=SimpleNamespace(ax25_ports={1: SimpleNamespace(connections={'a': c0,
                                                                                                         'b': c3})}),
                               connection_manager=SimpleNamespace(l4_sessions={}))
        return PoPTCore.qso_drain_task(core), store, c0

    def test_streamed(self):
        n, store, c0 = self.core(True)
        self.assertEqual(n, 1)
        store.drain_conn.assert_called_once_with(c0)

    def test_not_streamed(self):
        n, store, _c0 = self.core(False)
        self.assertEqual(n, 0)
        store.drain_conn.assert_not_called()


try:
    from ui_port_roundtrip import RoundTripClient       # DEV-Testwache's JSON round-trip client (S2 §7)
except ImportError:                                     # until test/testwache-r53-fern-s2-net is merged
    RoundTripClient = None


@unittest.skipUnless(RoundTripClient, 'tests/ui_port_roundtrip.py (DEV-Testwache) not here yet')
class TestOverTheWire(TestDualPort):
    """ contract: what a remote window will see - every answer of order 3 survives the JSON wire unchanged """

    def setUp(self):
        super().setUp()
        self.rt = RoundTripClient(inner=self.admin)
        self.core.connection_manager = mock.Mock(**{'get_free_ssid_s_fm_call.return_value': [0, 7]})
        self.core.get_MH = mock.Mock(**{'get_AXIP_fm_DB_MH.return_value': ('192.0.2.7', 10093)})
        self.core.conns[3].user_db_ent = SimpleNamespace(sys_pw='geheim-erfunden', sys_pw_parm=[3, 40, 'PRIV'])

    def test_answers_travel(self):
        self.prim.dualPort_monitor_buf = [[_side(self.raw), _side(self.raw, tx=True)], [{}, _side(self.raw)]]
        for name, args in (('free_ssids', {'call': 'MD1XYZ'}), ('mh_axip', {'call': 'MD2ABC'}),
                           ('port_groups', {}), ('chan_priv', {'ch_id': 3}), ('ports', {})):
            with self.subTest(name):
                self.core.ui_snapshots.refresh()
                self.assertEqual(self.rt.query(name, **args), thaw(self.admin.query(name, **args)))
        got = self.rt.query('dualport_monitor', port_id=5, since=0)
        self.assertEqual((got['seq'], len(got['entries'])), (2, 2))
        self.assertEqual(self.rt.query('port_groups'), {5: {'primary': 5, 'secondary': 6, 'members': [5, 6]}})
        self.assertEqual(decode_side(got['entries'][0][0])['payload'], b'hallo')

    def test_connect_refusal_text_travels(self):
        got = []
        self.rt.subscribe(lambda k, f: got.append(f), kinds={'job_done'})
        self.core.connection_manager.new_outgoing_connection.return_value = (False, '*** Error: Invalid Port')
        self.rt.call('chan.connect', ch_id=4, dest_call='MD2ABC', own_call='MD1XYZ', via=['MD5ABC'], port_id=9)
        self.core.ui_jobs.run_fast()
        for sub in self.core.ui_events.subscribers():
            if sub.owner is threading.current_thread():
                sub.drain()
        self.assertEqual([(f['ok'], f['error']) for f in got], [(False, '*** Error: Invalid Port')])


if __name__ == '__main__':
    unittest.main()
