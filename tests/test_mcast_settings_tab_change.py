import cli  # noqa: F401  (import order: avoids circular imports)
"""MCast settings: changing the channel tab (and add/move/del member) ran reinit_MCastGui, which set every field
back to the server state - timeouts, cooldown and registration typed but not yet saved were lost (DEV-Multicast,
22.12.). Geometry free; needs a display (xvfb).

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx."""
import os
import time
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest.mock import MagicMock

from mcast_fake import mcast_cfg, IP_A, IP_B, IP_C


def owner():
    cfg = mcast_cfg(members={'MD1AAA': (IP_A, 10093), 'MD2BBB': (IP_B, 10094), 'MD3CCC': (IP_C, 10095)},
                    channels={0: ['MD1AAA', 'MD2BBB'], 1: ['MD3CCC']})
    now = time.time()
    server = SimpleNamespace(get_mcast_cfgs=lambda: cfg, reinit_mcast_cfgs=lambda: None,
                             get_mcast_timeout_list=lambda: {call: now - 90 for call in cfg['mcast_axip_list']})
    win = MagicMock()
    win.get_PH.return_value.get_mcast_server.return_value = server
    return win


@unittest.skipUnless(os.environ.get('DISPLAY'), 'no display (use xvfb-run)')
class TestTabChangeKeepsInput(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_tab_change_keeps_typed_values(self):
        from gui.settings.guiMCastSettings import MulticastSettings
        top = tk.Toplevel(self.root)
        notebook = ttk.Notebook(top)
        notebook.pack(fill='both', expand=True)
        page = MulticastSettings(notebook, owner())
        notebook.add(page, text='x')
        top.update()
        typed = {'_member_to_var': '15', '_init_to_var': '3', '_notice_cd_var': '30'}
        for attr, value in typed.items():
            getattr(page, attr).set(value)
        page._reg_new_user.set(False)
        page._tab_change()
        page._tabControl.select(1)
        top.update()
        self.assertEqual({attr: getattr(page, attr).get() for attr in typed}, typed)
        self.assertFalse(page._reg_new_user.get())
        self.assertEqual(len(page._tab_list[1]._tree.get_children()), 1)      # member lists still refreshed


if __name__ == '__main__':
    unittest.main()
