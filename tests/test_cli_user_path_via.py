import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
User report (KOORDINATION>CLI, base r37): our station connects on port 0 to a foreign node, the user
connects back from there to another call of ours. The L2 connection MD4XXX-2 via <node>* ends here, at
the node CLI. The system schema showed 'P0 -> DIGI' and 'User 0': cli_user_collect._path() set 'digi'
for the via calls of the other station. Now the path goes port -> host -> cli and the user counts.
Real AX25Conn (SimConn of the two-station simulation), invented calls. Rows of our own DIGI keep
'digi' (_digi_rows, test_cli_user_cmd.test_gui_fields).
"""
import unittest
from types import SimpleNamespace

from cli import cli_user_collect as C
from gui.schema import model as m
from gui.schema import sources as src
from test_ax25_l2_two_station_sim import SimConn

PORTS = [{'id': 0, 'typ': 'KISSTCP', 'name': 'P0'}, {'id': 1, 'typ': 'KISSTCP', 'name': 'P1'}]


def incoming_via(via=('MD2NOD',), cli_name='NODE'):
    conn = SimConn('MD1WIR', 'MD4XXX-2', incoming=True)
    conn.via_calls = list(via)
    conn.cli = SimpleNamespace(cli_name=cli_name)
    return conn


def schema(rows):
    return m.build_view({'ports': PORTS, 'host': {'running': True},
                         'conns': [src.conn_input(r, set()) for r in rows]})


class TestViaIsNotOurDigi(unittest.TestCase):

    def test_conn_row_path(self):
        row = C.conn_row(incoming_via())
        self.assertEqual(row['digis'], ['MD2NOD'])          # the via way stays visible
        self.assertEqual(row['path'], ['port:0'])
        self.assertNotIn('digi', row['path'])
        self.assertFalse(row.get('digi', False))

    def test_schema_ends_at_cli_and_counts(self):
        view = schema([C.conn_row(incoming_via())])
        self.assertEqual(view.conns[0].path, ['port:0', 'host', 'cli'])
        self.assertEqual(view.nodes['cli'].lines, ['sy_users 1'])
        self.assertEqual(view.nodes['cli'].state, m.ACTIVE)

    def test_linked_hop_with_via(self):
        # the user links on from here to port 1 via a digipeater: still no 'digi' on our side
        user = incoming_via()
        down = SimConn('MD1WIR', 'MD5ZZZ', incoming=False)
        down.own_port = SimpleNamespace(port_id=1)
        down.port_id = 1
        down.via_calls = ['MD3DIG']
        user.LINK_Connection, down.LINK_Connection = down, user
        self.assertEqual(C.conn_row(user)['path'], ['port:0', 'port:1'])


if __name__ == '__main__':
    unittest.main()
