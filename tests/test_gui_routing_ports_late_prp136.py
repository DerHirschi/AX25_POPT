import cli  # noqa: F401  (import order: avoids circular imports)
""" PRP-136 (R82): over a slow line the remote GUI built the routing config tab before routing.ports answered - a
refused first read keeps only the default, the tab showed "No ports" in beacon, IP and autorouting for good (P176
diff of the config tab), and a save then dropped the stored IP/ARP switches and C-Text holds of every port.
Now the port rows are drawn again once the ports are known (the tab's tasker), filled from the draft, and a save
keeps the stored values of a port without a row. Needs a display (xvfb-run), else skipped. """
import copy
import tkinter as tk
import unittest
from tkinter import ttk
from unittest.mock import MagicMock

from tests.display_ok import display_ok

PORTS = {0: ('P0', 'KISS'), 1: ('P1', 'AXIP')}


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestPortsLate(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def build(self, ports):
        from gui.routing.tab_config import ConfigTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        self.window = MagicMock()
        self.window.port_choices.return_value = ports
        tab = ConfigTab(nb, self.window)
        nb.add(tab, text='cfg')
        cfg = copy.deepcopy(tab._cfg)
        cfg.setdefault('ip', {})['ports'] = {0: {'ip': False, 'arp': True}}
        cfg.setdefault('auto', {})['ctext_hold'] = {1: 5}
        cfg['auto'].setdefault('ports', {})[1] = 2
        cfg.setdefault('beacon', {})['status_ports'] = [1]
        tab._cfg = cfg
        return tab

    def test_a_save_before_the_ports_keeps_their_values(self):
        tab = self.build({})
        self.assertEqual(tab._port_vars, {})
        draft = tab._collect()
        self.assertEqual(draft['ip']['ports'], {0: {'ip': False, 'arp': True}})
        self.assertEqual(draft['auto']['ctext_hold'], {1: 5})
        self.assertEqual(draft['auto']['ports'].get(1), 2)
        self.assertIn(1, draft['beacon']['status_ports'])

    def test_the_rows_come_with_the_ports(self):
        tab = self.build({})
        self.assertFalse(tab.ports_came(), 'nothing new')
        self.window.port_choices.return_value = PORTS
        self.assertTrue(tab.ports_came())
        self.assertEqual(sorted(tab._port_vars), [0, 1])
        self.assertFalse(tab._port_vars[0][0].get())                # ip off on port 0, from the draft
        self.assertTrue(tab._port_vars[1][0].get())
        self.assertEqual(tab._auto_holds[1].get(), '5')
        self.assertEqual(tab._auto_modes[1][0].current(), 2)
        self.assertTrue(tab._beacon_ports[1].get())
        self.assertFalse(tab._beacon_ports[0].get())
        self.assertFalse(tab._dirty, 'drawing the rows is no input')
        texts = [w.cget('text') for w in tab._auto_ports_box.winfo_children() if isinstance(w, ttk.Label)]
        self.assertNotIn(tab._getTabStr('rt_auto_no_ports'), texts)
        draft = tab._collect()
        self.assertEqual(draft['ip']['ports'], {0: {'ip': False, 'arp': True}})
        self.assertEqual(draft['auto']['ctext_hold'], {1: '5'})
        self.assertFalse(tab.ports_came(), 'drawn once')

    def test_the_redrawn_rows_have_the_names_of_rows_drawn_at_once(self):
        """ P176 compares widget paths: the "No ports" label of the first draw is named, so Tk's automatic names
        of the redrawn rows are those of a tab that had the ports at once """
        def names(tab):
            boxes = (tab._auto_ports_box, tab._beacon_box, tab._ip_ports_box)
            return [sorted(str(w).rsplit('.', 1)[-1] for w in box.winfo_children()) for box in boxes]
        late = self.build({})
        self.window.port_choices.return_value = PORTS
        self.assertTrue(late.ports_came())
        at_once = self.build(PORTS)
        self.assertEqual(names(late), names(at_once))

    def test_ports_there_at_once_are_drawn_once(self):
        tab = self.build(PORTS)
        widgets = list(tab._port_widgets['ip'])
        self.assertFalse(tab.ports_came())
        self.assertEqual(tab._port_widgets['ip'], widgets)


if __name__ == '__main__':
    unittest.main()
