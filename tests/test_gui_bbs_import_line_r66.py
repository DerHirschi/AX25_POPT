"""R66 gap audit (KOORDINATION go 26.12., decision A): the mail import line of the BBS settings tab General.
- the core keeps the last import that did something (BBS._note_import) and answers bbs.import_state (admin, local
  only): the fixed folder (cfg.constant, absolute) and the last import;
- one line: the fixed path as text (never editable), the last import in its tooltip, a red '!' before it after an
  import with an error; 'Open folder' only with an answer of the local core (closed core, remote GUI: grey, the
  tooltip says so, no traceback); it opens only the folder the core answered;
- no cut widget and no scroll bar: the General tab in the real BBS settings window (1200x660, smaller than the room
  at 1280x720 and 1536x810) with the '!' shown, 4 themes, 11 languages, normal and +10 % fonts.
Invented calls only (MD<n>xxx)."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import unittest
from tkinter import ttk
from types import SimpleNamespace
from unittest import mock

import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.import_state)
from bbs.bbs_mail_import import NOTHING, Taken, import_state
from bbs.bbs_main import BBS
from cfg.constant import CFG_bbs_import_path, CFG_bbs_import_file, LANG_IND
from cfg.popt_config import POPT_CFG
from core.ui_port import QUERIES
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_settings import import_line as il
from gui.bbs_gui.bbs_settings.bbs_link import BbsLink, Request
from tests.display_ok import display_ok

LAST_LONG = dict(time=1767000000, stored=123, failed=45, skipped=67, not_queued=89, bad=False)


def de(key):
    return get_strTab(key, LANG_IND['DE'])


class TestCore(unittest.TestCase):
    def box(self):
        box = BBS.__new__(BBS)
        box._import_last = {}
        return box

    def test_state_is_the_fixed_folder(self):
        st = import_state()
        self.assertEqual(st['folder'], os.path.abspath(CFG_bbs_import_path))
        self.assertTrue(os.path.isabs(st['folder']))
        self.assertEqual(st['file'], CFG_bbs_import_file)
        self.assertEqual(st['last'], {})
        self.assertEqual(import_state({'time': 5, 'stored': 1, 'path': '/x'})['last'], {'time': 5, 'stored': 1})

    def test_only_an_import_that_did_something_counts(self):
        box = self.box()
        box._note_import(NOTHING, [])
        self.assertEqual(box.import_state()['last'], {})
        box._note_import(Taken([{'mid': 1}, {'mid': 2}], '', '', 'x.failed', 1, False, 3), [2])
        last = box.import_state()['last']
        self.assertEqual({k: v for k, v in last.items() if k != 'time'},
                         dict(stored=2, failed=1, skipped=3, bad=False, not_queued=1))
        box._note_import(Taken([], 'x.bad', 'no /EX', '', 0), [])
        self.assertTrue(box.import_state()['last']['bad'])
        box._note_import(NOTHING, [])                       # an empty round keeps the last one
        self.assertTrue(box.import_state()['last']['bad'])

    def test_task_notes_the_import(self):
        box = self.box()
        box._logTag, box._pms_cfg = 'BBS: ', {'user': 'MD2BBS', 'regio': ''}
        box.send_sysop_msg = mock.Mock()
        box.add_local_msg_to_fwd_by_id = mock.Mock(return_value=False)
        with mock.patch('bbs.bbs_main.take_mail_import', return_value=Taken([{'mid': 7}], '', '', '', 0)):
            box._mail_import_task()
        self.assertEqual(box.import_state()['last']['stored'], 1)
        self.assertEqual(box.import_state()['last']['not_queued'], 1)
        box.send_sysop_msg.assert_called_once()             # the PN as before

    def test_query_admin_local_only(self):
        q = QUERIES['bbs.import_state']
        self.assertEqual((q.role, q.slow, q.local_only), ('admin', False, True))
        # KOORDINATION>BBS-230: no client given counts as remote (fail closed): no folder of the PoPT computer
        st = q.fnc(SimpleNamespace(get_bbs=lambda: None))
        self.assertEqual((st['folder'], st['shown'], st['remote']), ('***', CFG_bbs_import_path, True))
        with mock.patch('bbs.bbs_ui_port_settings._remote_client', return_value=False):
            self.assertEqual(q.fnc(SimpleNamespace(get_bbs=lambda: None))['folder'],
                             os.path.abspath(CFG_bbs_import_path))           # local, BBS off: the folder still
        box = self.box()
        box._import_last = dict(LAST_LONG)
        self.assertEqual(q.fnc(SimpleNamespace(get_bbs=lambda: box))['last'], LAST_LONG)


class TestStateText(unittest.TestCase):
    def test_texts(self):
        self.assertEqual(il.state_text(de, {}), de('bbs_import_none'))
        self.assertEqual(il.state_text(de, None), de('bbs_import_none'))
        text = il.state_text(de, LAST_LONG)
        self.assertIn('123', text)
        self.assertIn('201', text)                              # 45 + 67 + 89 not taken, as one number
        self.assertIn('156', il.state_text(de, dict(LAST_LONG, failed=0)))
        self.assertNotIn(de('bbs_import_rest').split('{}')[1], il.state_text(de, dict(LAST_LONG, failed=0,
                                                                                      skipped=0, not_queued=0)))
        detail = il.state_detail(de, LAST_LONG)
        for n in ('45', '67', '89'):
            self.assertIn(n, detail)
        self.assertEqual(il.state_detail(de, {}), de('bbs_import_none') + '\n' + de('bbs_tip_import'))

    def test_error_mark(self):
        self.assertFalse(il.had_error({}))
        self.assertFalse(il.had_error(dict(LAST_LONG, failed=0, not_queued=0)))     # left out is no error
        self.assertTrue(il.had_error(dict(LAST_LONG, failed=0)))
        self.assertTrue(il.had_error(dict(LAST_LONG, not_queued=0)))
        self.assertTrue(il.had_error(dict(time=5, stored=0, bad=True)))
        self.assertFalse(il.had_error(dict(bad=True)))                              # no time: no import
        self.assertIn(de('bbs_import_last_bad').split('{}')[0], il.state_text(de, dict(LAST_LONG, bad=True)))
        self.assertIn('-', il.state_text(de, dict(LAST_LONG, time='x')))

    def test_every_language(self):
        keys = [k for k in ('lbl', 'open', 'none', 'last', 'rest', 'last_bad', 'failed', 'skipped', 'not_queued',
                            'local_only')] + ['tip']
        for n in range(len(LANG_IND)):
            for k in keys:
                key = 'bbs_tip_import' if k == 'tip' else f'bbs_import_{k}'
                text = get_strTab(key, n)
                self.assertTrue(text and text != key, (n, key))
            il.state_detail(lambda key, n=n: get_strTab(key, n), LAST_LONG)   # placeholders fit


class _Link:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def query_then(self, name, **args):
        self.asked.append(name)
        req = Request()
        req.finish(*self.answer)
        return req


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestLine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'Tk: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def line(self, answer, opener=None):
        line = il.ImportLine(self.root, _Link(answer), de, opener=opener)
        self.addCleanup(line.destroy)
        line.update()
        return line

    def test_local_core(self):
        opened = []
        line = self.line((True, '', {'folder': '/srv/popt/data/bbs/import', 'file': 'import.poxt',
                                     'last': LAST_LONG}), opener=lambda p: opened.append(p) or True)
        self.assertEqual(line._link.asked, ['bbs.import_state'])
        self.assertEqual(line._path.cget('text'), CFG_bbs_import_path)
        self.assertIn(CFG_bbs_import_file, line._tips[2].text)          # the file name in the tooltip
        self.assertFalse(line._btn.instate(['disabled']))
        self.assertEqual(line._mark.cget('text'), '!')
        for tip in line._tips:                                         # the state on every part of the line
            self.assertIn('123', tip.text)
            self.assertIn('89', tip.text)
        self.assertEqual(line.grid_size(), (4, 1))                     # one line
        line._btn.invoke()
        self.assertEqual(opened, ['/srv/popt/data/bbs/import'])        # the folder of the core, nothing else

    def test_ok_import_no_mark(self):
        line = self.line((True, '', {'folder': '/x', 'last': dict(LAST_LONG, failed=0, not_queued=0)}))
        self.assertEqual(line._mark.cget('text'), '')
        self.assertIn('67', line._tips[2].text)

    def test_frozen_answer(self):
        # GUI-2>BBS-15 NIT: a frozen answer (MappingProxyType, as a snapshot would give) is no 'no core'
        from types import MappingProxyType as Frozen
        line = self.line((True, '', Frozen({'folder': '/x', 'last': Frozen(dict(LAST_LONG, failed=0))})))
        self.assertFalse(line._btn.instate(['disabled']))
        self.assertEqual(line._mark.cget('text'), '!')
        self.assertIn('123', line._tips[2].text)

    def test_path_is_not_editable(self):
        line = self.line((True, '', {'folder': '/x', 'last': {}}))
        kinds = {w.winfo_class() for w in line.winfo_children()}
        self.assertNotIn('TEntry', kinds)
        self.assertNotIn('TCombobox', kinds)

    def test_no_core_or_remote(self):
        opener = mock.Mock()
        for answer in ((False, 'no connection to the core'), (False, 'BBS is off'), (True, '', None),
                       (True, '', {'folder': ''})):
            with self.subTest(answer):
                line = self.line(answer, opener=opener)
                self.assertTrue(line._btn.instate(['disabled']))
                self.assertEqual(line._tips[0].text, de('bbs_import_local_only'))
                self.assertEqual(line._mark.cget('text'), '')
                self.assertFalse(line.open_folder())
        opener.assert_not_called()

    def test_remote_gui_shows_the_last_import(self):
        """ KOORDINATION>BBS-230: the remote GUI gets the last import, no folder: mark and numbers as locally,
            'Open folder' grey, the tooltip says where it opens """
        opener = mock.Mock()
        line = self.line((True, '', {'folder': '***', 'shown': CFG_bbs_import_path, 'remote': True,
                                     'file': CFG_bbs_import_file, 'last': LAST_LONG}), opener=opener)
        self.assertTrue(line._btn.instate(['disabled']))
        self.assertEqual(line._mark.cget('text'), '!')
        for tip in line._tips:
            self.assertIn('123', tip.text)
            self.assertTrue(tip.text.endswith(de('bbs_import_remote')), tip.text)
        self.assertFalse(line.open_folder())
        opener.assert_not_called()

    def test_file_manager_error_is_no_traceback(self):
        def boom(_path):
            raise OSError('no file manager')
        line = self.line((True, '', {'folder': '/x', 'last': {}}), opener=boom)
        self.assertFalse(line.open_folder())

    def test_default_opener_is_the_system_file_manager(self):
        line = self.line((True, '', {'folder': '/x/y', 'last': {}}))
        with mock.patch('gui.ft.ft_view.open_folder', return_value=True) as of:
            self.assertTrue(line.open_folder())
        of.assert_called_once_with('/x/y')

    def test_real_client_closed(self):
        from bbs_facade_world import FacadeWorld
        box = mock.Mock()
        box.import_state.return_value = import_state(dict(LAST_LONG))
        world = FacadeWorld(self, box)
        link = BbsLink(world.owner())
        line = il.ImportLine(self.root, link, de, opener=mock.Mock())
        self.addCleanup(line.destroy)
        line.update()
        self.assertFalse(line._btn.instate(['disabled']))
        self.assertIn('123', line._tips[2].text)
        world.client.close()
        line.refresh()
        line.update()
        self.assertTrue(line._btn.instate(['disabled']))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFits(unittest.TestCase):
    maxDiff = None
    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError as ex:
            raise unittest.SkipTest(f'Tk: {ex}')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def window(self, theme):
        from bbs_settings_link import open_settings_main
        from gui.bbs_gui.bbs_settings.guiBBS_Settings_Main import BBSSettingsMain
        bbs = mock.Mock()
        bbs.get_partner_states.return_value = {}
        bbs.get_bid.return_value = 1
        bbs.import_state.return_value = dict(import_state(dict(LAST_LONG)),
                                             folder='/' + 'x' * 120)
        style = ttk.Style(self.root)
        style.theme_use(theme)
        root_win = SimpleNamespace(main_win=self.root, style=style, style_name=theme,
                                   toplevel_manager=SimpleNamespace(settings_win=None),
                                   sysMsg_to_monitor=lambda _m: None)
        win = open_settings_main(BBSSettingsMain, root_win, bbs)
        win.geometry('1200x660+0+0')
        for _ in range(5):              # as test_gui_bbs_settings_window_fit (3 + 2 after its fill)
            win.update()
        return win

    def misfits(self, theme):
        from gui.gui_classes import guiCL_fit
        from settings_fit_base import all_langs
        rows = []
        for lang in all_langs():
            with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
                win = self.window(theme)
                try:
                    tab = win._tab_list['general_settings']
                    self.assertEqual(tab._import_line._mark.cget('text'), '!', lang)
                    win.update()                                    # General is the first tab, shown
                    self.assertTrue(tab.winfo_ismapped(), lang)
                    rows += [(lang, row) for row in guiCL_fit.overflow(win)]
                    rows += [(lang, ('scroll',) + r[1:]) for r in guiCL_fit.form_scrolls(win)
                             if r[2] - r[4] > guiCL_fit.TOLERANCE or r[1] - r[3] > guiCL_fit.TOLERANCE]
                finally:
                    win.destroy()
        return rows

    def test_general_tab_fits(self):
        from gui.gui_classes import guiCL_fit
        from settings_fit_base import THEMES
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            for theme in THEMES:
                if theme not in style.theme_names():
                    continue
                with self.subTest(theme):
                    self.assertEqual(self.misfits(theme), [], 'normal fonts')
                    guiCL_fit.scale_fonts(self.root, 1.1)
                    try:
                        self.assertEqual(self.misfits(theme), [], '10 % wider fonts')
                    finally:
                        for name, size in sizes.items():
                            tkfont.nametofont(name).configure(size=size)
        finally:
            style.theme_use(theme0)


if __name__ == '__main__':
    unittest.main()
