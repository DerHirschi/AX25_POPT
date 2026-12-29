import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS settings, tab "Mail-Server": the dialog 'More limits ...' (KOORDINATION>GUI-2-105, with DEV-BBS BBS>GUI-2-31).
The connection limits of POP3, NNTP and SMTP are there, the others stay on the page; same variables, so the form,
the checks and saving are unchanged. The note beside the button: values off the default, or an error of a field in
the dialog (check here or refusal of the core). The dialog fits 1280x720 in every language and theme, +10 % fonts."""
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock

from settings_fit_base import THEMES, PageFitTest, all_langs
from fit_themes import ready as themes_ready

OWNER = SimpleNamespace(get_bbs_link=lambda: None, get_root_pms_cfg=lambda: {})


def spins(widget) -> list:
    out = []
    for child in widget.winfo_children():
        if child.winfo_class() == 'TSpinbox':
            out.append(str(child.cget('textvariable')))
        out += spins(child)
    return out


class TestMoreLimits(PageFitTest):
    def page(self, lang=0):
        from cfg.popt_config import POPT_CFG
        from gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings import BBSMailSrvSettings
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        with mock.patch.object(POPT_CFG, 'get_guiCFG_language', return_value=lang):
            page = BBSMailSrvSettings(top, OWNER)
        page.pack()
        return page

    def test_every_number_once_page_or_dialog(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Mail_Settings as ms
        page = self.page()
        on_page = spins(page)
        win = page.open_more_limits()
        in_dialog = spins(win)
        names = {}
        for variables, keys in ((page._vars, ms.NUM_FIELDS), (page._nvars, ms.NNTP_NUM_FIELDS),
                                (page._svars, ms.SMTP_NUM_FIELDS)):
            names.update({str(variables[k]): k for k in keys})
        on_page = [n for n in on_page if n in names]          # the port spin boxes are no limits
        self.assertEqual(sorted(on_page + in_dialog), sorted(names))
        self.assertEqual(sorted(names[n] for n in in_dialog),
                         sorted(ms.POP3_MORE + ms.NNTP_MORE + ms.SMTP_MORE))
        page.close_more_limits()
        self.assertIsNone(page._more_win)

    def test_dialog_value_goes_into_the_form(self):
        page = self.page()
        page.open_more_limits()
        page._nvars['max_conn_call'].set('2')
        self.assertEqual(page.nntp_form()['max_conn_call'], 2)
        page.close_more_limits()
        self.assertEqual(page.nntp_form()['max_conn_call'], 2)

    def test_note_counts_values_off_default(self):
        page = self.page(1)
        self.assertEqual(page._more_lbl.cget('text'), '')
        page._vars['max_conn'].set('1')
        page._svars['idle_auth'].set('31')
        self.assertEqual(page.more_changed(), 2)
        self.assertIn('2', page._more_lbl.cget('text'))

    def test_error_of_a_dialog_field_marks_button_and_dialog(self):
        """ BBS>GUI-2-31: an error of a field in the dialog reaches the sysop """
        page = self.page(1)
        page.errors = [('nntp:max_conn', 'mailsrv_err_range', '')]
        page._more_note()
        self.assertEqual(page._more_lbl.cget('text'), page._getTabStr('mailsrv_more_error'))
        page.open_more_limits()
        self.assertIn('NNTP', page._more_err.cget('text'))
        page.errors = []
        page._applied(('ok', {'ok': False, 'errors': [('idle_auth', 'mailsrv_err_range')]}), 'smtp:')
        self.assertIn('SMTP', page._more_err.cget('text'))
        page._applied(('ok', {'ok': True}), 'smtp:')
        self.assertEqual(page._more_err.cget('text'), '')
        page.close_more_limits()

    def test_error_of_a_page_field_does_not_mark(self):
        page = self.page(1)
        page.errors = [('nntp:max_size', 'mailsrv_err_range', '')]
        page._more_note()
        self.assertNotEqual(page._more_lbl.cget('text'), page._getTabStr('mailsrv_more_error'))

    def test_dialog_tips_leave_with_the_dialog(self):
        page = self.page()
        before = len(page._tips)
        page.open_more_limits()
        self.assertGreater(len(page._tips), before)
        page.close_more_limits()
        self.assertEqual(len(page._tips), before)

    def test_dialog_fits_every_language_theme_wider_fonts(self):
        import tkinter.font as tkfont
        from tkinter import ttk
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        theme0 = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            for factor in (1.0, 1.1):
                for name, size in sizes.items():
                    tkfont.nametofont(name).configure(size=size)
                guiCL_fit.scale_fonts(self.root, factor)
                for theme in [t for t in THEMES if t in themes_ready(style)]:
                    style.theme_use(theme)
                    for lang in all_langs():
                        page = self.page(lang)
                        page._vars['max_conn'].set('1')
                        page.errors = [('nntp:idle_trans', 'mailsrv_err_range', ''),
                                       ('smtp:max_conn_ip', 'mailsrv_err_range', '')]
                        win = page.open_more_limits()
                        for _ in range(3):
                            win.update()
                        w, h = win.winfo_reqwidth(), win.winfo_reqheight()
                        if w > 1280 - 40 or h > 720 - 60:
                            bad.append((factor, theme, lang, 'size', w, h))
                        bad += [(factor, theme, lang) + row for row in guiCL_fit.overflow(win)]
                        page.close_more_limits()
                        page.master.destroy()
        finally:
            style.theme_use(theme0)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [])


if __name__ == '__main__':
    unittest.main()
