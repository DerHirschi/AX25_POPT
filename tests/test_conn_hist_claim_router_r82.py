"""
PRIO 118b part 2 (R82, KOORDINATION>CORE-255, analysis GUI>KOORDINATION-587 2): an auto link (TNN L4AUTO) is
claimed as a node interlink with its first I-frame - after its CONN entry of the connection history was made with
the normal icon. At the claim that entry gets ROUTER: in memory, in the stored row (UPDATE by the UNIQUE key), the
GUI tables read again (gen), local and over the UI port (mh.conn_hist). Once per connection; an entry gone
meanwhile (rotation, delete) is no error. A neighbour claimed at the connect keeps its entry as it is.
MH on a real SQLite database in a temporary data/ directory (as test_mh_conn_hist). Calls invented (MD<n>xxx).
"""
import inspect
import unittest
from datetime import datetime
from types import MethodType, SimpleNamespace
from unittest.mock import MagicMock, patch

from ax25.ax25_util import ax25Statistics
from ax25.ax25_util.ax25Statistics import MH
from cfg.default_config import getNew_ConnHistory_struc
from sql_db import db_main
from sql_db.db_main import SQL_Database

from cfg_tmpdir import TmpDataDirMixin
from db_close_helper import close_sql  # noqa: E402

T0 = datetime(2026, 12, 30, 8, 15, 0, 250000)


def conn_ent(image='NODE-CONN-IN', call='MD2NOD', ch=4, port=1):
    return getNew_ConnHistory_struc(
        ch_id=ch, port_id=port, from_call=call, own_call='MD1OWN', via=[], locator='', distance=-1, typ='NODE',
        conn_incoming=True, time=T0, disco=False, inter_connect=False, duration=0, tx_bytes_n=0, rx_bytes_n=0,
        tx_pack_n=0, rx_pack_n=0, image_typ=image)


class _DBCase(TmpDataDirMixin, unittest.TestCase):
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
        return [e['image_typ'] for _id, e in self.sql.conn_hist_page(limit=50)]


class TestStore(_DBCase):
    def test_written_entry_gets_router_by_update(self):
        e = conn_ent()
        self.mh.add_conn_hist(e)
        self.mh.conn_hist_task(force=True)
        self.assertEqual(self.stored(), ['NODE-CONN-IN'])
        gen0 = self.mh.get_conn_hist_seq(0)[0]
        self.assertTrue(self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN'))
        gen, _nxt, mem = self.mh.get_conn_hist_seq(0)
        self.assertEqual((gen, mem[0]['image_typ']), (gen0 + 1, 'ROUTER-CONN-IN'))   # memory and gen at once
        self.assertEqual(self.stored(), ['NODE-CONN-IN'])                 # the row: in the tasker
        self.mh.conn_hist_task(force=True)
        self.assertEqual(self.stored(), ['ROUTER-CONN-IN'])
        self.assertEqual(self.sql.conn_hist_count(), 1)                   # changed, not added

    def test_entry_not_written_yet_goes_in_with_router(self):
        e = conn_ent()
        self.mh.add_conn_hist(e)
        self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN')
        self.mh.conn_hist_task(force=True)
        self.assertEqual(self.stored(), ['ROUTER-CONN-IN'])
        self.assertEqual(self.sql.conn_hist_count(), 1)

    def test_entry_gone_is_no_error(self):
        e = conn_ent()
        self.mh.add_conn_hist(e)
        self.mh.conn_hist_task(force=True)
        self.sql.conn_hist_delete_all()                                   # rotation / the sysop's delete
        self.assertTrue(self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN'))
        with patch.object(ax25Statistics, 'log_throttled') as logged:
            self.mh.conn_hist_task(force=True)
        logged.assert_not_called()
        self.assertEqual(self.sql.conn_hist_count(), 0)
        self.assertIs(self.sql.conn_hist_set_image_typ(e, 'ROUTER-CONN-IN'), True)     # 0 rows, ran

    def test_only_its_own_row(self):
        """ the UNIQUE key: the DISCO entry of the same QSO (same time, port, channel, call) stays """
        e, d = conn_ent(), dict(conn_ent(image='ROUTER-DISCO-IN'), disco=True)
        other = conn_ent(call='MD3OTH', image='NODE-CONN-IN')
        for x in (e, d, other):
            self.mh.add_conn_hist(x)
        self.mh.conn_hist_task(force=True)
        self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN')
        self.mh.conn_hist_task(force=True)
        got = sorted((x['from_call'], x['disco'], x['image_typ']) for _i, x in self.sql.conn_hist_page(limit=50))
        self.assertEqual(got, [('MD2NOD', False, 'ROUTER-CONN-IN'), ('MD2NOD', True, 'ROUTER-DISCO-IN'),
                               ('MD3OTH', False, 'NODE-CONN-IN')])

    def test_same_value_changes_nothing(self):
        e = conn_ent(image='ROUTER-CONN-IN')
        self.mh.add_conn_hist(e)
        gen0 = self.mh.get_conn_hist_seq(0)[0]
        self.assertFalse(self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN'))
        self.assertEqual(self.mh.get_conn_hist_seq(0)[0], gen0)
        self.assertEqual(self.mh._conn_hist_updates, [])

    def test_without_database_memory_only(self):
        mh = MH.__new__(MH)
        mh._init_conn_hist_state([])
        e = conn_ent()
        mh.add_conn_hist(e)
        self.assertTrue(mh.conn_hist_set_image(e, 'ROUTER-CONN-IN'))
        self.assertEqual(mh.get_conn_hist()[0]['image_typ'], 'ROUTER-CONN-IN')
        self.assertEqual(mh._conn_hist_updates, [])

    def test_remote_gui_stream_reads_again(self):
        """ the UI port's mh.conn_hist (local window and remote GUI): a new gen, the entry with ROUTER """
        from ax25.ax25_util.mh_ui_port import _conn_hist
        e = conn_ent()
        self.mh.add_conn_hist(e)
        core = SimpleNamespace(get_mh=lambda: self.mh)
        first = _conn_hist(core, 0)
        self.mh.conn_hist_set_image(e, 'ROUTER-CONN-IN')
        again = _conn_hist(core, first['seq'])
        self.assertEqual(again['gen'], first['gen'] + 1)                  # the reader starts from 0 again
        self.assertEqual(_conn_hist(core, 0)['entries'][0]['image_typ'], 'ROUTER-CONN-IN')


class _MH:
    def __init__(self):
        self.calls = []

    def conn_hist_set_image(self, ent, image_typ):
        self.calls.append((ent['image_typ'], image_typ))
        ent['image_typ'] = image_typ
        return True


def _cm(mh):
    from core.connection_manager import ConnectionManager
    cm = ConnectionManager.__new__(ConnectionManager)
    cm._mh = lambda: mh
    return cm


class TestClaimed(unittest.TestCase):
    def test_auto_link_once(self):
        mh = _MH()
        conn = SimpleNamespace(uid='u1', hist_conn_ent=conn_ent())
        cm = _cm(mh)
        self.assertTrue(cm.conn_hist_claimed(conn))
        self.assertFalse(cm.conn_hist_claimed(conn))
        self.assertEqual(mh.calls, [('NODE-CONN-IN', 'ROUTER-CONN-IN')])
        out = SimpleNamespace(uid='u2', hist_conn_ent=conn_ent(image='USER-CONN-OUT'))
        cm.conn_hist_claimed(out)
        self.assertEqual(out.hist_conn_ent['image_typ'], 'ROUTER-CONN-OUT')

    def test_neighbour_claimed_at_connect_unchanged(self):
        mh = _MH()
        conn = SimpleNamespace(uid='u1', hist_conn_ent=conn_ent(image='ROUTER-CONN-IN'))
        self.assertFalse(_cm(mh).conn_hist_claimed(conn))
        self.assertEqual(mh.calls, [])

    def test_no_entry_and_errors(self):
        self.assertFalse(_cm(_MH()).conn_hist_claimed(SimpleNamespace(uid='u')))
        broken = SimpleNamespace(conn_hist_set_image=MagicMock(side_effect=RuntimeError('db')))
        from core import connection_manager as cm_mod
        with patch.object(cm_mod, 'log_throttled') as logged:
            self.assertFalse(_cm(broken).conn_hist_claimed(SimpleNamespace(uid='u', hist_conn_ent=conn_ent())))
        logged.assert_called_once()

    def test_accept_keeps_the_conn_entry(self):
        from core.connection_manager import ConnectionManager
        src = inspect.getsource(ConnectionManager.accept_new_connection)
        self.assertIn('connection.hist_conn_ent = self.update_conn_history(connection, disco=False)', src)
        self.assertIn('return his_ent', inspect.getsource(ConnectionManager.update_conn_history))


class TestClaimPoints(unittest.TestCase):
    def test_claim_auto_link_marks_the_history(self):
        from ax25.ax25_l3.ax25Connection import AX25Conn
        marked = []
        engine = SimpleNamespace(claim_auto_link=lambda conn, pid, data: 'engine')
        cm = SimpleNamespace(conn_hist_claimed=marked.append)
        conn = SimpleNamespace(uid='u', l3_link=None,
                               _popt_handler=SimpleNamespace(get_routing_engine=lambda: engine, connection_manager=cm))
        conn.hist_claimed = MethodType(AX25Conn.hist_claimed, conn)
        self.assertEqual(AX25Conn._claim_auto_link(conn, 0xCF, b'x'), 'engine')
        self.assertEqual(marked, [conn])
        engine.claim_auto_link = lambda conn, pid, data: False          # refused: no mark
        AX25Conn._claim_auto_link(conn, 0xCF, b'x')
        self.assertEqual(marked, [conn])

    def test_recheck_marks_the_history(self):
        """ a refused neighbour decided again after a config change (_auto_recheck) is claimed there """
        from core.routing.engine import RoutingEngine
        src = inspect.getsource(RoutingEngine._auto_recheck)
        self.assertLess(src.index("getattr(conn, 'hist_claimed'"), src.index('self._link_up(conn)'))


if __name__ == '__main__':
    unittest.main()
