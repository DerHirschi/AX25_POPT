"""
A12 / PRIO 169 (KOORDINATION>CORE-267, sketch DEV-Web/entwurf/SKIZZE_P169_VERLAEUFE.md): the core keeps the QSO of
every channel, the monitor and the pre-write text (core/ui_port/history.py, streams.py). Every GUI starts empty and
takes it from the core. Tested: entry fields (Auflage 1), journal + restart with old seq and no doubles (3),
idle writes nothing (4), masked lines stay masked on the disk (MUSS 1), broken and huge files (6), history_index
with channels without a connection (2), rights and one audit line per login (F2, MUSS 2), address masking (7),
local and remote see the same (8), pre.get / pre.set / pre_changed. Calls MD<n>xxx, addresses RFC 5737.
"""
import json
import os
import shutil
import stat
import tempfile
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core import qso_secret
from core.ui_port import conn_gen
from core.ui_port import history as H
from core.ui_port import net_chan as N
from core.ui_port import streams as S
from core.ui_port.clients import registry
from tests.log_assert import assert_no_logs

ACCOUNT = 'MD2OPS'


class Buf:
    def __init__(self):
        self.items = []

    @property
    def is_empty(self):
        return not self.items

    def buffer_read_all(self):
        got, self.items = self.items, []
        return got


class Conn:
    def __init__(self, uid, ch, my_call='MD1ABC', to_call='MD5XYZ', enc='CP437', own=False):
        self.uid, self.ch_index = uid, ch
        self.my_call_str, self.to_call_str, self.port_id = my_call, to_call, 0
        self.user_db_ent = SimpleNamespace(Encoding=enc)
        self.rx_tx_buf_guiData = Buf()
        self.is_incoming_conn = False
        if own:
            self.built_by_client = f'account:{ACCOUNT}'
        self.cli_type = 'USER'
        self.cli = SimpleNamespace(sysop_priv=False, _sys_login=None, _BaycomAuth_srv=None, cli_name='USER')
        self.is_link, self.l3_link, self.LINK_Connection, self.bbs_connection = False, None, None, None
        self.pipe = self.app_bind = self.ft_obj = None

    def put(self, tag, data):
        self.rx_tx_buf_guiData.items.append((tag, data, self.ch_index))


class Base(unittest.TestCase):
    def setUp(self):
        from tests.test_ui_port_s2_facade import fake_core
        self.dir = tempfile.mkdtemp(prefix='popt_hist_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.folder = os.path.join(self.dir, 'history')
        self.conns = {}
        self.core = fake_core()
        self.core.conns = self.conns            # the same dict: the test connects and ends connections
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: [ACCOUNT])
        self.hist = H.start(self.core, self.folder)
        self.st = S.streams(self.core)

    def restart(self):
        """ a new core process on the same folder """
        from tests.test_ui_port_s2_facade import fake_core
        self.hist.stop()
        self.conns = {}
        self.core = fake_core()
        self.core.conns = self.conns            # the same dict: the test connects and ends connections
        self.addCleanup(self.core.ui_jobs.stop, 2.0)
        self.core.ui_tasker_thread = threading.current_thread()
        self.core.api = SimpleNamespace(get_stat_calls_fm_port=lambda port_id: [ACCOUNT])
        self.hist = H.start(self.core, self.folder)
        self.st = S.streams(self.core)

    def connect(self, ch, uid='MD5XYZ:MD1ABC', **kw):
        conn = self.conns[ch] = Conn(uid, ch, **kw)
        return conn


class Entries(Base):
    def test_entry_carries_calls_and_encoding(self):
        conn = self.connect(1)
        conn.put('RX', b'hallo')
        self.st.pump_qso(self.core)
        e = self.st.qso_ring(1).read(0)['entries'][0]
        self.assertEqual((e['call'], e['my_call'], e['enc'], e['raw']), ('MD5XYZ', 'MD1ABC', 'CP437', b'hallo'.hex()))
        self.assertTrue(self.st.qso_on and self.st.mon_on)      # on from the start

    def test_end_line_carries_them_too(self):
        conn = self.connect(2)
        self.st.end_line(conn, 2, '*** Disconnected', conn.uid, conn_gen.gen(conn))
        e = self.st.qso_ring(2).read(0)['entries'][-1]
        self.assertEqual((e['dir'], e['my_call'], e['enc']), ('SYS', 'MD1ABC', 'CP437'))


class Journal(Base):
    def test_restart_restores_with_old_seq_no_doubles(self):
        conn = self.connect(1)
        for i in range(5):
            conn.put('RX' if i % 2 else 'TX', f'line {i}\r'.encode())
        self.st.pump_qso(self.core)
        seen = self.st.qso_ring(1).read(0)
        self.assertGreater(self.hist.checkpoint(), 0)
        self.restart()
        got = self.st.qso_ring(1).read(0)
        self.assertEqual([e['raw'] for e in got['entries']], [e['raw'] for e in seen['entries']])
        self.assertTrue(all(e['restored'] for e in got['entries']))
        self.assertEqual(got['seq'], seen['seq'])
        # a reader of before the restart goes on from its seq: nothing twice, the new line once
        self.assertEqual(self.st.qso_ring(1).read(seen['seq'])['entries'], [])
        conn = self.connect(1)
        conn.put('RX', b'new\r')
        self.st.pump_qso(self.core)
        after = self.st.qso_ring(1).read(seen['seq'])
        self.assertEqual([e['raw'] for e in after['entries']], [b'new\r'.hex()])
        self.assertEqual(after['seq'], seen['seq'] + 1)
        self.assertGreater(conn_gen.gen(conn), max(e['gen'] for e in got['entries']))

    def test_idle_writes_nothing_and_tick_waits(self):
        self.assertEqual(self.hist.checkpoint(), 0)
        self.assertFalse(os.path.exists(self.folder))
        conn = self.connect(1)
        conn.put('RX', b'x')
        self.st.pump_qso(self.core)
        self.assertEqual(self.hist.tick(self.hist._last_cp + H.CHECKPOINT_S - 1), 0)
        self.assertGreater(self.hist.tick(self.hist._last_cp + H.CHECKPOINT_S), 0)
        self.assertEqual(self.hist.tick(self.hist._last_cp + 2 * H.CHECKPOINT_S), 0)     # nothing new

    def test_rights_0700_0600_also_after_compaction(self):
        if os.name != 'posix':
            self.skipTest('POSIX file modes')
        conn = self.connect(1)
        conn.put('RX', b'x' * 100)
        self.st.pump_qso(self.core)
        self.hist.checkpoint()
        with mock.patch.object(H, 'COMPACT_MIN', 1):
            for i in range(3):
                conn.put('RX', b'y' * 100)
                self.st.pump_qso(self.core)
                self.hist.checkpoint()
        self.assertEqual(stat.S_IMODE(os.stat(self.folder).st_mode), 0o700)
        for name in os.listdir(self.folder):
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.folder, name)).st_mode), 0o600, name)
        self.assertFalse([n for n in os.listdir(self.folder) if n.endswith('.tmp')])

    def test_compaction_keeps_what_the_ring_holds(self):
        conn = self.connect(1)
        with mock.patch.object(S, 'QSO_RING_MAX', 5):
            self.st._qso.clear()
            for i in range(20):
                conn.put('RX', f'{i}'.encode())
                self.st.pump_qso(self.core)
                with mock.patch.object(H, 'COMPACT_MIN', 1):
                    self.hist.checkpoint()
            ring = [e['raw'] for e in self.st.qso_ring(1).read(0)['entries']]
        with open(os.path.join(self.folder, H.QSO_FILE), 'rb') as f:
            lines = f.read().splitlines()
        self.assertLessEqual(len(lines), 2 * len(ring) + 1)
        self.assertEqual([json.loads(x)['e']['raw'] for x in lines][-len(ring):], ring)
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.folder, H.QSO_FILE)).st_mode), 0o600)
        self.assertFalse([n for n in os.listdir(self.folder) if n.endswith('.tmp')])

    def test_no_rewrite_while_the_rings_lose_nothing(self):
        conn = self.connect(1)
        with mock.patch.object(H, 'COMPACT_MIN', 1):
            for i in range(6):
                conn.put('RX', b'z' * 50)
                self.st.pump_qso(self.core)
                self.hist.checkpoint()
        with open(os.path.join(self.folder, H.QSO_FILE), 'rb') as f:
            self.assertEqual(len(f.read().splitlines()), 6)
        self.assertLess(self.hist.bytes_written, 6 * 400)          # appends only

    def test_masked_password_line_stays_masked_on_disk(self):
        conn = self.connect(1)
        qso_secret.arm(conn)
        conn.put('RX', qso_secret.mask(conn, b'Geheim-MD9pw\r'))
        self.st.pump_qso(self.core)
        self.hist.checkpoint()
        with open(os.path.join(self.folder, H.QSO_FILE), 'rb') as f:
            data = f.read()
        self.assertNotIn(b'Geheim'.hex().encode(), data)
        self.assertNotIn(b'Geheim', data)
        self.assertIn(b'***'.hex().encode(), data)

    def test_stop_writes_monitor_without_addresses_save_false_nothing(self):
        self.st.feed_monitor({'port': 1, 'tx': False, 'ax25_raw': b'\x01\x02', 'rx_time': 5.0,
                              'axip_add': ('192.0.2.7', 10093)})
        self.hist.stop(save=False)
        self.assertFalse(os.path.exists(self.folder))
        self.hist.stopped = False
        self.hist.stop()
        with open(os.path.join(self.folder, H.MON_FILE), 'rb') as f:
            data = f.read()
        self.assertNotIn(b'192.0.2.7', data)
        self.restart()
        mon = self.st.mon.read(0)['entries']
        self.assertEqual([(m['raw'], m['axip'], m['restored']) for m in mon], [('0102', None, True)])


class ForeignInput(Base):
    def _write(self, name, data: bytes):
        os.makedirs(self.folder, exist_ok=True)
        with open(os.path.join(self.folder, name), 'wb') as f:
            f.write(data)

    def _good(self, ch, seq, raw='6869'):
        return (json.dumps({'v': 1, 'ch': ch, 'seq': seq, 'e': {'dir': 'RX', 'uid': 'u', 'gen': 3, 'time': 1.0,
                                                               'raw': raw}}) + '\n').encode()

    def test_broken_lines_skipped_good_ones_kept(self):
        bad = [b'not json\n', b'[1,2]\n', json.dumps({'v': 2, 'ch': 1, 'seq': 2, 'e': {}}).encode() + b'\n',
               json.dumps({'v': 1, 'ch': 0, 'seq': 3, 'e': {'dir': 'RX', 'raw': '00'}}).encode() + b'\n',
               json.dumps({'v': 1, 'ch': 1, 'seq': 4, 'e': {'dir': 'XX', 'raw': '00'}}).encode() + b'\n',
               json.dumps({'v': 1, 'ch': 1, 'seq': 5, 'e': {'dir': 'RX', 'raw': 'zz'}}).encode() + b'\n',
               json.dumps({'v': 1, 'ch': 1, 'seq': 6, 'e': {'dir': 'RX', 'gen': True, 'raw': '00'}}).encode() + b'\n',
               b'\xff\xfe\n']
        self._write(H.QSO_FILE, self._good(1, 1) + b''.join(bad) + self._good(1, 7) + b'{"v": 1, "ch": 1, "se')
        self._write(H.PRE_FILE, b'{"1": {"text": "a\\u0007b"}, "x": {}, "2": {"text": "ok", "rev": 2}}')
        self.hist.stopped = True
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            self.restart()
        self.assertEqual([e['raw'] for e in self.st.qso_ring(1).read(0)['entries']], ['6869', '6869'])
        self.assertEqual(self.hist.loaded['skipped'], len(bad) + 1 + 2)
        self.assertEqual(self.hist.pre_get(2)['text'], 'ok')
        self.assertEqual(self.hist.pre_get(1)['text'], '')

    def test_log_says_count_not_content(self):
        self._write(H.QSO_FILE, b'Geheim-MD9pw\n' + self._good(1, 1))
        self.hist.stopped = True
        with self.assertLogs('PoPT', 'INFO') as cm:
            self.restart()
        self.assertTrue(any('1 lines skipped' in m for m in cm.output))
        self.assertFalse(any('Geheim' in m for m in cm.output))

    def test_huge_file_only_its_end_long_line_skipped(self):
        body = b''.join(self._good(1, i) for i in range(1, 400))
        self._write(H.QSO_FILE, b'x' * (H.LINE_MAX + 10) + b'\n' + body)
        self.hist.stopped = True
        with mock.patch.object(H, 'LOAD_MAX', len(body) // 2):
            self.restart()
        got = self.st.qso_ring(1).read(0, limit=5000)['entries']
        self.assertTrue(0 < len(got) < 399)
        self.assertEqual(self.st.qso_ring(1).seq, 399)
        self.restart()
        self.assertEqual(self.hist.loaded['skipped'], 1)        # the long line

    def test_limits_per_channel(self):
        self._write(H.QSO_FILE, b''.join(self._good(1, i, raw='00' * 200) for i in range(1, 50)))
        self.hist.stopped = True
        with mock.patch.object(H, 'CH_BYTES_MAX', 2000):
            self.restart()
        got = self.st.qso_ring(1).read(0)['entries']
        self.assertTrue(0 < len(got) < 10)

    def test_link_is_not_followed(self):
        if os.name != 'posix':
            self.skipTest('symlinks')
        outside = os.path.join(self.dir, 'outside.jsonl')
        with open(outside, 'wb') as f:
            f.write(self._good(1, 1))
        os.makedirs(self.folder, exist_ok=True)
        os.symlink(outside, os.path.join(self.folder, H.QSO_FILE))
        self.hist.stopped = True
        self.restart()
        self.assertEqual(self.st.qso_ring(1).read(0)['entries'], [])


class Index(Base):
    def setUp(self):
        super().setUp()
        from core.ui_port.client import LocalClient, NetSession
        p = mock.patch.object(N, '_peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        self.local = LocalClient(self.core)
        self.op = NetSession(self.core, 'operator', ACCOUNT)
        self.admin = NetSession(self.core, 'admin', 'MD3ADM')
        old = self.connect(1, uid='MD5OLD:MD1ABC', to_call='MD5OLD')
        old.put('RX', b'old')
        old.put('SYS', '*** Connected to 192.0.2.9:10093')
        self.st.pump_qso(self.core)
        del self.conns[1]
        gone = self.connect(4, uid='MD5GON:MD1ABC', to_call='MD5GON', enc='')
        gone.put('RX', b'gone')
        self.st.pump_qso(self.core)
        del self.conns[4]                       # channel 4 without a connection now
        self.now = self.connect(1, uid='MD5NOW:MD1ABC', to_call='MD5NOW', own=True)
        self.now.put('RX', b'now')
        self.st.pump_qso(self.core)
        self.audits = []
        sec = SimpleNamespace(audit=lambda *a, **kw: self.audits.append((a, kw)))
        p = mock.patch('core.security.get_security', return_value=sec)
        p.start()
        self.addCleanup(p.stop)

    def test_index_ended_and_channels_without_connection(self):
        rows = self.local.query('qso.history_index')
        got = sorted((r['ch_id'], r['call'], r['my_call'], r['enc']) for r in rows)
        self.assertEqual(got, [(1, 'MD5OLD', 'MD1ABC', 'CP437'), (4, 'MD5GON', 'MD1ABC', '')])
        self.assertTrue(all(isinstance(r['last'], float) and r['dropped'] == 0 for r in rows))
        self.assertEqual(self.audits, [])           # local: no audit

    def test_operator_refused_admin_once_per_login(self):
        from core.ui_port.queries import QueryRefused
        with assert_no_logs(self, 'PoPT', 'WARNING'), self.assertRaisesRegex(QueryRefused, 'needs role'):
            self.op.query('qso.history_index')      # the decorator's role: refused before the query runs
        self.assertEqual([e['raw'] for e in self.op.query('qso', ch_id=1)['entries']], [b'now'.hex()])
        self.assertEqual(self.audits, [])
        self.admin.query('qso.history_index')
        self.admin.query('qso', ch_id=1)
        self.admin.query('qso', ch_id=4)
        self.assertEqual(len(self.audits), 1)
        (service, action), kw = self.audits[0]
        self.assertEqual((service, action, kw['by']), ('gui', 'history_read', 'MD3ADM'))
        self.assertNotIn('old', json.dumps(kw))
        from core.ui_port.client import NetSession
        NetSession(self.core, 'admin', 'MD3ADM').query('qso', ch_id=4)        # a new login: its own line
        self.assertEqual(len(self.audits), 2)

    def test_addresses_masked_unless_safe_admin(self):
        text = [e['text'] for e in self.admin.query('qso', ch_id=1)['entries'] if 'text' in e]
        self.assertEqual(len(text), 1)
        self.assertNotIn('192.0.2.9', text[0])
        registry(self.core).get(self.admin.client_id).plain = True
        text = [e['text'] for e in self.admin.query('qso', ch_id=1)['entries'] if 'text' in e]
        self.assertIn('192.0.2.9', text[0])
        local = [e['text'] for e in self.local.query('qso', ch_id=1)['entries'] if 'text' in e]
        self.assertIn('192.0.2.9', local[0])

    def test_local_and_remote_admin_see_the_same(self):
        registry(self.core).get(self.admin.client_id).plain = True
        for ch in (1, 4):
            self.assertEqual(self.local.query('qso', ch_id=ch), self.admin.query('qso', ch_id=ch))
        self.assertEqual(self.local.query('qso.history_index'), self.admin.query('qso.history_index'))
        self.restart()
        from core.ui_port.client import LocalClient
        self.assertEqual(len(LocalClient(self.core).query('qso', ch_id=4)['entries']), 1)


class Pre(Base):
    def setUp(self):
        super().setUp()
        from core.ui_port.client import LocalClient, NetSession
        p = mock.patch.object(N, '_peer_level', return_value='basic')
        p.start()
        self.addCleanup(p.stop)
        self.local = LocalClient(self.core)
        self.op = NetSession(self.core, 'operator', ACCOUNT)
        self.connect(1, own=True)
        self.connect(3)
        self.events = []
        self.core.ui_events.publish = lambda kind, **f: self.events.append((kind, f)) or 1

    def test_set_get_rev_overwrote_sent(self):
        got = H._pre_set(self.core, self.local.client_id, 1, 'hallo\n', 0, 3)
        self.assertEqual(got, {'rev': 1, 'overwrote': False})
        self.assertEqual(H._pre_get(self.core, self.op.client_id, 1),
                         {'text': 'hallo\n', 'sent': 3, 'rev': 1, 'by': 'local'})
        got = H._pre_set(self.core, self.op.client_id, 1, 'hallo\nwelt\t', 0, 99)      # old base, sent too big
        self.assertEqual(got, {'rev': 2, 'overwrote': True})
        rec = H._pre_get(self.core, self.local.client_id, 1)
        self.assertEqual((rec['sent'], rec['by']), (len('hallo\nwelt\t'), self.op.client_id))
        self.assertEqual([e[1]['rev'] for e in self.events if e[0] == 'pre_changed'], [1, 2])
        H._pre_set(self.core, self.local.client_id, 1, 'hallo\nwelt\t', 2, len('hallo\nwelt\t'))
        self.assertEqual(len(self.events), 2)           # nothing changed: no rev, no event

    def test_refusals(self):
        from cfg.constant import PARAM_MAX_PRE_LEN
        from core.ui_port.commands import CommandRefused
        from core.ui_port.jobs import JobFailed
        for ch, text in ((0, 'x'), (1, 'a\x07b'), (1, 'x' * (PARAM_MAX_PRE_LEN + 1))):
            with self.subTest(ch=ch, n=len(text)), self.assertRaises(CommandRefused):
                H._pre_set(self.core, self.local.client_id, ch, text, 0, 0)
        H._pre_set(self.core, self.local.client_id, 1, 'x' * PARAM_MAX_PRE_LEN, 0, 0)
        with self.assertRaises(CommandRefused):
            H._pre_set(self.core, self.op.client_id, 3, 'foreign', 0, 0)    # not the operator's channel
        with self.assertRaises(JobFailed):
            H._pre_get(self.core, self.op.client_id, 3)
        from core.ui_port.commands import COMMANDS
        from core.ui_port.queries import QUERIES
        self.assertEqual((COMMANDS['pre.set'].role, QUERIES['pre.get'].role), ('operator', 'operator'))

    def test_pre_survives_restart(self):
        H._pre_set(self.core, self.local.client_id, 1, 'weiter', 0, 2)
        self.restart()
        self.assertEqual(self.hist.pre_get(1), {'text': 'weiter', 'sent': 2, 'rev': 1, 'by': 'local'})


class ReviewFixesPre(Pre):
    """ Auflage 5 (subagent review of rights, masks, audit, files): D1, D2 """

    def test_d2_operator_never_gets_the_draft_of_an_ended_connection(self):
        H._pre_set(self.core, self.local.client_id, 1, 'SYS geheim', 0, 0)       # the sysop on channel 1
        self.assertEqual(H._pre_get(self.core, self.op.client_id, 1)['text'], 'SYS geheim')    # same connection
        self.connect(1, uid='MD5NEW:MD2OPS', own=True)                          # a new one of the operator
        got = H._pre_get(self.core, self.op.client_id, 1)
        self.assertEqual((got['text'], got['by']), ('', ''))
        self.assertEqual(H._pre_get(self.core, self.local.client_id, 1)['text'], 'SYS geheim')   # local: all
        H._pre_set(self.core, self.op.client_id, 1, 'mein text', got['rev'], 0)
        self.assertEqual(H._pre_get(self.core, self.op.client_id, 1)['text'], 'mein text')

    def test_d1_audit_without_text_one_line_a_minute_and_own_bucket(self):
        from core.ui_port import commands as C
        audits = []
        sec = SimpleNamespace(audit=lambda *a, **kw: audits.append((a, kw)))
        with mock.patch('core.security.get_security', return_value=sec), mock.patch.dict(H._PRE_AUDIT, clear=True):
            for i in range(5):
                H._pre_set(self.core, self.op.client_id, 1, f'pw{i}', 0, 0)
        self.assertEqual([a for a, _kw in audits], [('gui', 'pre_set')])
        self.assertNotIn('pw0', json.dumps(audits))
        self.assertEqual(C._audit_args('pre.set', {'ch_id': 1, 'text': 'pw0'})['text'], '***')
        self.assertIn('pre.set', C.AUDIT_OWN_LINE)
        from core.ui_port.commands import CommandRefused
        with mock.patch.object(H._PRE_BUCKET, 'take', side_effect=[True, False]):
            H._pre_set(self.core, self.op.client_id, 1, 'a', 0, 0)
            with self.assertRaisesRegex(CommandRefused, 'too many'):
                H._pre_set(self.core, self.op.client_id, 1, 'b', 0, 0)
        H._pre_set(self.core, self.local.client_id, 1, 'local is not limited', 0, 0)



class ReviewFixesFiles(Base):
    """ Auflage 5 review: D3 (loading), D4 (audit) """

    def test_d3_nested_line_does_not_stop_the_restore(self):
        os.makedirs(self.folder, exist_ok=True)
        good = json.dumps({'v': 1, 'ch': 1, 'seq': 1, 'e': {'dir': 'RX', 'raw': '6869'}}).encode() + b'\n'
        with open(os.path.join(self.folder, H.QSO_FILE), 'wb') as f:
            f.write(b'[' * 50000 + b'\n' + good)
        with open(os.path.join(self.folder, H.PRE_FILE), 'wb') as f:
            f.write(b'[' * 50000)
        self.hist.stopped = True
        self.restart()
        self.assertEqual([e['raw'] for e in self.st.qso_ring(1).read(0)['entries']], ['6869'])

    def test_d3_failed_load_sets_the_journal_aside(self):
        conn = self.connect(1)
        conn.put('RX', b'old')
        self.st.pump_qso(self.core)
        self.hist.stop()
        with mock.patch.object(H.History, 'load', side_effect=MemoryError()):
            self.restart()
        self.assertTrue(os.path.exists(os.path.join(self.folder, H.QSO_FILE + '.bad')))
        self.assertFalse(os.path.exists(os.path.join(self.folder, H.QSO_FILE)))

    def test_d4_failed_audit_is_tried_again(self):
        from core.ui_port.client import NetSession
        st = S.streams(self.core)
        rec = registry(self.core).get(NetSession(self.core, 'admin', 'MD3ADM').client_id)
        calls = []

        def audit(*a, **kw):
            calls.append(a)
            if len(calls) == 1:
                raise OSError('disk full')
        with mock.patch('core.security.get_security', return_value=SimpleNamespace(audit=audit)):
            S._history_audit(st, rec, {1}, 1)
            S._history_audit(st, rec, {1}, 1)
            S._history_audit(st, rec, {1}, 1)
        self.assertEqual(len(calls), 2)


class Floor(unittest.TestCase):
    def test_raise_floor(self):
        conn_gen.raise_floor(10 ** 6)
        self.assertGreater(conn_gen.gen(SimpleNamespace()), 10 ** 6)


if __name__ == '__main__':
    unittest.main()
