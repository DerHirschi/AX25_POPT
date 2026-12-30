"""R65 L7 (gap audit, KOORDINATION): the mail footer (config area pms_footer, PRIO 90) in the BBS settings - the
Tk-free model (footer_model) and the group (FooterGroup) over a DirectLink: read with cfg.get, the grey preview
from bbs.footer_info's version / features / charset digit and the form, saved with cfg.set only when changed.
Counter checks: a broken line is no save, a stale version is said and nothing is written. Calls MD<n>xxx only."""
import cli  # noqa: F401  (import order)
import copy
import os
import unittest
from unittest import mock

import bbs.bbs_ui_port_msg  # noqa: F401  (registers bbs.footer_info)
import core.ui_port.cfg_port  # noqa: F401  (registers cfg.get / cfg.set)
from bbs import bbs_mail_footer as mf
from gui.bbs_gui.bbs_settings import footer_model as fm
from tests.display_ok import display_ok

ON = {'on': True, 'full_version': True, 'machine': True, 'bl': False, 'auto': True, 'extra': ''}
INFO = {'ver': '2.127.80', 'f': '7N', 'cs': 4}


class TestModel(unittest.TestCase):
    def test_form_and_defaults(self):
        self.assertEqual(fm.form_from_cfg(None), {'on': True, 'full_version': True, 'machine': True, 'bl': True,
                                                    'auto': True, 'extra': ''})
        form = fm.form_from_cfg({'on': False, 'extra': '73 de MD2BBS'})
        self.assertEqual(form, {'on': False, 'full_version': True, 'machine': True, 'bl': True, 'auto': True,
                                'extra': '73 de MD2BBS'})

    def test_collect_keeps_the_other_keys(self):
        new, errors = fm.collect(ON, {'on': False, 'extra': '  73 de MD2BBS  '})
        self.assertEqual(errors, [])
        self.assertEqual(new, dict(ON, on=False, extra='73 de MD2BBS'))

    def test_bad_line_is_an_error(self):
        for extra, key in (('/ex', 'bbs_err_footer_extra'), ('---', 'bbs_err_footer_extra'),
                           ('go_7+. x', 'bbs_err_footer_extra'), ('x' * 80, 'bbs_err_footer_long')):
            with self.subTest(extra=extra):
                new, errors = fm.collect(ON, {'on': True, 'extra': extra})
                self.assertEqual([e[:2] for e in errors], [('footer_extra', key)])
                self.assertEqual(new['extra'], '')          # never the bad line
        self.assertEqual(fm.collect(ON, {'on': True, 'extra': 'x' * 79})[1], [])     # counter: 79 is fine

    def test_preview(self):
        text = fm.preview(ON, {'on': True, 'extra': '73 de MD2BBS'}, INFO)
        self.assertEqual(text.split('\n'), [mf.SEP, mf.HUMAN + '2.127.80', 'PoPT: v=1 sw=2.127.80 cs=4 f=7N',
                                            '73 de MD2BBS'])
        # the same block a mail gets (spec 3.1): parsed as one
        self.assertEqual(mf.parse_footer('Hi\r\r' + text.replace('\n', '\r') + '\r')['sw'], '2.127.80')

    def test_no_preview(self):
        self.assertEqual(fm.preview(ON, {'on': False, 'extra': ''}, INFO), '')
        self.assertEqual(fm.preview(ON, {'on': True, 'extra': ''}, None), '')          # core not answered
        self.assertEqual(fm.preview(ON, {'on': True, 'extra': '/ex'}, INFO), '')       # the line is wrong
        self.assertEqual(fm.preview(ON, {'on': True, 'extra': ''}, {'f': '7N'}), '')   # no version


class TestDialog(unittest.TestCase):
    """ decision E: one line in General (switch + Edit...), the modal dialog saves only at OK """
    @classmethod
    def setUpClass(cls):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        import tkinter as tk
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def setUp(self):
        from cfg.popt_config import POPT_CFG
        self.cfg = POPT_CFG
        patch = mock.patch.dict(POPT_CFG._config, {'pms_footer': copy.deepcopy(ON)})
        patch.start()
        self.addCleanup(patch.stop)
        save = mock.patch.object(POPT_CFG, 'request_save', create=True)
        save.start()
        self.addCleanup(save.stop)
        from bbs_settings_link import DirectLink
        bbs = mock.Mock()
        bbs.get_bid.return_value = 1
        self.link = DirectLink(bbs)

    def spin(self):
        for _ in range(4):
            self.root.update()

    def dialog(self, on=None):
        from fnc.str_fnc import get_strTab
        from gui.bbs_gui.bbs_settings.footer_group import FooterArea, FooterDialog
        area = FooterArea(self.link)
        area.read(self.root, lambda _ok: None)
        self.spin()
        self.done = []
        dlg = FooterDialog(self.root, self.link, area, lambda k: get_strTab(k, 0),
                           lambda k: get_strTab(k, 0, warning=False), 0, on=on, done=self.done.append)
        self.addCleanup(lambda: dlg.winfo_exists() and dlg.destroy())
        self.spin()
        return dlg

    def asked_set(self):
        return [a for n, a in self.link.asked if n == 'cfg.set']

    def test_preview_follows_the_form(self):
        dlg = self.dialog()
        grp = dlg.group
        self.assertIn(mf.HUMAN, grp._preview.cget('text'))
        grp._extra.set('73 de MD2BBS')
        self.assertTrue(grp._preview.cget('text').endswith('\n73 de MD2BBS'))
        grp._on.set(False)
        self.assertEqual(grp._preview.cget('text'), '')

    def test_ok_saves_cancel_does_not(self):
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')
        dlg.cancel()
        self.spin()
        self.assertEqual(self.asked_set(), [])                  # counter: Cancel writes nothing
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')
        dlg.ok()
        self.spin()
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, extra='73 de MD2BBS'))
        self.assertFalse(dlg.winfo_exists())
        self.assertEqual(self.done, [{'on': True, 'full_version': True, 'machine': True, 'bl': False, 'auto': True,
                                       'extra': '73 de MD2BBS'}])

    def test_ok_unchanged_sends_nothing(self):
        dlg = self.dialog()
        dlg.ok()
        self.spin()
        self.assertEqual(self.asked_set(), [])
        self.assertEqual(self.done, [{'on': True, 'full_version': True, 'machine': True, 'bl': False, 'auto': True,
                                       'extra': ''}])

    def test_bad_line_stays_open(self):
        dlg = self.dialog()
        dlg.group._extra.set('/ex')
        dlg.ok()
        self.spin()
        self.assertTrue(dlg.winfo_exists())
        self.assertIn('⚠', dlg._note.cget('text'))
        self.assertEqual(self.asked_set(), [])

    def test_stale_version_said_form_kept(self):
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')
        self.cfg.versions.bump('pms_footer')                # changed elsewhere meanwhile
        dlg.ok()
        self.spin()
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)
        self.assertTrue(dlg.winfo_exists())
        self.assertIn('StaleVersion', dlg._note.cget('text'))
        self.assertEqual(dlg.group.form_now()['extra'], '73 de MD2BBS')

    def test_core_gone_says_why(self):
        """ GUI-2>KOORDINATION-162 Fund 2: core not connected - OK said 'Mail footer not saved: -'; now the reason
            (no connection to the core), the dialog stays open, nothing is sent. Counter: with the core it saves """
        from gui.bbs_gui.bbs_settings.bbs_link import BbsLink, NO_CORE
        link, self.link = self.link, BbsLink(object())          # a main window without a UiClient: the real link
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')
        dlg.ok()
        self.spin()
        self.assertTrue(dlg.winfo_exists())
        self.assertIn(NO_CORE, dlg._note.cget('text'))
        self.assertNotIn(': -', dlg._note.cget('text'))
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), ON)
        dlg.destroy()
        self.link = link
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')
        dlg.ok()
        self.spin()
        self.assertFalse(dlg.winfo_exists())

    def test_save_without_reason_says_no_core(self):
        """ a cfg.set answer without a text is said as 'no connection to the core', never '-' """
        from gui.bbs_gui.bbs_settings.bbs_link import NO_CORE, Request
        dlg = self.dialog()
        dlg.group._extra.set('73 de MD2BBS')

        def no_text(name, **args):
            req = Request()
            req._slot = ('err', '')
            return req
        with mock.patch.object(self.link, 'request', side_effect=no_text):
            dlg.ok()
            self.spin()
        self.assertTrue(dlg.winfo_exists())
        self.assertIn(NO_CORE, dlg._note.cget('text'))

    def test_full_version_switch(self):
        """ SECURITY>BBS-61 KANN 1: the switch with its help line; the preview changes at once; saved at OK """
        from fnc.str_fnc import get_strTab
        dlg = self.dialog()
        grp = dlg.group
        self.assertEqual(grp._full_help.cget('text'), get_strTab('bbs_help_footer_full_version', 0))
        self.assertIn(mf.HUMAN + '2.127.', grp.preview_text())
        full = grp.preview_text().split('\n')[1]
        grp._full.set(False)
        short = grp._preview.cget('text').split('\n')
        self.assertNotEqual(short[1], full)
        self.assertEqual(short[1].count('.'), full.count('.') - 1)      # main version only
        self.assertIn(' sw=' + short[1][len(mf.HUMAN):] + ' ', short[2])
        dlg.ok()
        self.spin()
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, full_version=False))

    def test_window_switch_keeps_full_version(self):
        """ counter: the switch of the tab saves on only, full_version stays as it is """
        from gui.bbs_gui.bbs_settings import footer_model as model
        new = model.collect(dict(ON, full_version=False), {'on': False, 'extra': ''})[0]
        self.assertFalse(new['full_version'])

    def test_switch_off_still_shows_what_would_be_added(self):
        dlg = self.dialog(on=False)
        self.assertEqual(dlg.group.form_now()['on'], False)
        dlg.group._on.set(True)
        self.assertIn(mf.HUMAN, dlg.group._preview.cget('text'))


class TestGeneralLine(TestDialog):
    """ the line in the tab General: switch saved with the window (own cfg.set), Edit... works with it off """

    def tab(self):
        from gui.bbs_gui.bbs_settings.guiBBS_General_Settings import BBSGeneralSettings
        from types import SimpleNamespace
        import tkinter as tk
        from tkinter import ttk
        nb = ttk.Frame(self.root)
        self.addCleanup(nb.destroy)
        from cfg.default_config import getNew_BBS_cfg
        pms = dict(getNew_BBS_cfg(), user='MD1BBS', sysop='MD1ABC', regio='#HH.DEU.EU')
        root_win = SimpleNamespace(get_root_pms_cfg=lambda: pms, get_bbs_link=lambda: self.link,
                                   sysMsg_to_monitor=mock.Mock())
        with mock.patch('gui.bbs_gui.bbs_settings.guiBBS_General_Settings.link_of', lambda _r: self.link):
            tab = BBSGeneralSettings(nb, root_win)
        tab.pack()
        self.spin()
        self.assertIsInstance(tab._footer_on, tk.BooleanVar)
        return tab

    def test_switch_saved_with_the_window(self):
        tab = self.tab()
        self.assertFalse(tab.has_changes())
        from fnc.str_fnc import get_strTab
        self.assertEqual(str(tab._footer_btn.cget('text')), get_strTab('bbs_footer_edit', tab._lang))
        tab._footer_on.set(False)
        self.assertTrue(tab.has_changes())
        tab.save_config()
        self.assertEqual(tab.errors, [])
        self.spin()
        self.assertEqual(self.asked_set(), [])          # BBS-hunt R65: only after the window's apply
        done = []
        tab.save_own(lambda ok, text='': done.append((ok, text)))
        self.spin()
        self.assertEqual(done, [(True, '')])
        self.assertEqual(self.cfg.get_CFG_by_key('pms_footer'), dict(ON, on=False))
        self.assertFalse(tab._footer_changed())

    def test_unchanged_switch_sends_nothing(self):
        tab = self.tab()
        tab.save_config()
        done = []
        tab.save_own(lambda ok, text='': done.append(ok))
        self.spin()
        self.assertEqual(done, [True])
        self.assertEqual(self.asked_set(), [])
