"""KOORDINATION>GUI-314 with DEV-Core's PRIO 118b part 2 (c68071adb, d3c9024c7), picked together: the real way of an
auto link's claim (tests/node_e2e_sim.py: D runs PoPT's real port, AX25Conn and ConnectionManager; A sends its first
I-frame with PID 0xCF) ends in the router icon on both sides of the GUI - the connects table (side tab 'Con', from
the snapshot row connection_row: 'router') and the history CONN entry (ROUTER-CONN-IN). Before the claim and when
the engine refuses, the row stays a plain node connection. Calls invented (MD<n>xxx)."""
import unittest
from unittest.mock import patch

import test_conn_hist_claim_router_e2e_r82 as base
from cfg.constant import CLI_TYP_NODE
from core.ui_port.connections_port import connection_row
from gui.gui_classes.table_models import connect_rows
from gui.guiMain import conn_icons
from node_e2e_sim import CALL_A


class _Watching(base._Engine):
    """ the stand-in engine of DEV-Core's test, which also notes the connects-table row at the claim """
    last = None

    def __init__(self, claim):
        super().__init__(claim)
        self.conns, self.before = [], []
        _Watching.last = self

    def claim_auto_link(self, conn, pid, data):
        self.conns.append(conn)
        self.before.append(connection_row(conn, '1', 1)['router'])
        return super().claim_auto_link(conn, pid, data)


def _icon(conn) -> str:
    return connect_rows([connection_row(conn, '1', 1)], now=0)[0][2]


class TestRouterIconBothSides(base.TestClaimRealWay):
    """ DEV-Core's set-up and run; its own tests run in its module, not twice here """
    test_claimed_auto_link_gets_router = test_second_frame_changes_nothing = None
    test_refused_keeps_the_entry = test_plain_text_keeps_the_entry = test_history_tables_have_the_icon = None

    def run_claim(self, claim):
        with patch.object(base, '_Engine', _Watching):
            self._run(claim=claim)
        engine = _Watching.last
        self.assertEqual(len(engine.conns), 1)
        return engine, engine.conns[0]

    def test_claimed_auto_link_router_in_con_tab_and_history(self):
        engine, conn = self.run_claim(True)
        self.assertEqual(engine.before, [False], 'before the claim: a plain connection')
        self.assertTrue(connection_row(conn, '1', 1)['router'])
        self.assertEqual(_icon(conn), conn_icons.ROUTER)
        self.assertEqual(self.memory(), [(CALL_A, 'ROUTER-CONN-IN')])
        self.assertEqual(self.stored(), [(CALL_A, 'ROUTER-CONN-IN')])

    def test_refused_stays_a_node_connection(self):
        _engine, conn = self.run_claim(False)
        self.assertFalse(connection_row(conn, '1', 1)['router'])
        self.assertEqual(_icon(conn), CLI_TYP_NODE)
        self.assertEqual(self.stored(), [(CALL_A, 'NODE-CONN-IN')])


if __name__ == '__main__':
    unittest.main()
