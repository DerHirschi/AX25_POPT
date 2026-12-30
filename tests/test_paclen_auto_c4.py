"""C4 (user 29.12., KOORDINATION>CORE-237, advice AX25>CORE-34): a new direct link without XID raises its PacLen to
the peer's learnt paclen_min - only raising, at most the port's "Auto PacLen up to" (0 = by port kind: radio 236,
IP 256), never with a fixed station or user DB PacLen, a DX mode on the port, a digi path or the switch
db_maint_cfg.peer_paclen_auto (with peer_params) off. XID (later, min) and the DX cap still win. After two repeats of
frames above the own PacLen the link goes back to it. The value comes from the store's memory cache (no DB in the
port thread, R52), filled at the start and by put_link, only with paclen_min seen on at least 2 links.
Counter-check: _paclen_auto_apply without the via_calls check - test_digi_path_not_raised is red. Calls invented."""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  (import order)
from ax25.ax25_l3 import peer_params
from ax25.ax25_ports import port_limits
from tests.test_ax25_l2_two_station_sim import SimConn
from UserDB import peer_params as store_mod
from UserDB.peer_params import PACLEN_CACHE_MAX, PeerParamsStore

NOW = int(time.time())


class _Store:
    def __init__(self, learnt):
        self.learnt = learnt

    def paclen_learned(self, call, port):
        return self.learnt.get((call, port))


def _conn(learnt=236, paclen=128, via=(), port_typ='KISSSER', **port):
    c = SimConn('MD1AAA', 'MD2BBB', incoming=True, paclen=paclen)
    c.via_calls = list(via)
    c._port_cfg.update(dict(parm_PortTyp=port_typ, **port))
    c._stat_cfg = {}
    c.user_db_ent = None
    c._popt_handler = SimpleNamespace(get_peer_params=lambda: _Store({('MD2BBB', 0): learnt}),
                                      get_dx_mode=lambda: None)
    return c


class Apply(unittest.TestCase):
    def setUp(self):
        p = mock.patch.object(peer_params, 'paclen_auto_on', return_value=True)
        self.switch = p.start()
        self.addCleanup(p.stop)

    def test_raised_on_a_direct_link(self):
        from ax25.ax25_l3 import ax25Connection
        c = _conn(learnt=236)
        with mock.patch.object(ax25Connection, 'log_throttled') as log:
            c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 236)
        self.assertIn('PacLen 128 -> 236 (learnt', log.call_args[0][3])
        self.assertEqual(log.call_args[0][2], ('paclen_auto', 'MD2BBB', 0))      # throttled per (call, port)

    def test_never_lowered(self):
        c = _conn(learnt=64, paclen=128)
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)

    def test_cap_by_port_kind_and_set(self):
        c = _conn(learnt=256)                       # radio port: 236 from the factory
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 236)
        c = _conn(learnt=256, port_typ='AXIP')      # IP: 256
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 256)
        c = _conn(learnt=256, parm_PacLen_auto_max=180)
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 180)

    def test_digi_path_not_raised(self):
        c = _conn(learnt=236, via=['MD9DIG'])
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)

    def test_fixed_values_and_dx_mode_win(self):
        c = _conn(learnt=236)
        c._stat_cfg = {'stat_parm_PacLen': 100}
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)
        c = _conn(learnt=236)
        c.user_db_ent = SimpleNamespace(pac_len=90)
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)
        c = _conn(learnt=236)
        c._popt_handler.get_dx_mode = lambda: SimpleNamespace(overlay=lambda port: {'paclen': 64})
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)

    def test_switch_off(self):
        self.switch.return_value = False
        c = _conn(learnt=236)
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)

    def test_no_store_no_value(self):
        c = _conn(learnt=None)
        c._popt_handler = SimpleNamespace(get_dx_mode=lambda: None)
        c._paclen_auto_apply()
        self.assertEqual(c.parm_PacLen, 128)

    def test_xid_still_wins(self):
        c = _conn(learnt=236)
        c._paclen_auto_apply()
        with mock.patch.object(c, 'k_max', return_value=4, create=True):
            c._xid_apply({'n1_rx': 200})
        self.assertEqual(c.parm_PacLen, 200)

    def test_back_after_two_repeats(self):
        c = _conn(learnt=236)
        c._paclen_auto_apply()
        big, small = SimpleNamespace(payload=b'x' * 200), SimpleNamespace(payload=b'x' * 50)
        c._paclen_auto_repeat([small, small])
        c._paclen_auto_repeat([big])
        self.assertEqual(c.parm_PacLen, 236)
        with self.assertLogs('PoPT', 'INFO') as cm:
            c._paclen_auto_repeat([big])
        self.assertEqual(c.parm_PacLen, 128)
        self.assertIn('PacLen 236 -> 128 (repeats)', '\n'.join(cm.output))
        c._paclen_auto_repeat([big, big])           # back for good on this link
        self.assertEqual(c.parm_PacLen, 128)


class Switch(unittest.TestCase):
    def test_with_peer_params(self):
        for cfg, want in (({}, True), ({'peer_paclen_auto': False}, False), ({'peer_params': False}, False)):
            with mock.patch('cfg.popt_config.POPT_CFG.get_db_maint_cfg', return_value=cfg):
                self.assertIs(peer_params.paclen_auto_on(), want, cfg)

    def test_port_cap(self):
        self.assertEqual(port_limits.paclen_auto_max({'parm_PortTyp': 'KISSTCP'}), 236)
        self.assertEqual(port_limits.paclen_auto_max({'parm_PortTyp': 'AXIP'}), 256)
        self.assertEqual(port_limits.paclen_auto_max({'parm_PacLen_auto_max': 10}), port_limits.PACLEN_AUTO_LOW)
        self.assertEqual(port_limits.paclen_auto_max({'parm_PacLen_auto_max': 999}), 256)


class Cache(unittest.TestCase):
    def test_only_seen_on_several_links(self):
        s = PeerParamsStore(None)
        s._paclen_note('md2bbb', 0, 236, 1, NOW)
        self.assertIsNone(s.paclen_learned('MD2BBB', 0))
        s._paclen_note('md2bbb', 0, 236, 2, NOW)
        self.assertEqual(s.paclen_learned('MD2BBB', 0), 236)
        s._paclen_note('MD2BBB', 0, 236, 5, NOW - 200 * 86400)      # older than 180 days: out
        self.assertIsNone(s.paclen_learned('MD2BBB', 0))

    def test_put_link_fills_it(self):
        s = PeerParamsStore(None)
        merged = {'call': 'MD2BBB', 'port': 1, 'paclen_min': 200, 'links': 3, 'last_seen': NOW}
        with mock.patch.object(store_mod, 'normalize', side_effect=lambda r: r), \
                mock.patch.object(store_mod, 'merge_records', return_value=merged), \
                mock.patch.object(PeerParamsStore, 'get', return_value=None), \
                mock.patch.object(PeerParamsStore, '_call', return_value=1):
            s.put_link({'call': 'MD2BBB', 'port': 1})
        self.assertEqual(s.paclen_learned('MD2BBB', 1), 200)

    def test_capped(self):
        s = PeerParamsStore(None)
        with mock.patch.object(store_mod, 'PACLEN_CACHE_MAX', 3):
            for i in range(5):
                s._paclen_note(f'MD{i}ABC', 0, 200, 2, NOW)
        self.assertEqual(len(s._paclen), 3)
        self.assertIsNone(s.paclen_learned('MD0ABC', 0))            # the oldest went
        self.assertEqual(s.paclen_learned('MD4ABC', 0), 200)
        self.assertEqual(PACLEN_CACHE_MAX, 20000)

    def test_fill_from_a_real_table(self):
        from tests.db_fixtures import make_memory_db
        from sql_db.db_peer_params import peer_params_tables
        db = make_memory_db(with_data=False)
        for ddl in peer_params_tables(False).values():
            db.db.conn.execute(ddl)
        db.db.conn.commit()
        rows = [dict(callsign='MD2BBB', port_id=0, ver=1, first_seen=NOW, last_seen=NOW, links=3, paclen_min=236,
                     data='{}'),
                dict(callsign='MD3CCC', port_id=0, ver=1, first_seen=NOW, last_seen=NOW, links=1, paclen_min=236,
                     data='{}')]
        db.peer_params_put(rows)
        s = PeerParamsStore(db)
        self.assertEqual(s.paclen_fill(), 1)
        self.assertEqual(s.paclen_learned('MD2BBB', 0), 236)
        self.assertIsNone(s.paclen_learned('MD3CCC', 0))            # one link only


if __name__ == '__main__':
    unittest.main()
