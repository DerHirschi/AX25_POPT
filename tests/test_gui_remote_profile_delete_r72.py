"""KOORDINATION D8 (R72 list check): stored remote GUI connections (profile and TLS pin) could not be deleted. Now
the connect dialog lists them in the host field and "Delete ..." forgets profile and pin of the address after a
question (connect_model.ProfileStore.remove); the next connect there asks for the certificate again like the first.
Two --remote windows: a removal is laid over the file like the other changes, never undone by the other window's
copy. Values invented (calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n). Tk part needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import tempfile
import unittest
from unittest.mock import patch

from cfg.string_tab_remote import STR_TABLE_REMOTE
from gui.remote_connect import connect_model as cm
import test_gui_remote_connect_r71 as r71
from test_gui_remote_connect_r71 import FP, tr

A, B = '192.0.2.5:10094', '192.0.2.6:10095'
ASK = 'gui.remote_connect.connect_dialog.messagebox.askyesno'


def stored(path):
    store = cm.ProfileStore(path)
    a = store.put({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})
    store.set_pin(a, FP)
    store.put({'host': '192.0.2.6', 'port': 10095, 'tls': True, 'call': 'MD3ABC'})
    store.save()
    return store


class TestStoreRemove(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path = os.path.join(self.dir.name, cm.FILE_NAME)

    def read(self):
        with open(self.path, encoding='utf-8') as f:
            return json.load(f)

    def test_profile_and_pin_gone_from_the_file(self):
        store = stored(self.path)
        self.assertEqual(store.keys(), [A, B])
        self.assertTrue(store.remove(A))
        self.assertFalse(store.remove('192.0.2.9:10096'))
        store.save()
        data = self.read()
        self.assertEqual(sorted(data['profiles']), [B])
        self.assertEqual(data['pins'], {})
        again = cm.ProfileStore(self.path)
        again.load()
        self.assertFalse(again.has(A))
        self.assertEqual(again.pin_of(A), '')

    def test_last_cleared_when_removed(self):
        store = stored(self.path)
        self.assertEqual(store.last, B)
        store.remove(B)
        self.assertEqual(store.last, '')                # at once, not only once saved
        store.save()
        self.assertEqual(self.read()['last'], '')
        self.assertEqual(cm.ProfileStore(self.path).last_profile()['host'], '127.0.0.1')

    def test_other_window_does_not_bring_it_back(self):
        stored(self.path)
        mine, other = cm.ProfileStore(self.path), cm.ProfileStore(self.path)
        mine.load()
        other.load()
        mine.remove(A)
        mine.save()
        other.put({'host': '192.0.2.7', 'port': 10096, 'tls': True, 'call': 'MD4ABC'})
        other.save()                                    # its old copy still holds A: not written back
        data = self.read()
        self.assertEqual(sorted(data['profiles']), [B, '192.0.2.7:10096'])
        self.assertEqual(data['pins'], {})
        mine.put({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})      # used again: kept
        mine.save()
        self.assertIn(A, self.read()['profiles'])
        self.assertEqual(self.read()['pins'], {})       # the pin only after a new confirmation

    def test_pin_only_address(self):
        store = cm.ProfileStore(self.path)
        store.set_pin('[2001:db8::1]:10097', FP)
        self.assertTrue(store.has('[2001:db8::1]:10097'))
        self.assertEqual(cm.address_of('[2001:db8::1]:10097'), ('2001:db8::1', 10097))
        self.assertEqual(cm.address_of('nonsense'), ('', 0))
        self.assertEqual(cm.profile_of(store, '[2001:db8::1]:10097'),
                         {'host': '2001:db8::1', 'port': 10097, 'tls': True, 'call': ''})
        self.assertTrue(store.remove('[2001:db8::1]:10097'))
        self.assertEqual(store.keys(), [])

    def test_texts_complete(self):
        for key in ('rcon_delete', 'rcon_delete_title', 'rcon_delete_ask', 'rcon_delete_pin', 'rcon_deleted'):
            self.assertEqual(len(STR_TABLE_REMOTE[key]), 11, key)
            self.assertTrue(all(STR_TABLE_REMOTE[key]), key)


class TestDialogDelete(unittest.TestCase):
    # the helpers of the R71 dialog test, not its tests (they expect an empty store)
    _end, factory, dialog, fill = r71.TestDialog._end, r71.TestDialog.factory, r71.TestDialog.dialog, \
        r71.TestDialog.fill

    def setUp(self):
        r71.TestDialog.setUp(self)
        stored(self.store.path)
        self.store.load()

    def test_choose_fills_the_fields(self):
        dlg = self.dialog()
        self.assertEqual(list(dlg._host_box.cget('values')), [A, B])
        dlg._host.set(A)
        dlg._chosen()
        self.assertEqual((dlg._host.get(), dlg._port.get(), dlg._tls.get(), dlg._call.get()),
                         ('192.0.2.5', '10094', True, 'MD2ABC'))

    def test_delete_after_the_question_then_certificate_again(self):
        dlg = self.dialog()
        self.fill(dlg, host='192.0.2.5', port='10094')
        self.assertNotIn('disabled', dlg._delete_btn.state())
        with patch(ASK, return_value=False) as ask:
            self.assertFalse(dlg.delete())
        self.assertIn(A, ask.call_args[0][1])
        self.assertIn(tr('rcon_delete_pin'), ask.call_args[0][1])         # the pin is named
        self.assertTrue(self.store.has(A))
        with patch(ASK, return_value=True):
            self.assertTrue(dlg.delete())
        self.assertEqual(dlg._state.cget('text'), tr('rcon_deleted').format(A))
        self.assertEqual(list(dlg._host_box.cget('values')), [B])
        self.assertIn('disabled', dlg._delete_btn.state())
        disk = cm.ProfileStore(self.store.path)
        disk.load()
        self.assertEqual((disk.has(A), disk.pin_of(A)), (False, ''))
        self.answer = (False, 'CertUnknown', {'fingerprint': FP})
        self.fill(dlg, host='192.0.2.5', port='10094')
        with patch(ASK, return_value=True) as ask:
            dlg.send()
            dlg._poll()
        self.assertEqual(self.made[0].args[3], None)                       # no pin any more
        self.assertIn(cm.show_fingerprint(FP), ask.call_args[0][1])        # confirmed again like the first time
        self.assertEqual(self.store.pin_of(A), FP)

    def test_profile_without_pin_question_without_pin_text(self):
        dlg = self.dialog()
        self.fill(dlg, host='192.0.2.6', port='10095')
        with patch(ASK, return_value=True) as ask:
            self.assertTrue(dlg.delete())
        self.assertNotIn(tr('rcon_delete_pin'), ask.call_args[0][1])

    def test_nothing_stored_nothing_asked(self):
        dlg = self.dialog()
        self.fill(dlg, host='192.0.2.9', port='10096')
        self.assertIn('disabled', dlg._delete_btn.state())
        with patch(ASK) as ask:
            self.assertFalse(dlg.delete())
        ask.assert_not_called()

    def test_not_after_a_lost_login(self):
        dlg = self.dialog(client=r71.FakeClient(), why='lost')
        self.assertFalse(dlg._delete_btn.winfo_manager())
        dlg._host.set('192.0.2.5')
        with patch(ASK) as ask:
            self.assertFalse(dlg.delete())
        ask.assert_not_called()
        self.assertTrue(self.store.has(A))


if __name__ == '__main__':
    unittest.main()
