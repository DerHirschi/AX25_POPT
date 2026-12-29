"""Gap audit U7 (DEV-Testwache/berichte/LUECKEN_AUDIT_U7_r43.md, KOORDINATION>GUI-2-30), DEV-GUI-2:
U7-3 the pipe fields line ends, buffer per direction and receive file limit are in the GUI (pipe tool window and
     station pipe page) and saved; the station page keeps the stored values it has no field for
U7-4 'Reconnect after a loss' is back: a pipe on a link, TCP client or serial; a UI pipe always saves False
U7-5 the file dialog starts in data/pipe/<port>-<call>/, the folder is named, a file in it is stored by its name
U7-7 the map tile cache size is a field of the general settings (0 = off), also for a config without the key
The pipe tool window has sub tabs instead of a scroll frame and fits 860x600 in 11 languages, also +10 % fonts.
Invented calls (MD...), test port 10093."""
import os
import shutil
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from cfg.default_config import getNew_pipe_cfg
from cfg.pipe_cfg import LIMITS
from cfg.popt_config import POPT_CFG
from cfg.string_tab_pipe import STR_TABLE_PIPE
from gui.settings import pipe_fields as pf
from fit_themes import each_theme
from tests.display_ok import display_ok

LANGS = range(11)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_and_placeholders(self):
        for key, row in STR_TABLE_PIPE.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
        for key in ('pipe_queue_hint', 'pipe_rx_max_hint'):
            self.assertTrue(all(text.count('{}') == 2 for text in STR_TABLE_PIPE[key]), key)
        self.assertTrue(all(text.count('{}') == 1 for text in STR_TABLE_PIPE['pipe_folder']))

    def test_in_the_string_table(self):
        from fnc.str_fnc import get_strTab
        self.assertEqual(get_strTab('pipe_reinit', 0), 'Nach Verlust neu verbinden')
        self.assertEqual(get_strTab('cfg_gen_map_cache_mb', 1), 'Tile cache (MB)')


class TestFolderRules(unittest.TestCase):
    """ U7-5 without Tk """

    def test_folder_of_a_pipe(self):
        self.assertEqual(pf.pipe_folder(1, 'md1abc', 'data/'), os.path.join('data/', 'pipe', '1-MD1ABC') + os.sep)
        self.assertEqual(pf.pipe_folder(-1, 'MD1ABC-7', 'data/'),
                         os.path.join('data/', 'pipe', '-1-MD1ABC-7') + os.sep)
        self.assertEqual(pf.pipe_folder(1, '', 'data/'), '')
        self.assertEqual(pf.pipe_folder(1, 'MD1/../X', 'data/'), '')        # no usable folder name

    def test_a_file_in_the_folder_is_stored_by_its_name(self):
        folder = os.path.join('data', 'pipe', '1-MD1ABC') + os.sep
        self.assertEqual(pf.stored_name(os.path.abspath(os.path.join(folder, 'tx.txt')), folder), 'tx.txt')
        self.assertEqual(pf.stored_name(os.path.abspath(os.path.join(folder, 'in', 'rx.txt')), folder),
                         os.path.join('in', 'rx.txt'))
        self.assertEqual(pf.stored_name('/tmp/elsewhere.txt', folder), '/tmp/elsewhere.txt')   # as it is
        self.assertEqual(pf.stored_name('/x/tx.txt', ''), '/x/tx.txt')
        self.assertEqual(pf.stored_name('', folder), '')

    def test_a_name_resolves_into_the_pipe_folder(self):
        """ what stored_name gives is what core/pipe/paths.resolve puts into the pipe folder """
        from core.pipe.paths import resolve
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        folder = pf.pipe_folder(1, 'MD1ABC', tmp)
        name = pf.stored_name(os.path.join(folder, 'tx.txt'), folder)
        path, old = resolve(name, '1-MD1ABC', tmp)
        self.assertEqual((os.path.abspath(path), old), (os.path.abspath(os.path.join(folder, 'tx.txt')), False))

    def test_dialog_starts_in_the_folder_and_makes_it(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        folder = pf.pipe_folder(1, 'MD1ABC', tmp)
        self.assertEqual(pf.dialog_dir(folder), folder)
        self.assertTrue(os.path.isdir(folder))
        if os.name == 'posix':
            self.assertEqual(os.stat(folder).st_mode & 0o777, 0o700)
        self.assertEqual(pf.dialog_dir(''), 'data/')

    def test_keep_stored(self):
        new = getNew_pipe_cfg()
        pf.keep_stored(new, {'pipe_be_queue_kib': 256, 'pipe_parm_line_mode': 'text'})
        self.assertEqual((new['pipe_be_queue_kib'], new['pipe_parm_line_mode']), (256, 'text'))
        self.assertEqual(new['pipe_parm_rx_max_kib'], 10240)                 # not stored: the default stays


class _TkCase(unittest.TestCase):
    lang = 0

    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        p = mock.patch.object(POPT_CFG, 'get_guiCFG_language', side_effect=lambda: self.lang)
        p.start()
        self.addCleanup(p.stop)


class _PipeWinCase(_TkCase):
    """ the pipe tool window with the fakes of test_gui_pipe_tool_manager """

    def setUp(self):
        super().setUp()
        from gui.settings import guiPipeToolSettings as gpt
        self.gpt = gpt
        box = mock.patch.object(gpt, 'messagebox')
        self.msg = box.start()
        self.addCleanup(box.stop)

    def _win(self, cfgs=None):
        from test_gui_pipe_tool_manager import _Gui, _Manager, _PH
        self.manager = _Manager(cfgs)
        self.ph = _PH(self.manager)
        self.gui = _Gui(self.root, self.ph)
        win = self.gpt.PipeToolSettings(self.gui)
        self.addCleanup(lambda: win.winfo_exists() and win.destroy())
        self.root.update_idletasks()
        return win

    @staticmethod
    def _cfg(**kw):
        from test_gui_pipe_tool_manager import _cfg
        return _cfg(**kw)


class TestPipeToolWindow(_PipeWinCase):
    """ U7-3, U7-4, U7-5 in the pipe tool window """

    def test_no_scroll_frame_but_sub_tabs(self):
        win = self._win({'1-MD1ABC': self._cfg()})
        tab = win.tab_list[0]
        found, todo = [], [tab.own_tab]
        while todo:
            w = todo.pop()
            found.append(w.winfo_class())
            todo.extend(w.winfo_children())
        self.assertNotIn('Canvas', found)
        self.assertNotIn('TScrollbar', found)
        self.assertEqual([tab.sub_nb.tab(t, 'text') for t in tab.sub_nb.tabs()],
                         ['AX.25', 'Gegenstelle', 'Zeilen & Puffer'])

    def test_fields_show_the_stored_values(self):
        win = self._win({'1-MD1ABC': self._cfg(pipe_parm_line_mode='text', pipe_be_queue_kib=128,
                                               pipe_parm_rx_max_kib=2048, pipe_be_reinit_conn=True)})
        tab = win.tab_list[0]
        self.assertEqual(tab.flow.line_var.get(), STR_TABLE_PIPE['pipe_line_text'][0])
        self.assertEqual((tab.flow.queue_var.get(), tab.rx_limit.var.get()), ('128', '2048'))
        self.assertTrue(tab.reinit.var.get())

    def test_ok_saves_the_new_fields(self):
        win = self._win({'1-MD1DEF': self._cfg(call='MD1DEF', proto=True)})
        tab = win.tab_list[0]
        tab.flow.line_var.set(STR_TABLE_PIPE['pipe_line_text'][0])
        tab.flow.queue_var.set('256')
        tab.rx_limit.var.set('4096')
        tab.reinit.var.set(True)
        win._ok_btn_cmd()
        self.msg.showerror.assert_not_called()
        cfg, _old = self.manager.saved[0]
        self.assertEqual((cfg['pipe_parm_line_mode'], cfg['pipe_be_queue_kib'], cfg['pipe_parm_rx_max_kib'],
                          cfg['pipe_be_reinit_conn']), ('text', 256, 4096, True))

    def test_reinit_only_for_a_pipe_on_a_link_and_tcp_client_or_serial(self):
        win = self._win({'1-MD1ABC': self._cfg(), '1-MD1DEF': self._cfg(call='MD1DEF', proto=True)})
        ui, link = win.tab_list
        self.assertEqual(str(ui.reinit.check.cget('state')), 'disabled')       # UI pipes always reconnect
        self.assertNotEqual(str(link.reinit.check.cget('state')), 'disabled')
        ui.reinit.var.set(True)
        link.reinit.var.set(True)
        link.backend_var.set('tcp-server')
        link._update_backend_fields()
        self.assertFalse(link.reinit.frame.winfo_manager())                   # not shown for a TCP server
        win._ok_btn_cmd()
        saved = {cfg['pipe_parm_own_call']: cfg for cfg, _old in self.manager.saved}
        self.assertFalse(saved['MD1ABC']['pipe_be_reinit_conn'])
        self.assertFalse(saved['MD1DEF']['pipe_be_reinit_conn'])
        link_cfg = self._cfg(call='MD1DEF', proto=True, pipe_parm_backend='serial',
                             pipe_be_address=('/dev/ttyUSB0', 9600))
        win2 = self._win({'1-MD1DEF': link_cfg})
        self.assertTrue(win2.tab_list[0].reinit.frame.winfo_manager())

    def test_a_buffer_out_of_range_is_shown_and_nothing_saved(self):
        win = self._win({'1-MD1ABC': self._cfg()})
        low, high = LIMITS['pipe_be_queue_kib']
        for bad in (str(low - 1), str(high + 1), 'abc'):
            self.msg.reset_mock()
            win.tab_list[0].flow.queue_var.set(bad)
            win._ok_btn_cmd()
            self.msg.showerror.assert_called_once()
            self.assertEqual(self.manager.saved, [])
            self.assertTrue(win.winfo_exists())

    def test_folder_is_named_and_follows_the_call(self):
        win = self._win({'1-MD1ABC': self._cfg(pipe_parm_backend='file', pipe_parm_pipe_tx='tx.txt')})
        tab = win.tab_list[0]
        self.assertIn(os.path.join('pipe', '1-MD1ABC'), tab.folder_label.label.cget('text'))
        tab.call_var.set('MD1XYZ')
        self.assertIn(os.path.join('pipe', '1-MD1XYZ'), tab.folder_label.label.cget('text'))
        tab.call_var.set('')
        self.assertEqual(tab.folder_label.label.cget('text'), STR_TABLE_PIPE['pipe_folder_none'][0])

    def test_file_dialog_starts_in_the_pipe_folder(self):
        win = self._win({'1-MD1ABC': self._cfg(pipe_parm_backend='file', pipe_parm_pipe_tx='tx.txt')})
        tab = win.tab_list[0]
        folder = tab.folder_label.folder
        chosen = os.path.abspath(os.path.join(folder, 'out.txt'))
        with mock.patch.object(self.gpt, 'dialog_dir', side_effect=lambda f: f), \
                mock.patch.object(self.gpt.fd, 'askopenfilenames', return_value=(chosen,)) as ask:
            tab._select_files(tx=True)
        self.assertEqual(ask.call_args[1]['initialdir'], folder)
        self.assertEqual(tab.tx_filename_var.get(), 'out.txt')


@each_theme
class TestPipeToolFits(_PipeWinCase):
    maxDiff = 200
    """ every sub tab of every backend fits in 11 languages, also +10 %, in every theme (KOORDINATION>GUI-2-136,
    R81: "Cancel" and "Pipe on connection" were cut in the handbook pictures - the buttons were placed at fixed
    points of 860x600 and this test ran in the default theme only). The window is 860x600 at least, larger when
    its content asks for it """

    def _misfits(self):
        from gui.gui_classes import guiCL_fit
        rows = []
        for lang in LANGS:
            self.lang = lang
            for backend, extra in (('file', {}), ('tcp-client', {}),
                                   ('serial', {'pipe_be_address': ('/dev/ttyUSB0', 9600)})):
                win = self._win({'1-MD1DEF': self._cfg(call='MD1DEF', proto=True, pipe_parm_backend=backend,
                                                       **extra)})
                win.deiconify()
                win.update()
                for path in guiCL_fit.each_tab(win):
                    win.update()
                    rows += [(lang, backend, path, r) for r in guiCL_fit.overflow(win)]
                win.destroy()
        return rows

    def assertNoMisfits(self):
        rows = self._misfits()
        lines = sorted({f'lang {lang} {backend} {"/".join(path)}: {where.split("pipetoolsettings")[-1]} +{dx}/+{dy}'
                        for lang, backend, path, (where, dx, dy) in rows})
        self.assertEqual(rows, [], '\n' + '\n'.join(lines))

    def test_fits(self):
        self.assertNoMisfits()

    def _cut_labels(self):
        """ [(lang, text, need, has)] buttons of the window whose text is wider than the button shows - a ttk
        width in characters clips the text inside, overflow() does not see that (the button asks for no more) """
        import tkinter.font as tkfont
        cut = []
        for lang in LANGS:
            self.lang = lang
            win = self._win({'1-MD1DEF': self._cfg(call='MD1DEF', proto=True)})
            win.deiconify()
            win.update()
            todo = list(win.winfo_children())
            while todo:
                w = todo.pop()
                todo += w.winfo_children()
                if w.winfo_class() not in ('TButton', 'Button') or not w.winfo_ismapped():
                    continue
                text = str(w.cget('text'))
                if len(text) < 2:
                    continue
                font = w.cget('font') if w.winfo_class() == 'Button' else (
                    ttk.Style(w).lookup('TButton', 'font') or 'TkDefaultFont')
                need = tkfont.Font(root=w, font=font).measure(text)
                if need + 4 > w.winfo_width():
                    cut.append((lang, text, need, w.winfo_width()))
            win.destroy()
        return cut

    def test_fit_button_texts_whole(self):
        """ GUI-2-136: every button shows its whole text (before: DE 'Abbrechen' in width 8, 'Pipe auf
        Verbindung' in width 17 - red on the old layout) """
        self.assertEqual(self._cut_labels(), [])

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        import tkinter.font as tkfont
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        guiCL_fit.scale_fonts(self.root, 1.1)
        try:
            self.assertNoMisfits()
            self.assertEqual(self._cut_labels(), [])
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


@unittest.skipUnless(display_ok(), 'no display (use xvfb-run)')
class TestStationPipePage(_TkCase):
    """ U7-3/4/5 on the pipe page of a pipe station; values without a field are kept """
    CALL = 'MD3QWE-7'

    def setUp(self):
        super().setUp()
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        os.makedirs(os.path.join(tmp, 'u', self.CALL))
        self.stored = getNew_pipe_cfg()
        self.stored.update(pipe_parm_own_call=self.CALL, pipe_parm_port=-1, pipe_parm_backend='tcp-client',
                           pipe_be_address=('192.0.2.10', 10093), pipe_parm_line_mode='text',
                           pipe_be_queue_kib=128, pipe_parm_rx_max_kib=512, pipe_be_reinit_conn=True,
                           pipe_parm_Proto=True, pipe_parm_permanent=True)
        self.set_pipe = mock.Mock()
        for p in (mock.patch('cfg.constant.CFG_data_path', tmp + '/'),
                  mock.patch('cfg.constant.CFG_usertxt_path', 'u/'),
                  mock.patch.object(POPT_CFG, 'get_pipe_CFG_fm_UID', return_value=dict(self.stored)),
                  mock.patch.object(POPT_CFG, 'set_pipe_CFG', self.set_pipe),
                  mock.patch.object(POPT_CFG, 'del_pipe_CFG')):
            p.start()
            self.addCleanup(p.stop)
        self.root.style_name = 'default'

    def _tab(self):
        from cfg.constant import CLI_TYP_PIPE
        from gui.settings.guiStationSettings import StatSetTab
        nb = ttk.Notebook(self.root)
        nb.pack()
        return StatSetTab({'stat_parm_Call': self.CALL, 'stat_parm_cli': CLI_TYP_PIPE}, nb, self.root)

    def test_fields_show_the_stored_values(self):
        tab = self._tab()
        self.assertEqual(tab._pipe_flow.line_var.get(), STR_TABLE_PIPE['pipe_line_text'][0])
        self.assertEqual((tab._pipe_flow.queue_var.get(), tab._pipe_rx_limit.var.get()), ('128', '512'))
        self.assertTrue(tab._pipe_reinit.var.get())
        self.assertIn(os.path.join('pipe', '-1-' + self.CALL), tab._pipe_folder.label.cget('text'))

    def test_save_takes_the_fields(self):
        tab = self._tab()
        tab._pipe_flow.line_var.set(STR_TABLE_PIPE['pipe_line_raw'][0])
        tab._pipe_flow.queue_var.set('32')
        tab._pipe_reinit.var.set(False)
        self.assertEqual(tab.input_errors(), [])
        tab.set_vars_to_cfg()
        cfg = self.set_pipe.call_args[0][0]
        self.assertEqual((cfg['pipe_parm_line_mode'], cfg['pipe_be_queue_kib'], cfg['pipe_parm_rx_max_kib'],
                          cfg['pipe_be_reinit_conn']), ('raw', 32, 512, False))

    def test_save_keeps_the_stored_values_untouched(self):
        tab = self._tab()
        tab.set_vars_to_cfg()
        cfg = self.set_pipe.call_args[0][0]
        self.assertEqual((cfg['pipe_parm_line_mode'], cfg['pipe_be_queue_kib'], cfg['pipe_parm_rx_max_kib'],
                          cfg['pipe_be_reinit_conn']), ('text', 128, 512, True))

    def test_a_buffer_out_of_range_is_an_input_error(self):
        tab = self._tab()
        tab._pipe_flow.queue_var.set('2')
        tab._pipe_rx_limit.var.set('x')
        self.assertEqual(tab.input_errors(), [STR_TABLE_PIPE['pipe_queue_kib'][0],
                                              STR_TABLE_PIPE['pipe_rx_max_kib'][0]])


class TestMapCacheModel(unittest.TestCase):
    """ U7-7 in the model of the general settings """

    def _form(self, gui_cfg):
        from gui.settings import general_model as m
        return m, m.form_from_cfg(gui_cfg, {}, {})

    def test_default_and_stored_value(self):
        m, form = self._form({})
        self.assertEqual(form['map_cache'], '500')
        m, form = self._form({m.MAP_CACHE_KEY: 0})
        self.assertEqual(form['map_cache'], '0')

    def test_collect_and_change(self):
        m, form = self._form({m_key(): 500})
        form['map_cache'] = '1200'
        result, errors = m.collect(form, {m.MAP_CACHE_KEY: 500}, {}, {})
        self.assertEqual((errors, result['gui'][m.MAP_CACHE_KEY]), ([], 1200))
        self.assertIn('gui', m.changed_parts(result, {m.MAP_CACHE_KEY: 500}, {}, {}))
        from cfg.default_config import getNew_maniGUI_parm
        old = getNew_maniGUI_parm()
        old.pop(m.MAP_CACHE_KEY, None)                  # a config from before the key
        m, form = self._form(old)
        self.assertEqual(m.changed_parts(m.collect(form, old, {}, {})[0], old, {}, {}), set())  # missing = default
        form['map_cache'] = '0'
        self.assertEqual(m.changed_parts(m.collect(form, old, {}, {})[0], old, {}, {}), {'gui'})

    def test_out_of_range_is_an_error(self):
        m, form = self._form({})
        for bad in ('-1', '100001', 'x'):
            form['map_cache'] = bad
            _result, errors = m.collect(form, {}, {}, {})
            self.assertEqual([e[0] for e in errors], ['map_cache'], bad)

    def test_a_form_without_the_field_keeps_the_stored_value(self):
        m, form = self._form({m_key(): 700})
        del form['map_cache']
        result, _errors = m.collect(form, {m.MAP_CACHE_KEY: 700}, {}, {})
        self.assertEqual(result['gui'][m.MAP_CACHE_KEY], 700)


def m_key():
    from gui.settings.general_model import MAP_CACHE_KEY
    return MAP_CACHE_KEY


class TestMapCachePage(_TkCase):
    """ U7-7: the field is on the save page and is saved, also into a config from before the key existed """

    def test_saved_into_an_old_config(self):
        from gui.settings.guiGeneralSettings import GeneralSettings
        parm = {'gui_lang': 0}
        with mock.patch.object(POPT_CFG, 'load_guiPARM_main', side_effect=lambda: dict(parm)), \
                mock.patch.object(POPT_CFG, 'save_guiPARM_main', side_effect=parm.update):
            GeneralSettings._keep_map_cache({m_key(): 0})
        self.assertEqual(parm[m_key()], 0)
