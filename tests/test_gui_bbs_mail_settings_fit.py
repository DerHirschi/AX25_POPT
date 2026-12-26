import cli  # noqa: F401  (import order: avoids circular imports)
"""BBS settings, tab "Mail-Server" (KOORDINATION>BBS-126): no scroll bar at 1280x720 and 1536x810, with the plain
text warning, a long state line, a full user list and a long user message, in every language, every ttk theme and
with 10 % wider fonts. The tab reaches the core only through its link (here none / a recording stand-in)."""
import unittest
from types import SimpleNamespace

from settings_fit_base import THEMES, PageFitTest, all_langs

OWNER = SimpleNamespace(get_bbs_link=lambda: None, get_root_pms_cfg=lambda: {})


def page_cls():
    from gui.bbs_gui.bbs_settings.guiBBS_Mail_Settings import BBSMailSrvSettings
    return BBSMailSrvSettings


def filled(page):
    page._vars['allow_plain'].set(True)
    page._vars['tls_cert'].set('/etc/popt/' + 'x' * 60 + '/cert.pem')
    if hasattr(page, '_nvars'):                 # NNTP section (R58, BBS-141): its longest values too
        page._nvars['allow_plain'].set(True)
        page._nvars['tls_key'].set('/etc/popt/' + 'y' * 60 + '/key.pem')
        page._nvars['hide_rubrics'].set(' '.join(f'RUBRIK{n:02d}' for n in range(20)))
    if hasattr(page, '_svars'):                 # SMTP section (R70): its longest values too
        page._svars['allow_plain'].set(True)
        page._svars['tls_cert'].set('/etc/popt/' + 'z' * 60 + '/smtp.pem')
        for key in ('day_pn', 'day_bl'):
            page._svars[key].set('100000')
    page._plain_note()
    page._state_answer(('ok', {'pop3': {'running': True, 'bind': '2001:db8:1234:5678::10', 'port': 10094,
                                        'clients': 8, 'tls': True},
                               'nntp': {'running': True, 'bind': '2001:db8:1234:5678::11', 'port': 10095,
                                        'clients': 8, 'tls': True},
                               'smtp': {'running': True, 'bind': '2001:db8:1234:5678::12', 'port': 10096,
                                        'clients': 4, 'tls': True}}))
    if hasattr(page, '_users_answer'):          # before R70 the users were in this tab
        filled_access(page)


def access_cls():
    from gui.bbs_gui.bbs_settings.guiBBS_MailAccess_Settings import BBSMailAccessSettings
    return BBSMailAccessSettings


def filled_access(page):
    """ tab Mail-Zugang (R70, N179): a full list and the longest answer """
    page._users_answer(('ok', [{'call': f'MD{n}ABC', 'access': n % 2 == 0, 'pw': n % 3 == 0} for n in range(1, 40)]))
    page._user_msg.configure(text=page._getTabStr('box_mailpw_not_here').strip())


class TestMailTabFits(PageFitTest):
    def test_fits(self):
        self.assertFits(page_cls(), owner=OWNER, prepare=filled)

    def test_fits_every_language_theme_wider_fonts(self):
        self.assertFitsWiderFonts(page_cls(), owner=OWNER, prepare=filled, langs=all_langs(), themes=THEMES)


class TestMailAccessTabFits(PageFitTest):
    def test_fits(self):
        self.assertFits(access_cls(), owner=OWNER, prepare=filled_access)

    def test_fits_every_language_theme_wider_fonts(self):
        self.assertFitsWiderFonts(access_cls(), owner=OWNER, prepare=filled_access, langs=all_langs(), themes=THEMES)


class TestMailTabForm(PageFitTest):
    """ the form <-> config and the save path of the window, with a recording link """

    def make(self, answers=None, cls=None):
        import tkinter as tk
        from tkinter import ttk
        from gui.bbs_gui.bbs_settings.bbs_link import Request

        asked = []

        class Link:
            def request(self, name, **args):
                asked.append((name, args))
                req = Request()
                req.finish(True, result=(answers or {}).get(name))
                return req
            query_then = request
        owner = SimpleNamespace(get_bbs_link=lambda: Link(), get_root_pms_cfg=lambda: {})
        top = tk.Toplevel(self.root)
        self.addCleanup(top.destroy)
        nb = ttk.Notebook(top)
        page = (cls or page_cls())(nb, owner)
        return page, asked

    CFG = {'pop3': {'on': True, 'bind': '127.0.0.1', 'port': 10094, 'tls_cert': '', 'tls_key': '',
                    'allow_plain': False, 'dele_mode': 'trash', 'max_conn': 8, 'max_conn_ip': 3, 'max_msgs': 500,
                    'max_size': 2 * 1024 * 1024, 'idle_auth': 60, 'idle_trans': 600}}

    def test_load_unchanged_save_nothing(self):
        page, asked = self.make({'bbs.mailsrv_cfg': self.CFG})
        self.assertEqual(page._vars['max_size'].get(), '2048')     # kB in the form
        self.assertFalse(page.has_changes())
        asked.clear()
        page.save_config()
        self.assertEqual(asked, [])

    def test_change_sends_apply(self):
        page, asked = self.make({'bbs.mailsrv_cfg': self.CFG, 'bbs.mailsrv_apply': {'ok': True, 'errors': []}})
        page._vars['port'].set('10095')
        self.assertTrue(page.has_changes())
        asked.clear()
        page.save_config()
        self.assertEqual(asked, [])                 # BBS-hunt R65: sent only after the window's apply
        page.save_own(lambda ok, text='': None)
        self.assertEqual(asked[0][0], 'bbs.mailsrv_apply')
        self.assertEqual(asked[0][1]['cfg']['pop3']['port'], 10095)
        self.assertEqual(asked[0][1]['cfg']['pop3']['max_size'], 2 * 1024 * 1024)

    def test_bad_value_is_an_error_of_the_tab(self):
        page, asked = self.make({'bbs.mailsrv_cfg': self.CFG})
        page._vars['port'].set('80')
        asked.clear()
        page.save_config()
        self.assertEqual(asked, [])
        self.assertEqual([e[0] for e in page.errors], ['port'])
        self.assertTrue(page.error_lines()[0])

    def test_password_fields_emptied(self):
        page, asked = self.make({'bbs.mailsrv_set_pw': ''}, cls=access_cls())
        page._call_var.set('md1xyz')
        page._pw1.set('geheim-beispiel')
        page._pw2.set('anders-beispiel')
        page._set_pw()
        self.assertEqual((page._pw1.get(), page._pw2.get()), ('', ''))
        self.assertNotIn('bbs.mailsrv_set_pw', [a[0] for a in asked])         # differ: nothing sent
        page._pw1.set('geheim-beispiel')
        page._pw2.set('geheim-beispiel')
        page._set_pw()
        self.assertEqual([a for a in asked if a[0] == 'bbs.mailsrv_set_pw'],
                         [('bbs.mailsrv_set_pw', {'call': 'MD1XYZ', 'password': 'geheim-beispiel'})])
        self.assertEqual((page._pw1.get(), page._pw2.get()), ('', ''))


if __name__ == '__main__':
    unittest.main()
