"""
N199 / KOORDINATION>GUI-2-129 (user 29.12. 03:45): the remote GUI may connect without TLS to a public address - after
a warning. The connect dialog asks the facade's plain_is_public (DEV-Web 4b9aec320) in a thread (a name blocks while
it resolves), then:
- public, not remembered: the warning - Cancel: no client, the password stays in its field; Connect: the client
  with plain_public_ok=True; "remember for this target": PlainConsent next to the profiles, the next connect there
  asks no more;
- home network (private address): no warning, the client as before (no plain_public_ok);
- with TLS or to loopback: no check at all.
Needs a display (xvfb). Addresses RFC 5737 / RFC 1918, ports 10093+.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import os
import tempfile
import threading
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from gui.remote_connect import connect_dialog as cd
from gui.remote_connect import connect_model as cm
from test_gui_remote_connect_r71 import PW, FakeClient, tr
from tests.display_ok import display_ok

PUBLIC, HOME = '203.0.113.5', '10.0.0.5'


class _Dialog(unittest.TestCase):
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
        self.made, self.warned, self.checked = [], [], []
        self.warn_answer = (False, False)

    def _end(self):
        cd._OPEN = None
        self.root.destroy()

    def factory(self, host, port, tls, pin, **kw):
        client = FakeClient(host, port, tls, pin, (True, '', {'role': 'admin'}))
        client.kw = kw
        self.made.append(client)
        return client

    def warning(self, parent, tr_, target):
        self.warned.append(target)
        return self.warn_answer

    def public(self, host, port):
        self.checked.append((host, port, threading.current_thread() is threading.main_thread()))
        return host == PUBLIC

    def connect(self, host, tls=False, port='10093'):
        dlg = cd.open_dialog(self.root, tr, self.store, factory=self.factory, on_connected=lambda *a: None)
        dlg._host.set(host)
        dlg._port.set(port)
        dlg._tls.set(tls)
        dlg._call.set('md2abc')
        dlg._pw.delete(0, tk.END)
        dlg._pw.insert(0, PW)
        with patch.object(cd, 'plain_warning', self.warning), patch('core.ui_port.net.client.plain_is_public',
                                                                    self.public):
            dlg.send()
            end = time.monotonic() + 5
            while time.monotonic() < end and dlg._plain == 'busy':
                self.root.update()
                time.sleep(0.01)
        return dlg



@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestPlainWarning(_Dialog):
    def test_cancel_at_the_warning(self):
        dlg = self.connect(PUBLIC)
        self.assertEqual(self.warned, [f'{PUBLIC}:10093'])
        self.assertEqual(self.made, [])
        self.assertEqual(dlg._pw.get(), PW)                         # nothing left: the user may switch TLS on
        self.assertEqual(dlg._state.cget('text'), tr('rcon_plain_cancelled'))
        self.assertEqual(self.checked, [(PUBLIC, 10093, False)])    # the check not in the Tk thread

    def test_connect_after_the_warning_and_remember(self):
        self.warn_answer = (True, True)
        self.connect(PUBLIC)
        self.assertEqual(len(self.made), 1)
        self.assertEqual(self.made[0].kw, {'plain_public_ok': True})
        self.assertEqual(self.made[0].logins, [('MD2ABC', PW)])
        self.assertTrue(os.path.exists(os.path.join(self.dir.name, cm.PLAIN_FILE)))
        cd._OPEN = None
        self.warned.clear()
        self.connect(PUBLIC)                                        # remembered: no question again
        self.assertEqual(self.warned, [])
        self.assertEqual(self.made[1].kw, {'plain_public_ok': True})

    def test_connect_once_without_remember(self):
        self.warn_answer = (True, False)
        self.connect(PUBLIC)
        self.assertEqual(self.made[0].kw, {'plain_public_ok': True})
        self.assertFalse(os.path.exists(os.path.join(self.dir.name, cm.PLAIN_FILE)))

    def test_counter_check_home_network_no_warning(self):
        self.connect(HOME)
        self.assertEqual((self.warned, len(self.made)), ([], 1))
        self.assertEqual(self.made[0].kw, {})                       # no plain_public_ok in the home network

    def test_counter_check_tls_and_loopback_not_checked(self):
        self.connect(PUBLIC, tls=True)
        cd._OPEN = None
        self.connect('127.0.0.1', port='10094')
        self.assertEqual((self.checked, self.warned), ([], []))
        self.assertEqual([c.kw for c in self.made], [{}, {}])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestForget(_Dialog):
    """ N199 SOLL (SECURITY>GUI-2-27): a remembered target can be forgotten - the button in the dialog, and with the
        profile deleted or a connect with TLS on; the next connect without TLS warns again """
    def remember(self):
        cm.plain_consent(self.store).remember(PUBLIC, 10093)

    def open(self):
        cd._OPEN = None
        dlg = cd.open_dialog(self.root, tr, self.store, factory=self.factory, on_connected=lambda *a: None)
        dlg._host.set(PUBLIC)
        dlg._port.set('10093')
        self.root.update()
        return dlg

    def test_button_forgets(self):
        self.remember()
        dlg = self.open()
        self.assertEqual(dlg._plain_row.winfo_manager(), 'grid')
        dlg.forget_plain()
        self.assertFalse(cm.plain_consent(self.store).known(PUBLIC, 10093))
        self.assertEqual(dlg._plain_row.winfo_manager(), '')
        self.assertEqual(dlg._state.cget('text'), tr('rcon_plain_forgotten'))
        cd._OPEN = None
        self.connect(PUBLIC)
        self.assertEqual(self.warned, [f'{PUBLIC}:10093'])          # asks again

    def test_fits_every_language_with_wider_fonts(self):
        """ the row with "Forget" in the dialog's own size: 11 languages, fonts +10 %, no widget cut """
        from fnc.str_fnc import get_strTab
        from gui.gui_classes import guiCL_fit
        from test_bbs_settings_bs3 import wider_fonts
        self.remember()
        cuts = []
        with wider_fonts(self.root):
            for lang in range(11):
                cd._OPEN = None
                dlg = cd.open_dialog(self.root, lambda k, lang=lang: get_strTab(k, lang), self.store,
                                     factory=self.factory)
                dlg._host.set(PUBLIC)
                dlg._port.set('10093')
                dlg.say('rcon_plain_forgotten')
                for _ in range(3):
                    self.root.update()
                self.assertEqual(dlg._plain_row.winfo_manager(), 'grid', lang)
                cuts += [(lang, c) for c in guiCL_fit.overflow(dlg)]
                dlg.destroy()
        self.assertEqual(cuts, [])

    def test_counter_check_row_only_while_remembered(self):
        dlg = self.open()
        self.assertEqual(dlg._plain_row.winfo_manager(), '')
        dlg._host.set(HOME)
        self.root.update()
        self.assertEqual(dlg._plain_row.winfo_manager(), '')

    def test_delete_profile_forgets(self):
        self.store.put({'host': PUBLIC, 'port': 10093, 'tls': False, 'call': 'MD2ABC'})
        self.remember()
        dlg = self.open()
        with patch.object(cd.messagebox, 'askyesno', return_value=True):
            self.assertTrue(dlg.delete())
        self.assertFalse(cm.plain_consent(self.store).known(PUBLIC, 10093))

    def test_connect_with_tls_forgets(self):
        self.remember()
        cd._OPEN = None
        dlg = self.connect(PUBLIC, tls=True)
        self.made[0].poll()
        self.root.update()
        self.assertFalse(cm.plain_consent(self.store).known(PUBLIC, 10093))
        self.assertEqual(self.checked, [])                         # with TLS: no plain check

    def test_counter_check_connect_without_tls_keeps_it(self):
        self.remember()
        cd._OPEN = None
        self.connect(PUBLIC)
        self.made[0].poll()
        self.root.update()
        self.assertTrue(cm.plain_consent(self.store).known(PUBLIC, 10093))
        self.assertEqual(self.warned, [])


class TestModel(unittest.TestCase):
    def test_plain_is_public_never_raises(self):
        with patch('core.ui_port.net.client.plain_is_public', side_effect=OSError('dns')):
            self.assertTrue(cm.plain_is_public('bbs.example', 10093))      # an error: warn rather than not

    def test_consent_next_to_the_profiles(self):
        with tempfile.TemporaryDirectory() as d:
            store = cm.ProfileStore(os.path.join(d, cm.FILE_NAME))
            consent = cm.plain_consent(store)
            self.assertFalse(consent.known(PUBLIC, 10093))
            consent.remember(PUBLIC, 10093)
            self.assertTrue(cm.plain_consent(store).known(PUBLIC, 10093))
            self.assertTrue(os.path.exists(os.path.join(d, cm.PLAIN_FILE)))


if __name__ == '__main__':
    unittest.main()
