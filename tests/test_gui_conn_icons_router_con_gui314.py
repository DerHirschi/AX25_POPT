"""KOORDINATION>GUI-314 (PRIO 118 b, user 30.12. with a screenshot of the live station): in the side tab 'Con'
(connects table) node interlinks looked like plain connections - PRIO 118 had given the router icon (APRS 0-39)
to the history tables only. Now the snapshot 'connections' carries 'router' (an AX25Conn with l3_link and no L4
circuit), also for the remote GUI, and side_icon_key shows ROUTER. An L4 / local link keeps LINK, a forward
session (BOX / FWD) and a pipe their own icons, a digipeater link DIGI. Invented calls (MD<n>xxx) only."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace

from cfg.constant import CLI_TYP_BOX, CLI_TYP_DIGI, CLI_TYP_NODE, CLI_TYP_PIPE, CLI_TYP_SYSOP, CLI_TYP_TASK_FWD
from gui.guiMain import conn_icons as ci


def _conn(**kw):
    base = dict(to_call_str='MD2NOD', my_call_str='MD1ABC', port_id=1, cli_type=CLI_TYP_NODE, is_link=False,
                pipe=None, noty_bell=False, time_start=None)
    base.update(kw)
    return SimpleNamespace(**base)


class TestSnapshotField(unittest.TestCase):
    def row(self, conn):
        from core.ui_port.connections_port import connection_row
        return connection_row(conn, '1', 1)

    def test_router_flag(self):
        self.assertTrue(self.row(_conn(l3_link=SimpleNamespace()))['router'])
        self.assertFalse(self.row(_conn())['router'])
        self.assertFalse(self.row(_conn(l3_link=None))['router'])
        l4 = _conn(l3_link=SimpleNamespace(), circuit=object())     # an L4 session is a LINK, not the router
        self.assertEqual((self.row(l4)['router'], self.row(l4)['link']), (False, True))

    def test_plain_value(self):
        self.assertIs(type(self.row(_conn(l3_link=SimpleNamespace()))['router']), bool)


class TestIconKey(unittest.TestCase):
    def test_from_the_snapshot(self):
        from gui.gui_classes.table_models import connect_rows
        rows = [{'key': '1', 'ch': 1, 'to_call': 'MD2NOD', 'typ': CLI_TYP_NODE, 'router': True},
                {'key': '2', 'ch': 2, 'to_call': 'MD3ABC', 'typ': CLI_TYP_SYSOP},
                {'key': '3', 'ch': 3, 'to_call': 'MD4NOD', 'typ': CLI_TYP_NODE, 'link': True, 'router': True},
                {'key': '4', 'ch': 4, 'to_call': 'MD5BBS', 'typ': CLI_TYP_TASK_FWD, 'router': True},
                {'key': '5', 'ch': 5, 'to_call': 'MD6DIG', 'typ': 'DIGI MD7ABC', 'digi': True, 'router': True}]
        icons = [icon for _k, _v, icon, _b in connect_rows(rows, now=0)]
        self.assertEqual(icons, [ci.ROUTER, CLI_TYP_SYSOP, ci.LINK, CLI_TYP_TASK_FWD, CLI_TYP_DIGI])

    def test_from_a_connection(self):
        self.assertEqual(ci.side_icon_key(CLI_TYP_NODE, _conn(l3_link=SimpleNamespace())), ci.ROUTER)
        self.assertEqual(ci.side_icon_key(CLI_TYP_NODE, _conn()), CLI_TYP_NODE)
        for own in (CLI_TYP_BOX, CLI_TYP_TASK_FWD, CLI_TYP_PIPE):
            self.assertEqual(ci.side_icon_key(own, _conn(l3_link=SimpleNamespace())), own)
            self.assertEqual(ci.side_icon_key(own, False, router=True), own)
        self.assertEqual(ci.side_icon_key(CLI_TYP_NODE, False, router=True), ci.ROUTER)
        self.assertEqual(ci.side_icon_key(CLI_TYP_NODE, False), CLI_TYP_NODE)          # old callers: unchanged
        self.assertEqual(ci.side_icon_key('CONV', False, router=True), 'CONV')

    def test_the_table_has_the_icon(self):
        import inspect
        from gui.guiMain import guiMain_Icons
        self.assertIn("conn_icons.ROUTER:  get_image(CFG_aprs_icon_path + '/' + conn_icons.ROUTER_ICON, "
                      "size=(16, 16))", inspect.getsource(guiMain_Icons))


if __name__ == '__main__':
    unittest.main()
