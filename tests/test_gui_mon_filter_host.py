import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""GUI-79: floating quick filter over the monitor (variant B), status bars on/off and a little smaller."""
import re
import tkinter as tk
import unittest
from types import SimpleNamespace

from cfg.default_config import getNew_maniGUI_parm
from cfg.string_tab import STR_TABLE
from gui.guiMain import mon_filter_host_model as hm
from gui.guiMain.mon_filter_model import MonitorFilter

# the %-fields tkinter passes to a bound handler (Misc._subst_format)
SUBST_FIELDS = tk.Misc._subst_format


class TestModel(unittest.TestCase):
    def test_state_load_toggle_save(self):
        state = hm.FbarState.from_cfg({})
        self.assertFalse(state.is_open)                     # default closed: full monitor height
        self.assertTrue(state.toggle())
        cfg = {}
        state.save(cfg)
        self.assertEqual(cfg, {hm.CFG_OPEN: True})
        self.assertTrue(hm.FbarState.from_cfg(cfg).is_open)

    def test_opener_colour_and_keys(self):
        self.assertEqual(hm.opener_state(True), 'up')
        self.assertEqual(hm.opener_state(False), 'off')
        self.assertEqual(hm.DEFAULT_MODE, hm.MODE_FLOAT)
        self.assertIn('<Control-Key-F>', hm.KEYS)

    def test_defaults_and_texts(self):
        gui = getNew_maniGUI_parm()
        self.assertIs(gui[hm.CFG_OPEN], False)
        self.assertIs(gui['gui_cfg_stat_bar_top'], True)
        self.assertIs(gui['gui_cfg_stat_bar_bottom'], True)
        for key in ('monf_fbar_open', 'monf_fbar_close', 'sbar_top', 'sbar_bottom'):
            self.assertEqual(len(STR_TABLE[key]), 11, key)


class _Root:
    def __init__(self):
        self.mon_filter = MonitorFilter()
        self.toplevel_manager = SimpleNamespace(open_window=lambda _name: None)

    def set_mon_filter(self, cfg):
        self.mon_filter = MonitorFilter(cfg)


class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.tk.geometry('400x300')

    def tearDown(self):
        self.tk.destroy()


class TestFloatHost(TkCase):
    def make(self, cfg=None):
        from gui.guiMain.frames.guiMain_MonFilterHost import FloatFilterHost
        frame = tk.Frame(self.tk)
        frame.pack(fill='both', expand=True)
        text = tk.Text(frame, height=10)
        text.pack(fill='both', expand=True)
        self.root = _Root()
        host = FloatFilterHost(frame, text, self.root, gui_cfg=cfg or {})
        self.tk.update()
        return host, text

    def test_closed_by_default_only_the_symbol(self):
        host, _text = self.make()
        self.assertFalse(host.is_open)
        self.assertTrue(host.opener.winfo_ismapped())
        self.assertFalse(host.field.winfo_ismapped())
        self.assertEqual(host.opener.place_info().get('anchor'), 'ne')

    def test_open_never_resizes_the_text(self):
        host, text = self.make()
        height = text.winfo_height()
        host.open()
        self.tk.update()
        self.assertTrue(host.field.winfo_ismapped())
        self.assertFalse(host.opener.winfo_ismapped())
        self.assertEqual(text.winfo_height(), height)
        self.assertEqual(host.toggle(), 'break')
        self.tk.update()
        self.assertFalse(host.field.winfo_ismapped())
        self.assertEqual(text.winfo_height(), height)

    def test_saved_state_opens_and_is_saved(self):
        host, _text = self.make({hm.CFG_OPEN: True})
        self.assertTrue(host.field.winfo_ismapped())
        host.close()
        cfg = {}
        host.save(cfg)
        self.assertEqual(cfg[hm.CFG_OPEN], False)

    def test_symbol_coloured_while_a_filter_is_active(self):
        from gui.settings.port_settings.common import state_color
        host, _text = self.make()
        off = str(host.opener.cget('foreground'))
        self.root.mon_filter = MonitorFilter({'enabled': True, 'calls': {'mode': 'show', 'patterns': ['MD1*']}})
        host.update_view()
        self.assertEqual(str(host.opener.cget('foreground')), str(state_color(host.opener, 'up')))
        self.assertNotEqual(str(host.opener.cget('foreground')), off)
        self.assertEqual(host.opener.cget('text'), hm.OPENER_TEXT)
        self.assertIn('MD1*', host._opener_tip._text)
        self.assertEqual(host.bar._calls_var.get(), 'MD1*')

    @staticmethod
    def _fire(widget, sequence: str):
        """Run the Python handlers bound to sequence on widget, as Tk would on that key. Key events need the
        keyboard focus, and real focus needs a shown window: that made the test depend on other tests'
        windows (segfault on ws, py3.11, FILETRANSFER>GUI-4). So the window stays hidden here."""
        script = widget.bind(sequence)
        names = re.findall(r'\[(\S+) %#', script)
        for name in names:
            widget.tk.call(name, *[widget._w if field == '%W' else '0' for field in SUBST_FIELDS])
        return names

    def test_escape_closes(self):
        host, _text = self.make({hm.CFG_OPEN: True})
        entry = host.bar._calls_ent
        host.bar._calls_var.set('MD1*')
        self.assertTrue(self._fire(entry, '<Escape>'))
        self.assertEqual(host.bar._calls_var.get(), '')               # the bar's own Escape: back to the shown value
        self.tk.update()
        self.assertFalse(host.is_open)
        self.assertFalse(host.field.winfo_ismapped())
        host.open()
        self.tk.update()
        self.assertTrue(self._fire(host.field, '<Escape>'))
        self.assertFalse(host.is_open)


class _Var:
    def __init__(self, value):
        self.value = value

    def get(self):
        return self.value


class TestStatusBars(TkCase):
    def test_hide_and_show_in_the_old_place(self):
        from gui.guiMain.guiMain import PoPT_GUI_Main
        parent = tk.Frame(self.tk)
        parent.pack(fill='both', expand=True)
        top, bottom, text = tk.Frame(parent, height=10), tk.Frame(parent, height=10), tk.Text(parent, height=5)
        top.pack(side='top', fill='x')
        bottom.pack(side='bottom', fill='x')
        text.pack(fill='both', expand=True)
        gui = SimpleNamespace(AX25StatusBar=top, ConnStatusBar=bottom,
                              setting_stat_bar_top=_Var(False), setting_stat_bar_bottom=_Var(False))
        PoPT_GUI_Main.apply_status_bars(gui)
        self.tk.update()
        self.assertEqual(parent.pack_slaves(), [text])
        gui.setting_stat_bar_top.value = gui.setting_stat_bar_bottom.value = True
        PoPT_GUI_Main.apply_status_bars(gui)
        PoPT_GUI_Main.apply_status_bars(gui)                    # twice: nothing changes
        self.tk.update()
        self.assertEqual(len(parent.pack_slaves()), 3)
        self.assertLess(top.winfo_y(), text.winfo_y())
        self.assertGreater(bottom.winfo_y(), text.winfo_y())

    def test_compact_removes_vertical_padding(self):
        from gui.guiMain.frames.statusbar_compact import compact, STAT_BAR_SIZE
        from cfg.constant import TEXT_SIZE_STATUS
        frame = tk.Frame(self.tk)
        label = tk.Label(frame, text='x', pady=3)
        check = tk.Checkbutton(tk.Frame(frame), text='y', pady=3)
        compact(frame)
        self.assertEqual(int(str(label.cget('pady'))), 0)
        self.assertEqual(int(str(check.cget('pady'))), 0)
        self.assertEqual(STAT_BAR_SIZE, TEXT_SIZE_STATUS - 1)


if __name__ == '__main__':
    unittest.main()
