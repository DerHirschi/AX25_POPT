import cli  # noqa: F401  (import order: avoids circular imports)
"""
B39 (bbs_forward.md 3.27, KOORDINATION>PLAN-AUTOMATION-57): the dialog 'Fixed routes ...' of the BBS window
(Coordination > PoPT boxes, a button - no tab). Model (rows, checks, answers), the dialog against the facades
bbs.man_routes / man_route_set / man_route_del (mocked, nothing waits in Tk), the button and the P176 register,
and the fit: 11 languages x every theme, +10 % fonts, at 1280x720 and at 1536x810 (each checked). Invented calls only.
"""
import sys
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from cfg.string_tab_man_route import STR_TABLE_MAN_ROUTE
from gui.bbs_gui.bbs_window import man_route_model as mm
from tests.display_ok import display_ok

EN = lambda key: STR_TABLE_MAN_ROUTE.get(key, (key,) * 2)[1]          # noqa: E731
ROUTES = [{'kind': 'call', 'value': 'MD5ABC', 'partner': 'MD2BBX', 'alt_path': False},
          {'kind': 'bbs', 'value': 'MD7BBX', 'partner': 'MD3BBX', 'alt_path': True}]
PARTNERS = ['MD2BBX', 'MD3BBX']
SIZES = ((1280, 720), (1536, 810))


class Model(unittest.TestCase):
    def test_every_text_in_11_languages(self):
        for key, row in STR_TABLE_MAN_ROUTE.items():
            with self.subTest(key=key):
                self.assertEqual(len(row), 11)
                self.assertTrue(all(row))
                self.assertEqual(len({r.count('{}') for r in row}), 1)        # the same fields in every language

    def test_norm_as_the_core(self):
        self.assertEqual(mm.norm_value('call', ' md5abc-7 '), 'MD5ABC')
        self.assertEqual(mm.norm_value('bbs', 'md7bbx.#ab.deu.eu'), 'MD7BBX')
        self.assertEqual(mm.norm_value('call', 'MD7BBX.#AB'), 'MD7BBX.#AB')          # a call keeps it: an error

    def test_check(self):
        self.assertEqual(mm.check('call', 'MD5ABC', 'MD2BBX', PARTNERS), '')
        self.assertEqual(mm.check('x', 'MD5ABC', 'MD2BBX'), 'mr_err_kind')
        self.assertEqual(mm.check('call', ' ', 'MD2BBX'), 'mr_err_value')
        self.assertEqual(mm.check('call', 'MD5ABC.#AB', 'MD2BBX'), 'mr_err_value_bad')
        self.assertEqual(mm.check('call', 'M' * 13, 'MD2BBX'), 'mr_err_value_bad')
        self.assertEqual(mm.check('call', 'MD5ABC', ''), 'mr_err_partner')
        self.assertEqual(mm.check('call', 'MD5ABC', 'MD9XYZ', PARTNERS), 'mr_err_partner_unknown')
        self.assertEqual(mm.check('call', 'MD5ABC', 'MD9XYZ'), '')          # no snapshot: the core decides
        for key in ('mr_err_kind', 'mr_err_value', 'mr_err_value_bad', 'mr_err_partner', 'mr_err_partner_unknown'):
            self.assertIn(key, STR_TABLE_MAN_ROUTE)

    def test_rows_alt_path_is_a_word(self):
        rows = mm.rows(ROUTES + ['bad', {'kind': 'x'}], EN)
        self.assertEqual([r[0] for r in rows], ['call:MD5ABC:MD2BBX', 'bbs:MD7BBX:MD3BBX'])
        self.assertEqual(rows[0][1], ('Call', 'MD5ABC', 'MD2BBX', ''))
        self.assertEqual(rows[1][1][3], EN('mr_note_alt_path'))                 # never colour alone
        self.assertEqual(rows[1][2], ('wait',))
        self.assertEqual(mm.split_iid(rows[1][0]), ('bbs', 'MD7BBX', 'MD3BBX'))

    def test_result_texts(self):
        ok, text = mm.result_text('set', 'MD5ABC', 'MD3BBX', {'ok': True, 'errors': [], 'moved_from': ['md2bbx']}, EN)
        self.assertTrue(ok)
        self.assertIn('MD3BBX', text)
        self.assertIn('MD2BBX', text)                                           # moved_from shown
        ok, text = mm.result_text('del', 'MD5ABC', '', {'ok': True, 'removed_from': ['MD2BBX']}, EN)
        self.assertTrue(ok and 'MD2BBX' in text)
        self.assertEqual(mm.result_text('del', 'MD5ABC', '', {'ok': True, 'removed_from': []}, EN)[1],
                         EN('mr_del_none').format('MD5ABC'))
        ok, text = mm.result_text('set', 'MD5ABC', 'MD3BBX', {'ok': False, 'errors': [['f', 'k', 'v']]}, EN,
                                  lambda errs: ['line of ' + errs[0][1]])
        self.assertFalse(ok)
        self.assertIn('line of k', text)                                        # the cfg_check errors shown


def _tk_root():
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


class Host(tk.Toplevel):
    """ the BBS window as the dialog needs it """
    def __init__(self, root):
        super().__init__(root)
        self._root_win = SimpleNamespace(main_win=root)
        self._tr = EN
        self._route_win = None

    def _wp_partners(self):
        return list(PARTNERS)


class Dialog(unittest.TestCase):
    def setUp(self):
        self.tk_root = _tk_root()
        self.addCleanup(self.tk_root.destroy)
        self.asked, self.called, self.hold = [], [], False
        self.routes = [dict(r) for r in ROUTES]
        self.results = {}

        def query_async(_owner, name, done, /, **args):
            self.asked.append(name)
            if not self.hold:
                done(True, '', [dict(r) for r in self.routes])
            return 5

        def call_result(_owner, name, done, /, **args):
            self.called.append((name, args))
            self.pending = lambda: done(True, '', self.results.get(name))
            if not self.hold:
                self.pending()
            return 9
        from gui.guiMain import ui_access
        for p in (mock.patch.object(ui_access, 'core_query_async', query_async),
                  mock.patch.object(ui_access, 'core_call_result', call_result),
                  mock.patch.object(ui_access, 'core_query_cancel', lambda *_a: None),
                  mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: 1)):
            p.start()
            self.addCleanup(p.stop)
        from gui.bbs_gui.bbs_window.man_route_dlg import ManRouteDialog
        self.host = Host(self.tk_root)
        self.dlg = ManRouteDialog(self.host)
        self.addCleanup(lambda: self.dlg.close())
        self.tk_root.update_idletasks()

    def test_list_on_open(self):
        self.assertEqual(self.asked, ['bbs.man_routes'])
        self.assertEqual(self.dlg._table.tree.get_children(), ('call:MD5ABC:MD2BBX', 'bbs:MD7BBX:MD3BBX'))
        self.assertFalse(self.dlg.busy())
        self.assertIn('disabled', self.dlg._del_btn.state())                     # nothing chosen: no delete

    def test_set_sends_normed_and_shows_moved_from(self):
        self.results['bbs.man_route_set'] = {'ok': True, 'errors': [], 'moved_from': ['MD2BBX']}
        self.dlg._value.insert(0, 'md5abc-3')
        self.dlg._partner.set('md3bbx')
        self.assertTrue(self.dlg.set_route())
        self.assertEqual(self.called, [('bbs.man_route_set', {'kind': 'call', 'value': 'MD5ABC',
                                                              'partner': 'MD3BBX'})])
        self.assertIn('MD2BBX', self.dlg._status.cget('text'))
        self.assertEqual(self.asked, ['bbs.man_routes'] * 2)                      # the list again after a change

    def test_input_error_sends_nothing(self):
        self.dlg._value.insert(0, 'MD5ABC')
        self.dlg._partner.set('MD9XYZ')
        self.assertFalse(self.dlg.set_route())
        self.assertEqual(self.called, [])
        self.assertEqual(self.dlg._status.cget('text'), EN('mr_err_partner_unknown'))

    def test_errors_of_the_core_shown_nothing_reloaded(self):
        self.results['bbs.man_route_set'] = {'ok': False, 'errors': [['fwd_bbs_cfg', 'bbs_err_x', 'MD5ABC']],
                                             'moved_from': []}
        self.dlg._value.insert(0, 'MD5ABC')
        self.dlg._partner.set('MD3BBX')
        self.dlg.set_route()
        self.assertTrue(self.dlg._status.cget('text').startswith(EN('mr_not_saved')))
        self.assertEqual(self.asked, ['bbs.man_routes'])

    def test_row_fills_form_delete_asks_first(self):
        tree = self.dlg._table.tree
        tree.selection_set('bbs:MD7BBX:MD3BBX')
        self.tk_root.update()
        self.assertEqual((self.dlg._form()), ('bbs', 'MD7BBX', 'MD3BBX'))
        self.results['bbs.man_route_del'] = {'ok': True, 'errors': [], 'removed_from': ['MD3BBX']}
        with mock.patch('tkinter.messagebox.askyesno', return_value=False):
            self.assertFalse(self.dlg.del_route())
        self.assertEqual(self.called, [])                                       # counter-check: no means nothing
        with mock.patch('tkinter.messagebox.askyesno', return_value=True):
            self.assertTrue(self.dlg.del_route())
        self.assertEqual(self.called, [('bbs.man_route_del', {'kind': 'bbs', 'value': 'MD7BBX'})])
        self.assertIn('MD3BBX', self.dlg._status.cget('text'))

    def test_busy_while_out_and_one_job_at_a_time(self):
        self.hold = True
        self.dlg._value.insert(0, 'MD5ABC')
        self.dlg._partner.set('MD3BBX')
        self.assertTrue(self.dlg.set_route())
        self.assertTrue(self.dlg.busy())
        self.assertIn('disabled', self.dlg._set_btn.state())
        self.assertFalse(self.dlg.set_route())                                  # a second one is not sent
        self.assertEqual(len(self.called), 1)
        self.results['bbs.man_route_set'] = {'ok': True, 'errors': [], 'moved_from': []}
        self.pending()
        self.assertFalse(self.dlg._job)

    def test_answer_after_close_touches_nothing(self):
        self.hold = True
        self.dlg._value.insert(0, 'MD5ABC')
        self.dlg._partner.set('MD3BBX')
        self.dlg.set_route()
        self.dlg.close()
        self.results['bbs.man_route_set'] = {'ok': True}
        self.pending()                                                           # no TclError

    def test_preset_from_the_message_center(self):
        self.dlg.preset('bbs', 'md7bbx.#ab.deu')
        self.assertEqual(self.dlg._form()[:2], ('bbs', 'MD7BBX'))


class ButtonAndRegister(unittest.TestCase):
    def test_button_in_the_boxes_bar_opens_one_dialog(self):
        from gui.bbs_gui.bbs_window import coord
        src = open(coord.__file__, encoding='utf-8').read()
        self.assertIn("tr('mr_button'), command=self.open_man_route", src)
        self.assertTrue(callable(getattr(coord.CoordTabs, 'open_man_route', None)))

    def test_in_the_p176_register(self):
        from tests.gui_compare import windows
        self.assertIn('bbs:man_route', windows.WINDOWS)

    def test_facades_are_admin(self):
        from core.ui_port.queries import QUERIES
        import bbs.bbs_ui_port_settings  # noqa: F401 - registers them
        from core.ui_port import commands
        self.assertEqual(QUERIES['bbs.man_routes'].role, 'admin')
        for name in ('bbs.man_route_set', 'bbs.man_route_del'):
            self.assertEqual(commands.COMMANDS[name].role, 'admin')


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class Fits(unittest.TestCase):
    """ the dialog at its own size inside 1280x720, no cut widget, every language and theme, +10 % fonts; the
        table with 50 routes, the longest answer line """
    def test_fits(self):
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        from gui.guiMain import ui_access
        from fit_parts import env_slice
        root = _tk_root()
        self.addCleanup(root.destroy)
        routes = [{'kind': 'call' if i % 2 else 'bbs', 'value': f'MD{i % 9 + 1}ABC', 'partner': f'MD{i % 9 + 1}BBX',
                   'alt_path': bool(i % 3)} for i in range(50)]
        style = ttk.Style(root)
        themes = env_slice(__import__('fit_themes').ready(style), 'themes')
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        rows, rests = [], []
        from gui.bbs_gui.bbs_window.man_route_dlg import ManRouteDialog
        with mock.patch.object(ui_access, 'core_query_async', lambda _o, _n, done, **_a: done(True, '', routes) or 1), \
                mock.patch.object(ui_access, 'core_query_cancel', lambda *_a: None):
            try:
                for scale in (1.0, 1.1):
                    guiCL_fit.scale_fonts(root, scale)
                    for theme in themes:
                        style.theme_use(theme)
                        for lang in env_slice(range(len(LANG_IND)), 'langs'):
                            host = Host(root)
                            host._tr = lambda k, lang=lang: STR_TABLE_MAN_ROUTE[k][lang] \
                                if k in STR_TABLE_MAN_ROUTE else k
                            dlg = ManRouteDialog(host)
                            long = max((host._tr(k) for k in STR_TABLE_MAN_ROUTE if k.startswith('mr_err')), key=len)
                            dlg._say(host._tr('mr_not_saved') + '\n' + long + '\n' + long)
                            for _ in range(3):
                                root.update()
                            w, h = dlg.winfo_reqwidth(), dlg.winfo_reqheight()
                            for sw, sh in SIZES:        # the fit duty: 1280x720 and 1536x810
                                if w > sw or h > sh:
                                    rows.append((scale, theme, lang, (sw, sh), 'size', w, h))
                                dlg.geometry(f'{min(w, sw)}x{min(h, sh)}+0+0')
                                for _ in range(2):
                                    root.update()
                                rows += [(scale, theme, lang, (sw, sh), r) for r in guiCL_fit.overflow(dlg)]
                            bar = dlg._set_btn.master
                            rests.append((bar.winfo_width() - bar.winfo_reqwidth(), theme, lang, scale))
                            dlg.close()
                            host.destroy()
            finally:
                style.theme_use(theme0)
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
        self.assertEqual(rows, [])
        rest = min(rests)
        print(f'\nFIT-REST man_route dialog: button row {rest[0]} px (theme {rest[1]}, lang {rest[2]}, '
              f'x{rest[3]}, {len(themes)} themes)', file=sys.stderr)
        self.assertGreaterEqual(rest[0], 0)


if __name__ == '__main__':
    unittest.main()
