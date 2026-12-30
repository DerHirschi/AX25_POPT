"""Mouse wheel: the innermost element that scrolls gets the wheel, the frame around it does not (user bug,
KOORDINATION R38). Before, over a scrolling element inside a scroll frame the wheel moved both, or after
leaving an inner list the outer frame did not scroll at all.

Real pointer under xvfb: the pointer is warped onto the widget (Enter/Leave as with a mouse), then the wheel
event is generated where the pointer is.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import tkinter as tk
from tkinter import ttk

from gui.gui_classes.guiCL_scrollframe import ScrollFrame
from tests.display_ok import display_ok


def canvas_list(master, rows: int = 40):
    """ a list made of labels on a canvas that scrolls with the wheel through widget bindings (as in the
    wizards and several windows); returns (canvas, a label inside) """
    outer = ttk.Frame(master)
    canvas = tk.Canvas(outer, height=80, width=200, highlightthickness=0)
    inner = ttk.Frame(canvas)
    canvas.create_window(0, 0, window=inner, anchor='nw')
    labels = [ttk.Label(inner, text=f'row {i}') for i in range(rows)]
    for label in labels:
        label.pack(anchor='w')
    inner.update_idletasks()
    canvas.configure(scrollregion=(0, 0, inner.winfo_reqwidth(), inner.winfo_reqheight()))
    canvas.pack()

    def wheel(event):
        canvas.yview_scroll(-1 if getattr(event, 'num', 0) == 4 or getattr(event, 'delta', 0) > 0 else 1,
                            'units')
    for widget in [canvas, inner] + labels:
        for seq in ('<MouseWheel>', '<Button-4>', '<Button-5>'):
            widget.bind(seq, wheel)
    return outer, canvas, labels[3]


class TestWheel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.top = tk.Toplevel(self.root)
        self.top.geometry('500x700+50+50')
        self.outer = ScrollFrame(self.top)
        self.outer.pack(fill='both', expand=True)
        body = self.outer.inner
        self.plain = ttk.Label(body, text='plain field')
        self.plain.pack(anchor='w')
        self.text = tk.Text(body, height=3, width=30)
        self.text.insert('1.0', '\n'.join(f'line {i}' for i in range(50)))
        self.text.pack(anchor='w')
        self.listbox = tk.Listbox(body, height=3)
        for i in range(50):
            self.listbox.insert('end', f'item {i}')
        self.listbox.pack(anchor='w')
        self.tree = ttk.Treeview(body, height=3, columns=('a',), show='headings')
        for i in range(50):
            self.tree.insert('', 'end', values=(i,))
        self.tree.pack(anchor='w')
        frame, self.clist, self.clist_label = canvas_list(body)
        frame.pack(anchor='w')
        self.inner_sf = ScrollFrame(body)
        self.inner_sf.pack(anchor='w', fill='x')
        self.inner_sf.configure(height=80)
        self.inner_sf.grid_propagate(False)
        self.inner_label = None
        for i in range(30):
            label = ttk.Label(self.inner_sf.inner, text=f'inner {i}')
            label.pack(anchor='w')
            if i == 2:
                self.inner_label = label
        for i in range(60):
            ttk.Label(body, text=f'filler {i}').pack(anchor='w')
        self.top.update()
        self.inner_sf.fit()
        self.outer.fit()
        self.top.update()
        self._warp(self.top.winfo_rootx() + 700, self.top.winfo_rooty() + 20)    # pointer outside: real <Enter>

    def tearDown(self):
        self.top.destroy()
        self.root.update()

    # ------------------------------------------------------------------ helpers
    def _warp(self, x, y):
        """ pointer to screen position x, y (warp is relative to the window it is generated on) """
        self.top.event_generate('<Motion>', warp=True, x=x - self.top.winfo_rootx(), y=y - self.top.winfo_rooty())
        self.top.update()

    def _point(self, widget):
        """ warp the pointer onto widget (real Enter/Leave events) """
        self.outer._canvas.yview_moveto(0)
        self.top.update()
        x = widget.winfo_rootx() + min(10, max(1, widget.winfo_width() // 2))
        y = widget.winfo_rooty() + min(10, max(1, widget.winfo_height() // 2))
        self._warp(x, y)
        under = self.top.winfo_containing(x, y)
        self.assertIsNotNone(under, f'pointer not over {widget}')
        return under, x, y

    def _kinds(self) -> tuple:
        """ the wheel events of this Tk: X11 sends Button-4/5 and (Tk >= 8.7) MouseWheel; aqua and Windows know
            only MouseWheel (Mac R82, GUI-2-167: the x11 events never scrolled there - a test fault, not the code) """
        return ('x11', 'mousewheel') if self.top.tk.call('tk', 'windowingsystem') == 'x11' else ('mousewheel',)

    def _wheel(self, widget, kind=None):
        kind = kind or self._kinds()[0]
        under, x, y = self._point(widget)
        lx, ly = x - under.winfo_rootx(), y - under.winfo_rooty()
        if kind == 'x11':
            under.event_generate('<Button-5>', x=lx, y=ly, rootx=x, rooty=y)
        else:
            under.event_generate('<MouseWheel>', delta=-120, x=lx, y=ly, rootx=x, rooty=y)
        self.top.update()

    def _outer_pos(self):
        return self.outer.view()[0]

    def _check_inner(self, widget, view, kind):
        before_in, before_out = view(), self._outer_pos()
        self._wheel(widget, kind)
        self.assertNotEqual(view(), before_in, f'{widget.winfo_class()} did not scroll ({kind})')
        self.assertEqual(self._outer_pos(), before_out, f'outer frame scrolled too over {widget.winfo_class()} '
                                                         f'({kind})')

    # ------------------------------------------------------------------ inner elements win
    def test_text(self):
        for kind in self._kinds():
            self._check_inner(self.text, lambda: self.text.yview()[0], kind)

    def test_listbox(self):
        for kind in self._kinds():
            self._check_inner(self.listbox, lambda: self.listbox.yview()[0], kind)

    def test_treeview(self):
        for kind in self._kinds():
            self._check_inner(self.tree, lambda: self.tree.yview()[0], kind)

    def test_label_in_canvas_list(self):
        for kind in self._kinds():
            self._check_inner(self.clist_label, lambda: self.clist.yview()[0], kind)

    def test_label_in_inner_scroll_frame(self):
        self.assertTrue(self.inner_sf.needs_scroll(), 'test setup: inner frame must scroll')
        for kind in self._kinds():
            self._check_inner(self.inner_label, lambda: self.inner_sf.view()[0], kind)

    # ------------------------------------------------------------------ outer frame
    def test_plain_field_scrolls_outer(self):
        for kind in self._kinds():
            self.outer._canvas.yview_moveto(0)
            self.top.update()
            before = self._outer_pos()
            self._wheel(self.plain, kind)
            self.assertGreater(self._outer_pos(), before, f'outer frame did not scroll ({kind})')

    def test_outer_still_scrolls_after_an_inner_list(self):
        """ before: leaving the inner list took the outer frame's wheel binding away (unbind_all) """
        self._wheel(self.clist_label)
        self._wheel(self.inner_label)
        before = self._outer_pos()
        self._wheel(self.plain)
        self.assertGreater(self._outer_pos(), before, 'outer frame dead after an inner list')


class TestPortTabWheel(TestWheel):
    """ the user's window: port settings, TELNET with more ports than the list shows (inner canvas list).
    Since 22.12. (user, settings without scroll bars) the port page has no scroll frame: the wheel over the list
    scrolls only the list, the page around it does not move (the stub below stands for "no page scroll") """
    def setUp(self):
        import cli  # noqa: F401
        import time
        from types import SimpleNamespace
        from unittest.mock import MagicMock, patch
        from cfg.constant import CLI_TYP_NODE, CLI_TYP_SYSOP
        from cfg.default_config import getNew_port_cfg
        from cfg.popt_config import POPT_CFG
        from gui.settings.guiPortSettings import PortSetTab

        def port_cfg(pid, typ, parm, **kw):
            cfg = getNew_port_cfg()
            cfg.update(parm_PortNr=pid, parm_PortName=f'P{pid}', parm_PortTyp=typ, parm_PortParm=parm, **kw)
            return cfg

        ports = {0: port_cfg(0, 'KISSTCP', ('192.0.2.10', 10093), parm_StationCalls=['TEST2'])}
        for pid in range(1, 9):
            ports[pid] = port_cfg(pid, 'AXIP', ('0.0.0.0', 10093 + pid))
        self.cfg_patch = patch.dict(POPT_CFG._config, {
            'stat_cfgs': dict(TEST1=dict(stat_parm_cli=CLI_TYP_NODE), TEST2=dict(stat_parm_cli=CLI_TYP_SYSOP)),
            'port_cfgs': ports})
        self.cfg_patch.start()

        class FakePort:
            def __init__(self, pid):
                self.port_id, self.device_is_running = pid, True

            def get_dualPort_primary(self):
                return None

            def get_telnet_sessions(self):
                return [dict(call='TEST99', ip='192.0.2.50', since=time.time() - 60, rx=1, tx=2)]
        pm = MagicMock()
        pm.get_all_ports_f_cfg.return_value = {0: FakePort(0)}
        pm.get_multi_ch_master_ports.return_value = {}
        pm.get_dualPort_primary_PH.return_value = None
        popt = MagicMock()
        popt.port_manager = pm
        popt.get_mcast_server.return_value.get_mcast_port.return_value = None
        main = SimpleNamespace(get_popt_handler=lambda: popt, style_name='default', switch_mcast_chb=lambda *a: None)
        self.top = tk.Toplevel(self.root)
        self.top.geometry('700x420+50+50')
        nb = ttk.Notebook(self.top)
        nb.pack(fill='both', expand=True)
        self.tab = PortSetTab(main, ports[0], nb, 0)
        nb.add(self.tab.tab, text='Port 0')
        self.tab._type_var.set('TELNET')
        self.tab._on_type_change()
        self.top.update()
        self.assertFalse(hasattr(self.tab, '_scroll'))

        class _NoPageScroll:            # the page does not scroll: its position stays 0
            _canvas = SimpleNamespace(yview_moveto=lambda *_a: None)

            @staticmethod
            def view():
                return (0.0, 1.0)
        self.outer = _NoPageScroll()
        self.top.update()
        self.clist = self.tab._port_canvas
        child = self.clist                  # show the inner notebook pages the list sits on
        while child is not None and child is not self.top:
            parent = child.master
            if isinstance(parent, ttk.Notebook):
                parent.select(child)
            child = parent
        self.top.update()
        self.clist_label = [w for w in self.clist.winfo_children()[0].winfo_children()
                            if w.winfo_class() in ('TLabel', 'TCheckbutton')][2]
        self._warp(self.top.winfo_rootx() + 900, self.top.winfo_rooty() + 20)

    def tearDown(self):
        super().tearDown()
        self.cfg_patch.stop()

    # the generic widgets are not part of this page; the page itself does not scroll any more (22.12.)
    test_text = test_listbox = test_treeview = test_label_in_inner_scroll_frame = None
    test_plain_field_scrolls_outer = test_outer_still_scrolls_after_an_inner_list = None


if __name__ == '__main__':
    unittest.main()
