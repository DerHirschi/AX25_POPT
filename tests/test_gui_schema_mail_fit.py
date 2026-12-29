"""R63: the schema window with the MAIL box and the APRS server line in APRS-IS (POP3 + NNTP + SMTP, bbs.mailsrv_state over the S2 facade) fits without
scrolling at 1280x720 and 1536x810: 11 languages, +10 % fonts, the themes default/clam/alt/classic (two parts:
this module default + clam, test_gui_schema_mail_fit_2 alt + classic). Calls MD<n>xxx, RFC 5737 addresses."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tkinter as tk
import tkinter.font as tkfont
import tkinter.ttk as ttk
import unittest
from unittest import mock

from cfg.popt_config import POPT_CFG
from core.ui_port.plain import freeze, plain
from fake_ui_client import FakeUiClient
from gui.schema import sources as src
from gui.schema.model import NBSP
from test_gui_schema_no_box_crossing import cases
from tests.display_ok import display_ok

MAIL = {'pop3': {'running': True, 'problem': '', 'bind': '192.0.2.5', 'port': 10094, 'clients': 2, 'logged_in': 1,
                 'tls': True, 'tls_reason': '', 'on': True, 'allow_plain': False, 'security': True},
        'nntp': {'running': True, 'problem': '', 'bind': '192.0.2.5', 'port': 10095, 'clients': 0, 'logged_in': 0,
                 'tls': False, 'tls_reason': 'tls_off', 'on': True, 'allow_plain': True, 'security': True},
        # R73 (user): SMTP in the box too (bbs.mailsrv_state since R70)
        'smtp': {'running': True, 'problem': '', 'bind': '192.0.2.5', 'port': 10096, 'clients': 1, 'logged_in': 1,
                 'tls': True, 'tls_reason': '', 'on': True, 'allow_plain': False, 'security': True}}
APRS_SRV = {'running': True, 'problem': '', 'clients': 3, 'exposure': 'public'}   # R63: line in APRS-IS
THEMES = (('default', 'clam'), ('alt', 'classic'), ('awdark', 'awlight'))   # part 3: GUI-2-101, needs awthemes


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestMailBoxFits(unittest.TestCase):
    PART = 0

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        self.lang = 0
        for patch in (mock.patch.object(POPT_CFG, 'get_guiCFG_language', lambda: self.lang),
                      mock.patch.object(POPT_CFG, 'get_guiPARM_main_param_by_key', lambda key: None),
                      mock.patch('gui.schema.frame.gui_cfg_merge', lambda *a: None)):
            patch.start()
            self.addCleanup(patch.stop)
        self.mail = MAIL
        self.ui = FakeUiClient(queries={'schema.state': lambda: dict(cases()['many_ip']),
                                        'bbs.mailsrv_state': lambda: freeze(plain(self.mail)),
                                        'aprs.srv_status': lambda: freeze(plain(APRS_SRV))})

    def window(self, geo):
        from gui.schema.frame import SystemSchemaFrame
        top = tk.Toplevel(self.root)
        top.geometry(geo + '+0+0')
        frame = SystemSchemaFrame(top, mock.MagicMock(), source=src.FacadeSource(self.ui))
        frame.pack(fill='both', expand=True)
        frame.tick()
        for _ in range(3):
            top.update()
        self.addCleanup(lambda: top.winfo_exists() and top.destroy())
        return top, frame

    def test_mail_box_drawn_without_cut(self):
        """ the usual station (demo: 4 ports): both servers protected, German and English, both sizes: whole;
            'nur lokal', plain on the network (one line more) or very many ports: cut only with the tooltip (R48),
            as the WEB box """
        self.ui.queries['schema.state'] = lambda: dict(cases()['demo'])
        self.mail = {'pop3': MAIL['pop3'], 'nntp': dict(MAIL['nntp'], tls=True), 'smtp': MAIL['smtp']}
        for lang in (0, 1):
            self.lang = lang
            for geo in ('1280x720', '1536x810'):
                top, frame = self.window(geo)
                canvas = frame.canvas
                texts = [canvas.itemcget(i, 'text') for i in canvas.find_all() if canvas.type(i) == 'text']
                self.assertIn('MAIL', ' '.join(texts))
                self.assertIn(f'POP3 ●{NBSP}2 · TLS\nNNTP ● · TLS\nSMTP ●{NBSP}1 · TLS', texts)
                self.assertFalse(any('192.0.2.5' in t for t in texts))          # addresses: detail panel only
                self.assertFalse(canvas._cut.get('mail'), (lang, geo))
                top.destroy()
        self.mail, self.lang = MAIL, 0                       # cut: the tooltip has every line
        top, frame = self.window('1280x720')
        if frame.canvas._cut.get('mail'):
            self.assertIn('⚠ NNTP unverschlüsselt', frame.canvas.full_text('mail').split('\n'))

    def test_fits_in_every_language_and_theme(self):
        from cfg.constant import LANG_IND
        from gui.gui_classes import guiCL_fit
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)          # GUI-2-101: awdark/awlight loaded
        old_theme = style.theme_use()
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        bad = []
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            for theme in THEMES[self.PART]:
                style.theme_use(theme)
                for lang in range(len(LANG_IND)):
                    self.lang = lang
                    for geo in ('1280x720', '1536x810'):
                        top, frame = self.window(geo)
                        for shown in (True, False):
                            frame.show_table(shown)
                            bad += [(theme, lang, geo, shown, r) for r in guiCL_fit.fit_report(top)]
                        top.destroy()
        finally:
            style.theme_use(old_theme)
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)
        self.assertEqual(bad, [], bad[:4])


if __name__ == '__main__':
    unittest.main()
