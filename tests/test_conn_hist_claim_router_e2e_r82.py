"""
PRIO 118b part 2 (R82, KOORDINATION>CORE-255 / 460): the real way of the claim. Station A connects to the NODE
station of D (tests/node_e2e_sim.py: D runs PoPT's real port, AX25Conn and ConnectionManager); D writes the CONN
entry of the history with the normal icon (NODE-CONN-IN). Then A sends its first I-frame with PID 0xCF (NET/ROM, an
auto link as TNN L4AUTO): AX25Conn._claim_auto_link asks the routing engine, it claims the link - and the same
entry gets ROUTER-CONN-IN, in memory and in the stored row of a real SQLite database (MH conn_hist_task), so the
history tables show the router icon (gui/guiMain/conn_icons.history_images has the key).
Counter-checks: a link the engine refuses and plain text keep NODE-CONN-IN. Replaced: the routing engine (a
stand-in that claims or refuses), the rest of D's MH list (the simulation's table). Calls invented (MD<n>xxx).
"""
import os
import unittest
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25Statistics
from ax25.ax25_util.ax25Statistics import MH
from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin
from db_close_helper import close_sql  # noqa: E402
from node_e2e_sim import CALL_A, NodeSim

NETROM = 0xCF
NODES_BC = b'\xff' + b'MD4NOD'.ljust(6)         # a NODES broadcast head: what an auto link sends first


class _Link:
    """ the routing link the engine gives a claimed connection (on_l3_frame takes the frames) """

    def __init__(self):
        self.frames = []

    def on_l3_frame(self, conn, pid, data):
        self.frames.append((pid, bytes(data)))

    def __getattr__(self, name):
        return lambda *a, **kw: None


class _Engine:
    def __init__(self, claim):
        self.enabled = True
        self.node_call = 'MD2NOD'
        self.claim = claim
        self.link = _Link()
        self.asked = []

    def digi_route(self, call):
        return None

    def claim_incoming_link(self, conn):
        return None                 # no neighbour of that call: not claimed at the connect

    def claim_auto_link(self, conn, pid, data):
        self.asked.append((conn.to_call_str, pid))
        return self.link if self.claim else False


class _HistMH:
    """ D's MH list: the connection history of the real MH (SQLite), the rest from the simulation's table """

    def __init__(self, real, sim_mh):
        self._real, self._sim = real, sim_mh

    def __getattr__(self, name):
        if name.startswith('conn_hist') or name in ('add_conn_hist', 'get_conn_hist'):
            return getattr(self._real, name)
        return getattr(self._sim, name)


class TestClaimRealWay(TmpDataDirMixin, unittest.TestCase):
    def setUp(self):
        super().setUp()
        for target in (db_main, ax25Statistics):
            quiet = patch.object(target, 'logger')
            quiet.start()
            self.addCleanup(quiet.stop)
        with patch.object(db_main, 'MYSQL', False):
            self.sql = SQL_Database(port_handler=None)
        self.assertIsNotNone(self.sql.db)
        p = patch.object(ax25Statistics, 'POPT_CFG', MagicMock())
        p.start()
        self.addCleanup(p.stop)
        self.mh = MH.__new__(MH)
        self.mh._init_conn_hist_state([])
        self.mh._init_conn_hist_db(self.sql)

    def tearDown(self):
        close_sql(self.sql)
        super().tearDown()

    def stored(self):
        self.mh.conn_hist_task(force=True)
        return [(e['from_call'], e['image_typ']) for _id, e in self.sql.conn_hist_page(limit=50)]

    def memory(self):
        return [(e['from_call'], e['image_typ']) for e in self.mh.get_conn_hist()]

    def _run(self, claim, pid=NETROM, data=NODES_BC):
        sim = NodeSim(mode='node')
        self.addCleanup(sim.close)
        engine = _Engine(claim)
        sim.handler.get_routing_engine.return_value = engine
        sim.handler.get_MH = _HistMH(self.mh, sim.handler.get_MH)
        self.assertTrue(sim.run_until(sim.a_up, max_s=60))
        sim.run_for(3)
        self.assertEqual(self.stored(), [(CALL_A, 'NODE-CONN-IN')], 'the CONN entry with the normal icon')
        gen = self.mh._conn_hist_gen
        sim.a._tx_buf_l3.append((pid, data))
        self.assertTrue(sim.run_until(lambda: not sim.a._tx_buf_l3 and not sim.a.tx_buf_unACK, max_s=30))
        sim.run_for(3)
        return sim, engine, gen

    def test_claimed_auto_link_gets_router(self):
        sim, engine, gen = self._run(claim=True)
        self.assertEqual(engine.asked, [(CALL_A, NETROM)])
        self.assertEqual(engine.link.frames, [(NETROM, NODES_BC)], 'the frame went to the routing link')
        self.assertEqual(self.memory(), [(CALL_A, 'ROUTER-CONN-IN')])
        self.assertEqual(self.stored(), [(CALL_A, 'ROUTER-CONN-IN')], 'the stored row: UPDATE')
        self.assertGreater(self.mh._conn_hist_gen, gen, 'the GUI tables read again')
        self.assertEqual(sim.errors.lines, [])

    def test_second_frame_changes_nothing(self):
        sim, engine, _gen = self._run(claim=True)
        gen = self.mh._conn_hist_gen
        sim.a._tx_buf_l3.append((NETROM, NODES_BC))
        self.assertTrue(sim.run_until(lambda: len(engine.link.frames) >= 2, max_s=30))
        self.assertEqual(engine.asked, [(CALL_A, NETROM)], 'claimed once')
        self.assertEqual(self.mh._conn_hist_gen, gen)
        self.assertEqual(self.stored(), [(CALL_A, 'ROUTER-CONN-IN')])

    def test_refused_keeps_the_entry(self):
        _sim, engine, gen = self._run(claim=False)
        self.assertEqual(engine.asked, [(CALL_A, NETROM)])
        self.assertEqual(self.stored(), [(CALL_A, 'NODE-CONN-IN')])
        self.assertEqual(self.mh._conn_hist_gen, gen)

    def test_plain_text_keeps_the_entry(self):
        _sim, engine, gen = self._run(claim=True, pid=0xF0, data=b'hallo\r')
        self.assertEqual(engine.asked, [], 'text is never a claim')
        self.assertEqual(self.stored(), [(CALL_A, 'NODE-CONN-IN')])

    def test_history_tables_have_the_icon(self):
        from cfg.constant import CFG_aprs_icon_path, CFG_gui_conn_hist_path
        from gui.guiMain.conn_icons import history_images
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))      # TmpDataDirMixin: another cwd
        hist, aprs = (p if os.path.isabs(p) else os.path.join(root, p)
                      for p in (CFG_gui_conn_hist_path, CFG_aprs_icon_path))
        self.assertIn('ROUTER-CONN-IN', history_images(hist, aprs))


if __name__ == '__main__':
    unittest.main()
