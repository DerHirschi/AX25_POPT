"""MCast server state for the system schema and the statistics provider 'mcast' (M4).

Contract MULTICAST>GUI-1: ax25Multicast.mcast_snapshot() -> new plain dict, numbers only (no addresses, no
calls), counters since start; the provider adds a sysop member table with masked hosts.
Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import os
import subprocess
import sys
import time
import unittest
from types import SimpleNamespace

from ax25.ax25Error import AX25DeviceERROR
from ax25.ax25_ports.mcast import stat_provider
from core.statistics.hub import DEFAULT_PROVIDERS, StatisticsHub
from tests.mcast_fake import IP_A, IP_B, IP_C, IP_D, SERVER_CALL, McastEnv, make_frame, mcast_cfg

KEYS = {'active', 'members', 'members_active', 'learned', 'channels', 'rx_pkts', 'tx_pkts', 'dups', 'spoofed',
        'notices', 'ts'}
MEMBERS = {'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095), 'MD4DDD': (IP_D, 10096)}
CHANNELS = {0: ['MD1AAA', 'MD2BBB', 'MD3CCC'], 1: ['MD4DDD']}
NOW_P = (time.time() - 3600, None)      # period up to now (end None = now)
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class SnapshotBase(McastEnv):
    def setUp(self):
        self.make_server(mcast_cfg(members=MEMBERS, channels=CHANNELS))
        for call in ('MD1AAA', 'MD2BBB', 'MD4DDD'):
            self.srv._set_member_timeout(call)
        self.srv._mcast_member_timeout['MD3CCC'] = 0   # never heard (start grants a short init time to all)


class TestSnapshotContract(SnapshotBase):
    def test_keys_and_counts(self):
        snap = self.srv.mcast_snapshot()
        self.assertTrue(KEYS.issubset(snap))
        self.assertTrue(snap['active'])
        self.assertEqual(snap['members'], 4)
        self.assertEqual(snap['members_active'], 3)
        self.assertEqual(snap['learned'], 0)
        self.assertEqual(snap['channels'], {0: 3, 1: 1})
        for key in ('rx_pkts', 'tx_pkts', 'dups', 'spoofed', 'notices'):
            self.assertEqual(snap[key], 0, key)
        self.assertAlmostEqual(snap['ts'], time.time(), delta=5)

    def test_timed_out_member_not_active(self):
        self.srv._mcast_member_timeout['MD1AAA'] = time.time() - 61 * 60    # default timeout 60 min
        self.assertEqual(self.srv.mcast_snapshot()['members_active'], 2)

    def test_no_addresses_and_no_calls(self):
        self.rx(make_frame('MD7NEW', IP_D, 10099, to_call=SERVER_CALL))   # learned non-member
        snap = self.srv.mcast_snapshot()
        snap.pop('ts', None)    # the timestamp may contain digits like '1009' (port) by chance
        text = repr(snap)
        for secret in (IP_A, IP_B, IP_C, IP_D, '1009', 'MD1AAA', 'MD7NEW', SERVER_CALL, 'host-'):
            self.assertNotIn(secret, text)

    def test_new_dict_each_call(self):
        first = self.srv.mcast_snapshot()
        first['channels'][0] = 99
        first['members'] = -1
        second = self.srv.mcast_snapshot()
        self.assertIsNot(first, second)
        self.assertEqual(second['channels'][0], 3)
        self.assertEqual(second['members'], 4)

    def test_values_are_plain(self):
        snap = self.srv.mcast_snapshot()
        for key, val in snap.items():
            self.assertIn(type(val), (bool, int, float, dict), key)
        for ch_id, n in snap['channels'].items():
            self.assertIs(type(n), int)


class TestSnapshotCounters(SnapshotBase):
    def test_member_frame_counts_rx_and_copies(self):
        self.rx(make_frame('MD1AAA', IP_A, 10093, payload='x'))
        snap = self.srv.mcast_snapshot()
        self.assertEqual(snap['rx_pkts'], 1)
        self.assertEqual(snap['tx_pkts'], len(self.port.tx))
        self.assertEqual(snap['tx_pkts'], 1)                # MD2BBB heard, MD3CCC never, MD4DDD other channel

    def test_non_member_notice_and_learned(self):
        self.rx(make_frame('MD7NEW', IP_D, 10099, to_call=SERVER_CALL))
        snap = self.srv.mcast_snapshot()
        self.assertEqual(snap['rx_pkts'], 1)
        self.assertEqual(snap['notices'], 1)
        self.assertEqual(snap['learned'], 1)
        self.assertEqual(snap['tx_pkts'], 0)                # a notice is no forwarded copy

    def test_notice_cooldown_not_counted_twice(self):
        for _ in range(3):
            self.rx(make_frame('MD7NEW', IP_D, 10099, to_call=SERVER_CALL))
        snap = self.srv.mcast_snapshot()
        self.assertEqual(snap['rx_pkts'], 3)
        self.assertEqual(snap['notices'], 1)

    def test_spoofed_counted(self):
        self.srv.set_member_ip('MD1AAA', (IP_A, 10093), fixed=True)
        self.rx(make_frame('MD1AAA', IP_C, 10093))
        snap = self.srv.mcast_snapshot()
        self.assertEqual(snap['spoofed'], 1)
        self.assertEqual(snap['tx_pkts'], 0)

    def test_tx_error_counts_only_sent_copies(self):
        self.srv._set_member_timeout('MD3CCC')
        sent = []

        def tx(frame):
            if sent:
                raise AX25DeviceERROR('test')
            sent.append(frame)
        self.port.tx_multicast = tx
        self.rx(make_frame('MD1AAA', IP_A, 10093))
        self.assertEqual(self.srv.mcast_snapshot()['tx_pkts'], 1)

    def test_own_frame_feed_counts_tx(self):
        self.srv._mcast_channels[1]._ch_conf['ch_rx_feed'] = True
        frame = make_frame('MD1OWN', IP_A, 10093, payload='own')
        self.srv.mcast_tx(frame)
        self.assertEqual(self.srv.mcast_snapshot()['tx_pkts'], 1)      # MD4DDD in channel 1


class TestSnapshotDups(SnapshotBase):
    anti_spam = 2

    def test_dup_counted(self):
        frame = make_frame('MD1AAA', IP_A, 10093, payload='same')
        self.rx(frame)
        self.rx(make_frame('MD1AAA', IP_A, 10093, payload='same'))
        snap = self.srv.mcast_snapshot()
        self.assertEqual(snap['dups'], 1)
        self.assertEqual(snap['rx_pkts'], 2)
        self.assertEqual(snap['tx_pkts'], 1)


class TestSnapshotInactive(McastEnv):
    def test_without_server_call(self):
        self.make_server(mcast_cfg(members=MEMBERS, channels=CHANNELS, server_call=''))
        snap = self.srv.mcast_snapshot()
        self.assertFalse(snap['active'])
        self.assertEqual(snap['members'], 4)

    def test_without_port(self):
        self.make_server(mcast_cfg(members=MEMBERS, channels=CHANNELS), port=False)
        self.assertFalse(self.srv.mcast_snapshot()['active'])


class TestRows(SnapshotBase):
    def test_member_rows_host_plain(self):
        """ R83 point 6: the host plain at the source (the statistics facade masks it for a remote client without
        standing, the system schema drops it); the snapshot further down still has no address """
        self.srv.set_member_ip('MD2BBB', (IP_B, 10094), fixed=True)
        rows = {r['call']: r for r in self.srv.mcast_member_rows()}
        self.assertEqual(set(rows), set(MEMBERS))
        self.assertEqual(rows['MD1AAA']['host'], IP_A)
        self.assertEqual(rows['MD2BBB']['host'], IP_B)
        self.assertTrue(rows['MD1AAA']['active'])
        self.assertFalse(rows['MD3CCC']['active'])
        self.assertIsNone(rows['MD3CCC']['idle_s'])
        self.assertTrue(rows['MD2BBB']['fixed'])
        self.assertEqual(rows['MD4DDD']['ch_id'], 1)

    def test_channel_rows(self):
        rows = {r['ch_id']: r for r in self.srv.mcast_channel_rows()}
        self.assertEqual(rows[0]['members'], 3)
        self.assertEqual(rows[0]['active'], 2)
        self.assertEqual(rows[0]['name'], 'CH0')
        self.assertFalse(rows[1]['rx_feed'])


class TestProvider(SnapshotBase):
    def setUp(self):
        super().setUp()
        self.prov = stat_provider.make(SimpleNamespace(get_mcast_server=lambda: self.srv))

    def test_available(self):
        self.assertEqual(self.prov.available(), (True, ''))
        self.assertFalse(self.prov.public)

    def test_inactive_and_missing_server(self):
        self.srv._mcast_server_call = ''
        self.assertEqual(self.prov.available(), (False, 'stat_mcast_inactive'))
        none = stat_provider.McastStatProvider(get_server=lambda: None)
        self.assertEqual(none.available(), (False, 'stat_mcast_no_server'))
        self.assertIsNone(none.snapshot())
        self.assertEqual(none.kpis(*NOW_P), [])
        self.assertIsNone(none.table('channels', *NOW_P))

    def test_past_period_gives_no_data(self):
        now = time.time()
        self.assertEqual(self.prov.kpis(now - 7200, now - 3600), [])
        self.assertIsNone(self.prov.table('channels', now - 7200, now - 3600))
        self.assertIsNone(self.prov.table('members', now - 7200, now - 3600))
        self.assertTrue(self.prov.kpis(now - 3600, now - 60))         # within NOW_SLACK: still now
        self.assertTrue(self.prov.kpis(now - 3600, now + 600))
        self.assertIsNotNone(self.prov.snapshot())                     # snapshot has no period

    def test_make_without_core(self):
        self.assertIsNone(stat_provider.make(None))
        self.assertIsNone(stat_provider.make(SimpleNamespace()))

    def test_kpis(self):
        kpis = {k.id: k for k in self.prov.kpis(*NOW_P)}
        self.assertEqual(kpis['members_active'].value, 3.0)
        self.assertEqual(kpis['members'].value, 4.0)
        self.assertEqual(kpis['learned'].value, 0.0)

    def test_snapshot_state_is_contract(self):
        snap = self.prov.snapshot()
        self.assertTrue(KEYS.issubset(snap.state['mcast']))
        self.assertEqual(snap.tables[0].table_id, 'channels')
        snap.to_dict()                                      # JSON-ready dataclass

    def test_tables(self):
        ch = self.prov.table('channels', *NOW_P)
        self.assertEqual([r[0] for r in ch.rows], [0, 1])
        # R83 (user): no total row - the boxes show the same sums (members, active members)
        self.assertIsNone(ch.total)
        kpis = {k.id: k.value for k in self.prov.kpis(*NOW_P)}
        self.assertEqual((sum(r[2] for r in ch.rows), sum(r[3] for r in ch.rows)),
                         (kpis['members'], kpis['members_active']))
        members = self.prov.table('members', *NOW_P, limit=2)
        self.assertEqual([r[0] for r in members.rows], ['MD1AAA', 'MD2BBB'])
        self.assertEqual(members.rows[0][5], IP_A)                  # R83 point 6: plain, the facade masks
        self.assertIsNone(self.prov.table('nope', *NOW_P))
        ids = {t.id for t in self.prov.tables()}
        self.assertEqual(ids, {'channels', 'members'})
        self.assertTrue(all(not t.public for t in self.prov.tables()))

    def test_describe_refs_exist(self):
        desc = self.prov.describe()
        tables = {t['id'] for t in desc['tables']}
        kpis = {k.id for k in self.prov.kpis(*NOW_P)}
        for view in desc['views']:
            for panel in view['panels']:
                for ref in panel['refs']:
                    self.assertIn(ref, tables | kpis)

    def test_through_hub(self):
        core = SimpleNamespace(get_mcast_server=lambda: self.srv)
        hub = StatisticsHub(core, factories=['ax25.ax25_ports.mcast.stat_provider:make'])
        info = {p['id']: p for p in hub.providers()}
        self.assertTrue(info['mcast']['available'])
        self.assertEqual(hub.snapshot('mcast').state['mcast']['members'], 4)

    def test_mock_core_does_not_break(self):
        from unittest import mock
        prov = stat_provider.make(mock.MagicMock())
        self.assertFalse(prov.available()[0])
        self.assertEqual(prov.kpis(*NOW_P), [])
        self.assertIsNone(prov.snapshot())

    def test_registered_by_default(self):
        self.assertIn('ax25.ax25_ports.mcast.stat_provider:make', DEFAULT_PROVIDERS)


class TestProviderTexts(unittest.TestCase):
    """ every string key the provider uses exists in STR_TABLE (DE, EN, NL filled, all languages present) """

    def _used_keys(self):
        import re
        with open(stat_provider.__file__, encoding='utf-8') as f:
            src = f.read()
        return set(re.findall(r"'(stat_[a-z0-9_]+)'", src))

    def test_all_keys_exist(self):
        from cfg.string_tab import STR_TABLE
        keys = self._used_keys()
        self.assertGreaterEqual(len(keys), 19)
        prov = stat_provider.McastStatProvider(get_server=lambda: None)
        desc = prov.describe()
        keys |= {desc['title_key'], prov.available()[1]}
        keys |= {v['title_key'] for v in desc['views']} | {t['title_key'] for t in desc['tables']}
        keys |= {c['title_key'] for t in desc['tables'] for c in t['columns']}
        keys |= {k.title_key for k in stat_provider.McastStatProvider._kpis({})}
        lengths = {len(row) for row in STR_TABLE.values()}
        for key in sorted(keys):
            self.assertIn(key, STR_TABLE, key)
            row = STR_TABLE[key]
            self.assertIn(len(row), lengths, key)
            for lang in (0, 1, 2):
                self.assertTrue(row[lang], (key, lang))

    # (key, language index) whose correct translation is the English word (loan words such as 'Host');
    # list them here instead of choosing another word (DEV-Statistik, STATISTIK>MULTICAST-5)
    # 'Host' is the term in these languages too (R83 point 6: '(masked)' dropped from the title)
    SAME_AS_EN = frozenset(('stat_c_mcast_host', lang) for lang in (2, 4, 5, 6, 7, 10))

    def test_all_languages_translated(self):
        """ PRIO 7 (M4 texts): every language of STR_TABLE has its own text, none falls back to English
            (index 1) unless listed in SAME_AS_EN. Order DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP. """
        from cfg.string_tab import STR_TABLE
        from cfg.string_tab_stat import _MCAST
        self.assertGreaterEqual(len(_MCAST), 20)
        self.assertTrue(self._used_keys() <= set(_MCAST) | {'stat_area_mcast'})
        for key in sorted(_MCAST):
            row = STR_TABLE[key]
            self.assertEqual(len(row), 11, key)
            for lang in range(len(row)):
                self.assertTrue(str(row[lang]).strip(), (key, lang))
            for lang in range(2, len(row)):
                if (key, lang) not in self.SAME_AS_EN:
                    self.assertNotEqual(row[lang], row[1], (key, lang))


class TestTkFree(unittest.TestCase):
    def test_provider_import_without_tk(self):
        code = ('import sys; import ax25.ax25_ports.mcast.stat_provider; '
                'sys.exit(1 if any(m == "tkinter" or m.startswith("gui") for m in sys.modules) else 0)')
        res = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, timeout=60)
        self.assertEqual(res.returncode, 0, res.stderr.decode(errors='replace')[-500:])


if __name__ == '__main__':
    unittest.main()
