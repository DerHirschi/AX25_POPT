"""
PRIO 135 / 136 (R75): the connect dialog of the remote GUI and the field "Allowed host names".
(a) tooltip and help at the field: the name or address of THIS station as the client types it, not the client's
    address - in 11 languages; a '?' beside the field, the help topic fern_gui says it too.
(b) an allowed_hosts entry without a port is for the listener's port (web/server._make_allowed_hosts: before, the
    Host header 'name:port' never matched an entry 'name').
(c) a refused Host header writes one log line at the server (throttled): the name as it came, an address and the
    client only masked (mask_host); the gui listener answers 'host name not allowed'.
(d) the client tells the kinds of 'Refused' apart (host, plain address without TLS, too many remote GUIs), each
    its own text in 11 languages; the login refusal says password, account or brake (one answer on purpose).
(e) PRIO 136: the PoPT logo in the title bar of "connect to station", the start choice and the login mask, small in
    the start choice and in the login mask - one helper gui/popt_logo.set_window_icon.
Calls MD<n>xxx, addresses RFC 5737 / loopback, ports 10093+n.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import logging
import os
import tempfile
import tkinter as tk
import unittest
from tkinter import ttk
from types import SimpleNamespace as NS
from unittest import mock

from cfg.log_helpers import mask_host
from cfg_tmpdir import TmpDataDirMixin
from gui.remote_connect import connect_model as cm
from web import server as ws
from tests.display_ok import display_ok

LANGS = 11
PORT = 10093


def tr(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 0)


def _listener(entries, host='0.0.0.0'):
    """ a WebListener with only what _make_allowed_hosts and host_allowed read """
    lst = object.__new__(ws.WebListener)
    lst.cfg = {'host': host, 'allowed_hosts': list(entries)}
    lst._allowed_hosts = lst._make_allowed_hosts(PORT)
    lst.area = 'gui'
    lst.security = NS(service='gui')
    return lst


class TestAllowedHostsPort(unittest.TestCase):
    """ (b) """

    def test_entry_without_port_is_for_the_listener_port(self):
        lst = _listener(['popt.home', '10.0.0.5', 'Station.Example.org'])
        for host in ('popt.home:10093', 'POPT.home:10093', '10.0.0.5:10093', 'station.example.org:10093',
                     'popt.home'):
            with self.subTest(host=host):
                self.assertTrue(lst.host_allowed(host))
        for host in ('popt.home:10094', '10.0.0.6:10093', 'other.home:10093', ''):
            with self.subTest(host=host):
                self.assertFalse(lst.host_allowed(host))

    def test_entry_with_port_stays_exact(self):
        lst = _listener(['popt.home:10095'])
        self.assertTrue(lst.host_allowed('popt.home:10095'))
        self.assertFalse(lst.host_allowed('popt.home:10093'))
        self.assertFalse(lst.host_allowed('popt.home'))

    def test_ipv6(self):
        lst = _listener(['2001:db8::5', '[2001:db8::6]', '[2001:db8::7]:10096'])
        self.assertTrue(lst.host_allowed('[2001:db8::5]:10093'))
        self.assertTrue(lst.host_allowed('[2001:db8::6]:10093'))
        self.assertTrue(lst.host_allowed('[2001:db8::7]:10096'))
        self.assertFalse(lst.host_allowed('[2001:db8::7]:10093'))

    def test_bind_address_and_loopback_as_before(self):
        lst = _listener([], host='192.0.2.9')
        for host in ('192.0.2.9:10093', '127.0.0.1:10093', 'localhost:10093', '[::1]:10093'):
            self.assertTrue(lst.host_allowed(host))
        self.assertFalse(lst.host_allowed('192.0.2.9'))

    def test_with_port_helper(self):
        self.assertEqual(ws._with_port(' ', PORT), [])
        self.assertEqual(ws._with_port('a.example:1', PORT), ['a.example:1'])


class TestRefusedHostLog(unittest.TestCase):
    """ (c) """

    def test_name_shown_address_masked(self):
        self.assertEqual(ws.host_shown('popt.home:10093'), 'popt.home:10093')
        self.assertEqual(ws.host_shown('192.0.2.7:10093'), mask_host('192.0.2.7'))
        self.assertEqual(ws.host_shown('[2001:db8::5]:10093'), mask_host('2001:db8::5'))
        self.assertEqual(ws.host_shown('192.0.2.8'), mask_host('192.0.2.8'))
        self.assertEqual(ws.host_shown(''), '(none)')
        self.assertNotIn('\x1b', ws.host_shown('bad\x1bname'))

    def test_one_throttled_line(self):
        from cfg import log_helpers
        lst = _listener([])
        with mock.patch.object(log_helpers, '_THROTTLE', log_helpers.Throttle(60.0)), \
                self.assertLogs('PoPT', level='WARNING') as logs:
            lst.host_refused('popt.home:10093', '192.0.2.44')
            lst.host_refused('192.0.2.45:10093', '192.0.2.44')
        self.assertEqual(len(logs.output), 1)
        line = logs.output[0]
        self.assertIn('popt.home:10093', line)
        self.assertIn(mask_host('192.0.2.44'), line)
        self.assertNotIn('192.0.2.44', line)


class TestGuiListenerHostAnswer(unittest.TestCase):
    """ (c) over the real gui listener: a Host header not on the list - 403 'host name not allowed' and the line """

    def test_refused_host_answer_and_log(self):
        import test_gui_listener_loopback_r66 as L

        class Env(L.Env):
            def runTest(inner):
                c = inner.conn()
                with self.assertLogs('PoPT', level='WARNING') as logs:
                    status, answer, _ = inner.send(c, 'POST', '/gui/v1/login', {'call': 'MD1ABC'},
                                                   headers={'Host': 'popt.example:10093'})
                inner.assertEqual(status, 403)
                inner.assertEqual(answer, {'error': 'Refused', 'msg': 'host name not allowed'})
                inner.assertTrue(any('popt.example:10093' in x and 'not an allowed host name' in x
                                     for x in logs.output), logs.output)
                inner.assertEqual(cm.error_kind(f"Refused: {answer['msg']}"), 'refused_host')
        result = unittest.TestResult()
        Env().run(result)
        self.assertEqual(result.errors + result.failures, [])


class TestRefusedKinds(unittest.TestCase):
    """ (d) """

    def test_kinds(self):
        from core.ui_port.net import client as nc
        from web.gui_listener import HOST_REFUSED
        self.assertEqual(cm.error_kind(nc._error_text('Refused', HOST_REFUSED)), 'refused_host')
        self.assertEqual(cm.error_kind('Refused: without TLS only this computer or home network addresses'),
                         'refused_plain')
        self.assertEqual(cm.error_kind('Refused: too many remote GUIs logged in'), 'refused_full')
        self.assertEqual(cm.error_kind('Refused: this connection already belongs to a login'), 'refused')
        self.assertEqual(cm.error_kind('Refused'), 'refused')
        self.assertEqual(cm.error_kind('AuthFailed: login failed'), 'auth')

    def test_client_plain_text_is_the_one_read(self):
        src = open(os.path.join(os.path.dirname(cm.__file__), '..', '..', 'core', 'ui_port', 'net', 'client.py'),
                   encoding='utf-8').read()
        self.assertIn("'Refused: without TLS only after the warning to a public address'", src)   # WEB-68
        api = open(os.path.join(os.path.dirname(cm.__file__), '..', '..', 'core', 'ui_port', 'net', 'api.py'),
                   encoding='utf-8').read()
        self.assertIn("Refused('too many remote GUIs logged in')", api)

    def test_texts_in_every_language(self):
        from cfg.string_tab_remote import STR_TABLE_REMOTE
        keys = [f'rcon_err_{sub}' for _m, sub in cm.REFUSED_KINDS] + ['rcon_err_refused', 'rcon_err_auth']
        for key in keys:
            with self.subTest(key=key):
                row = STR_TABLE_REMOTE[key]
                self.assertEqual(len(row), LANGS)
                self.assertEqual(len(set(row)), LANGS)
        texts = {STR_TABLE_REMOTE[k][0] for k in keys}
        self.assertEqual(len(texts), len(keys))             # each its own text
        for row in STR_TABLE_REMOTE['rcon_err_refused_host']:
            self.assertEqual(row.count('{}'), 1)
        self.assertNotIn('Rechnernamen', STR_TABLE_REMOTE['rcon_err_refused'][0])


class TestHostsFieldTexts(unittest.TestCase):
    """ (a) """

    def test_tooltip_and_help(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        for key in ('rgui_tip_hosts', 'rgui_help_hosts'):
            row = STR_TABLE_MON[key]
            with self.subTest(key=key):
                self.assertEqual(len(row), LANGS)
                self.assertEqual(len(set(row)), LANGS)
        self.assertIn('DIESER Station', STR_TABLE_MON['rgui_tip_hosts'][0])
        self.assertIn('nicht die Adresse des Clients', STR_TABLE_MON['rgui_tip_hosts'][0])
        self.assertIn('THIS station', STR_TABLE_MON['rgui_tip_hosts'][1])

    def test_help_topic_in_every_language(self):
        from cfg.string_tab_mon import STR_TABLE_MON
        base = os.path.join(os.path.dirname(cm.__file__), '..', '..', 'data', 'help')
        langs = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')
        for i, lang in enumerate(langs):
            with self.subTest(lang=lang):
                with open(os.path.join(base, lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                    lines = f.read().splitlines()
                text = ' '.join(lines)
                self.assertIn(STR_TABLE_MON['rgui_f_hosts'][i], text)
                self.assertIn('popt.home', text)
                self.assertTrue(all(len(x) <= 79 for x in lines[1:]), lang)


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TkCase(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.root.withdraw()
        self.addCleanup(self._end)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = cm.ProfileStore(os.path.join(self.dir.name, cm.FILE_NAME))

    def _end(self):
        from gui.remote_connect import connect_dialog as cd
        cd._OPEN = None
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def images(self, win) -> list:
        out, todo = [], [win]
        while todo:
            w = todo.pop()
            todo.extend(w.winfo_children())
            if isinstance(w, ttk.Label) and str(w.cget('image')):
                out.append(w)
        return out


class _Client:
    def __init__(self, answer):
        self.answer, self.pending = answer, []

    def login_async(self, call, password, done):
        self.pending.append(done)

    def relogin_async(self, password, done):
        self.pending.append(done)

    def poll(self):
        while self.pending:
            self.pending.pop(0)(*self.answer)

    def close(self):
        pass


class TestDialogs(TkCase):
    """ (d) in the dialog, (e) the logo """

    def dialog(self, answer, **kw):
        from gui.remote_connect import connect_dialog as cd
        self.client = _Client(answer)
        return cd.open_dialog(self.root, tr, self.store, factory=lambda *a: self.client, **kw)

    def send(self, dlg):
        dlg._host.set('192.0.2.5')
        dlg._port.set(str(PORT + 1))
        dlg._tls.set(True)
        dlg._call.set('MD2ABC')
        dlg._pw.insert(0, 'pw-MD2-long-1')
        dlg.send()
        dlg._poll()

    def test_refused_host_names_the_field(self):
        dlg = self.dialog((False, 'Refused: host name not allowed', {}))
        self.send(dlg)
        self.assertEqual(dlg._state.cget('text'), tr('rcon_err_refused_host').format(tr('rgui_f_hosts')))
        self.assertIn(tr('rgui_f_hosts'), dlg._state.cget('text'))

    def test_refused_full(self):
        dlg = self.dialog((False, 'Refused: too many remote GUIs logged in', {}))
        self.send(dlg)
        self.assertEqual(dlg._state.cget('text'), tr('rcon_err_refused_full'))

    def test_icon_and_logo(self):
        from gui.remote_connect import connect_dialog as cd
        with mock.patch.object(cd, 'set_window_icon') as icon:
            dlg = self.dialog((True, '', {}))
        icon.assert_called_once_with(dlg)
        self.assertEqual(self.images(dlg), [])          # "connect to station": the title bar only
        dlg.destroy()
        cd._OPEN = None
        with mock.patch.object(cd, 'set_window_icon') as icon:
            again = cd.open_dialog(self.root, tr, self.store, client=_Client((True, '', {})), why='idle')
        icon.assert_called_once_with(again)
        self.assertEqual(len(self.images(again)), 1)    # the login mask: small in the window too

    def test_start_choice(self):
        from gui.remote_connect import start_choice as sc
        with mock.patch.object(sc, 'set_window_icon') as icon:
            win = sc.StartChoice(self.root, tr, self.store, None, lambda r: None)
        icon.assert_called_once_with(win)
        self.assertEqual(len(self.images(win)), 1)
        win.close()


class TestWindowIconHelper(TkCase):
    """ (e) one helper: favicon.ico where Tk takes it, else the cached logo; default for a root """

    def test_ico_first(self):
        from gui import popt_logo as lg
        win = tk.Toplevel(self.root)
        with mock.patch.object(win, 'iconbitmap') as ico, mock.patch.object(win, 'iconphoto') as photo:
            self.assertTrue(lg.set_window_icon(win))
            self.assertTrue(lg.set_window_icon(win, default=True))
        self.assertEqual(ico.call_args_list[1], mock.call(default=lg.bundled(lg.ICO_FILE)))
        photo.assert_not_called()

    def test_logo_without_ico_and_default(self):
        from gui import popt_logo as lg
        win = tk.Toplevel(self.root)
        with mock.patch.object(win, 'iconbitmap', side_effect=tk.TclError('no ico')), \
                mock.patch.object(lg, 'logo_image', return_value='icon'), \
                mock.patch.object(win, 'iconphoto') as photo:
            lg.set_window_icon(win, default=True)
        photo.assert_called_once_with(True, 'icon')

    def test_never_raises(self):
        from gui import popt_logo as lg
        win = tk.Toplevel(self.root)
        with mock.patch.object(win, 'iconbitmap', side_effect=tk.TclError('no ico')), \
                mock.patch.object(lg, 'logo_image', return_value=None), \
                self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(lg.set_window_icon(win))

    def test_logo_label_none_without_logo(self):
        from gui import popt_logo as lg
        with mock.patch.object(lg, 'logo_image', return_value=None):
            self.assertIsNone(lg.logo_label(self.root))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestSettingsPage(TmpDataDirMixin, unittest.TestCase):
    """ (a) the '?' beside the field """

    def setUp(self):
        super().setUp()
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.root.withdraw()
        self.addCleanup(self.root.destroy)

    def test_settings_page_has_the_help_button(self):
        from gui.gui_classes.guiCL_tooltip import HelpButton
        from cfg.popt_config import Main_CFG
        cfg = Main_CFG()
        with mock.patch('gui.settings.guiRemoteGuiSettings.POPT_CFG', cfg), \
                mock.patch('gui.settings.settings_base.POPT_CFG', cfg), \
                mock.patch('web.service.get_web_service', return_value=None):
            from gui.settings.guiRemoteGuiSettings import RemoteGuiSettings
            tab = RemoteGuiSettings(ttk.Notebook(self.root))
        cell = tab._widgets['allowed_hosts'].master
        buttons = [w for w in cell.winfo_children() if isinstance(w, HelpButton)]
        self.assertEqual(len(buttons), 1)
        self.assertIn(tab._get('rgui_help_hosts')[:30], buttons[0].help_text)


if __name__ == '__main__':
    unittest.main()
