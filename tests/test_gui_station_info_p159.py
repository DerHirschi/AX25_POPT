import cli  # noqa: F401  (import order: avoids circular imports)
"""P159 (KOORDINATION>WEB-49 F3): the dialog 'Station map (MAP): accesses' behind a button of Settings > General.
Model (Tk-free): rows from the config, collect() refuses an address that is not public. Dialog: OK stores through
the config transaction, a refused address keeps it open; it fits at 1280x720 in every language and theme, also with
10 % wider fonts and the most rows, without a scroll bar. Host names under example.org, ports from 10093."""
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

from gui.settings import station_info_model as model
from settings_fit_base import THEMES, all_langs
from test_cfg_general_settings import TabTest

TITLE_BAR = 40
MAX_W, MAX_H = 1280, 720 - TITLE_BAR


class Cfg:
    """ a config view with two Telnet ports, the web BBS and a NET/ROM IP server """

    def __init__(self, stored=None):
        self.stored = stored or {'access': {}}

    @staticmethod
    def get_port_CFGs():
        return {3: {'parm_PortTyp': 'TELNET', 'parm_PortParm': ('192.0.2.7', 10093)},
                1: {'parm_PortTyp': 'KISSSER'}}

    @staticmethod
    def get_web_cfg():
        return {'bbs': {'enabled': True, 'bind': '192.0.2.7'}}

    @staticmethod
    def get_routing_cfg():
        return {'ip': {'servers': {'telnet.3': {'on': False}}}}

    @staticmethod
    def get_ft_cfg():
        raise RuntimeError('unreadable')

    def get_station_info_cfg(self):
        return self.stored


class TestModel(unittest.TestCase):

    def test_rows(self):
        rows = model.rows(Cfg({'access': {'web_bbs': {'public': True, 'addr': 'bbs.example.org'}}}))
        self.assertEqual([(r['key'], r['label'], r['on'], r['public'], r['addr']) for r in rows],
                         [('tnport_3', 'Telnet [3]', True, False, ''),
                          ('web_bbs', 'Web BBS', True, True, 'bbs.example.org'),
                          ('nrip_tn_3', 'NET/ROM IP telnet.3', False, False, '')])
        self.assertNotIn('192.0.2.7', repr(rows))       # never an address from the configuration

    def test_collect(self):
        stored = {'access': {'axport_9': {'public': True, 'addr': ''}}}      # a port gone for a while: kept
        new, errors = model.collect({'web_bbs': (True, ' BBS.example.org:10093 '), 'tnport_3': (False, '')}, stored)
        self.assertEqual(errors, [])
        self.assertEqual(new, {'access': {'axport_9': {'public': True, 'addr': ''},
                                          'web_bbs': {'public': True, 'addr': 'bbs.example.org:10093'}}})
        self.assertTrue(model.changed(new, stored))
        self.assertFalse(model.changed(stored, stored))

    def test_collect_refuses(self):
        for text in ('192.168.7.3', '10.0.0.5:10093', 'box.local', 'nas', 'bbs.example.org:0', 'x y.example.org'):
            with self.subTest(text=text):
                new, errors = model.collect({'web_bbs': (True, text)}, {'access': {}})
                self.assertEqual(errors, ['web_bbs'])
                self.assertEqual(new, {'access': {}})

    def test_rows_max(self):
        ports = {i: {'parm_PortTyp': 'TELNET'} for i in range(30)}
        cfg = SimpleNamespace(get_port_CFGs=lambda: ports, get_station_info_cfg=lambda: {})
        self.assertEqual(len(model.rows(cfg)), model.ROWS_MAX)


class TestDialog(TabTest):

    def open(self, rows=None):
        from gui.settings import station_info_dialog
        if rows is not None:
            p = mock.patch.object(station_info_dialog.model, 'rows', return_value=rows)
            p.start()
            self.addCleanup(p.stop)
        win = self.tab._open_station_info()
        self.addCleanup(self.destroy, win)
        self.root.update()
        return win, win.children

    @staticmethod
    def destroy(win):
        try:
            win.destroy()
        except tk.TclError:     # the root is gone already (tearDown)
            pass

    def test_button_on_the_location_tab(self):
        texts = []

        def walk(widget):
            for child in widget.winfo_children():
                if isinstance(child, ttk.Button):
                    texts.append(child.cget('text'))
                walk(child)
        walk(self.tab._inner_pages['gtab_location'])
        self.assertIn(self.tab._get('cfg_si_btn'), texts)

    def test_one_dialog_at_a_time(self):
        win, _ = self.open([])
        self.assertIs(self.tab._open_station_info(), win)

    def test_ok_stores_and_refused_stays_open(self):
        from gui.settings import station_info_dialog
        rows = [dict(key='web_bbs', label='Web BBS', on=True, public=False, addr='')]
        made = []
        real = station_info_dialog.StationInfoDialog

        def keep(win, page):
            made.append(real(win, page))
        with mock.patch.object(station_info_dialog, 'StationInfoDialog', keep):
            win, _ = self.open(rows)
        dlg = made[0]
        public, addr = dlg.vars['web_bbs']
        public.set(True)
        addr.set('192.168.7.3')
        self.assertFalse(dlg.ok())
        self.assertTrue(win.winfo_exists())
        self.assertIn('Web BBS', dlg.note.cget('text'))
        addr.set('bbs.example.org:10093')
        with mock.patch('core.security.get_security'):
            self.assertTrue(dlg.ok())
        self.root.update()
        self.assertFalse(win.winfo_exists())
        self.assertEqual(self.cfg.get_station_info_cfg(),
                         {'access': {'web_bbs': {'public': True, 'addr': 'bbs.example.org:10093'}}})


def long_rows():
    labels = ['NET/ROM IP telnet.{}'.format(100 + i) for i in range(model.ROWS_MAX)]
    return [dict(key='tnport_{}'.format(i), label=label, on=bool(i % 2), public=True, addr='w' * 70 + '.org:65535')
            for i, label in enumerate(labels)]


class TestDialogFits(TabTest):

    def misfits(self):
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        from gui.settings import station_info_dialog
        out = []
        for lang in all_langs():
            page = SimpleNamespace(_get=lambda k, lang=lang: get_strTab(k, lang), cfg_view=lambda: Cfg(),
                                   winfo_toplevel=lambda: self.root)
            win = tk.Toplevel(self.root)
            try:
                with mock.patch.object(station_info_dialog.model, 'rows', return_value=long_rows()):
                    dlg = station_info_dialog.StationInfoDialog(win, page)
                dlg.note.configure(text=get_strTab('cfg_si_err_addr', lang).format(', '.join(r['label']
                                                                                         for r in long_rows())))
                for _ in range(3):
                    win.update()
                w, h = win.winfo_reqwidth(), win.winfo_reqheight()
                if w > MAX_W or h > MAX_H:
                    out.append((lang, 'size', w, h))
                win.geometry('{}x{}+0+0'.format(w, h))
                win.update()
                out += [(lang, row) for row in guiCL_fit.overflow(win)]
            finally:
                win.destroy()
        return out

    def check(self, theme):
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        if theme not in style.theme_names():
            self.skipTest('theme {} missing'.format(theme))
        theme0 = style.theme_use()
        style.theme_use(theme)
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            self.assertEqual(self.misfits(), [], 'normal fonts')
            guiCL_fit.scale_fonts(self.root, 1.1)
            self.assertEqual(self.misfits(), [], '10 % wider fonts')
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
            style.theme_use(theme0)


def _theme_test(theme):
    def test(self):
        self.check(theme)
    test.__doc__ = 'station info dialog, theme {}, every language, normal and +10 % fonts'.format(theme)
    return test


for _theme in THEMES:
    setattr(TestDialogFits, 'test_fits_{}'.format(_theme), _theme_test(_theme))


if __name__ == '__main__':
    unittest.main()
