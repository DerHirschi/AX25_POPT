import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""Tab 'Circuits' of the routing window (gui/routing/tab_circuits.py): the column 'Set up by' shows who
set the circuit up (cir['outgoing']) as outgoing/incoming, with a tooltip on its heading."""
import time
import tkinter as tk
import unittest

from cfg.string_tab_routing import STR_TABLE_ROUTING
from gui.routing.common import HeadingTooltip
from gui.routing.tab_circuits import COLUMNS, CircuitsTab

LANGS = 11


def circuit(index, outgoing):
    return dict(index=index, my_id=1, part_idx=2, part_id=3, outgoing=outgoing, state='Conn', user_call='MD1USR',
                local_call='MD1TES', l3node='MD2NOD', uplink='', ch=0, window=4, vs=0, vr=0, unacked=0, txq=0,
                rx_os=0, busy=False, peer_busy=False, srtt=10,
                stats=dict(rx_bytes=0, tx_bytes=0, retries=0, naks=0, chokes=0), created=time.time())


class TestStrings(unittest.TestCase):
    def test_all_languages(self):
        for key in ('rt_dir_out', 'rt_dir_in', 'rt_col_setup', 'rt_col_setup_tip'):
            texts = STR_TABLE_ROUTING[key]
            self.assertEqual(len(texts), LANGS, key)
            self.assertTrue(all(t.strip() for t in texts), key)
        self.assertEqual(STR_TABLE_ROUTING['rt_dir_out'][:3], ('ausgehend', 'outgoing', 'uitgaand'))
        self.assertEqual(STR_TABLE_ROUTING['rt_dir_in'][:3], ('eingehend', 'incoming', 'inkomend'))
        self.assertEqual(STR_TABLE_ROUTING['rt_col_setup'][0], 'Aufbau')

    def test_column_is_set_up_not_direction(self):
        col = dict((c[0], c[1]) for c in COLUMNS)
        self.assertEqual(col['dir'], 'rt_col_setup')


class FakeWindow:
    def command(self, name, **args):        # routing.* over the S2 facade (NETROM-121)
        pass

    def set_status(self, text, tag=''):
        pass


class TestCircuitsTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        self.root.destroy()

    def test_rows_and_heading_tip(self):
        tab = CircuitsTab(self.root, FakeWindow())
        s = tab._getTabStr
        tab.update_snapshot({'circuits': [circuit(1, True), circuit(2, False)]})
        tree = tab.table.tree
        self.assertEqual(tree.heading('dir', 'text'), s('rt_col_setup'))
        self.assertEqual(tree.set('1', 'dir'), s('rt_dir_out'))
        self.assertEqual(tree.set('2', 'dir'), s('rt_dir_in'))
        tip = tab._setup_tip
        self.assertIsInstance(tip, HeadingTooltip)
        tip._col = 'dir'
        self.assertEqual(tip.text, s('rt_col_setup_tip'))
        tip._col = 'state'
        self.assertEqual(tip.text, '')


if __name__ == '__main__':
    unittest.main()
