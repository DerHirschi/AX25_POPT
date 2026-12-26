"""
PRP_VER_ADMIN (spec 61c2a546, KOORDINATION, R42 hunt mixed operation): a PoPT 2.127.11 (and the early 2.127.12)
answers no admin request at all - no answer, no NACK; every job of the admin window hung until its timeout (180 s)
and the tabs stayed empty. The client now sends no admin request to a station before 2.127.12: the job ends at once
with 'remote too old (needs 2.127.12)', the window shows why instead of the tabs. Handshake, login and auto login
to such a station stay as they are.
HANDSHAKE_2_127_11 is the handshake answer a real PoPT 2.127.11 sent (capture of the mixed run, 22.12.2026,
tools/r42_hunt HUNT_MIX, test calls only): identity, NUL, initial states.
"""
import logging
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cli.cliStationIdent import get_station_id_obj
from gui.prp.admin import admin_window as aw
from prp.prp_admin.prpAdmin_client import JOB_DONE, JOB_ERROR, REMOTE_TOO_OLD
from prp.prp_const import PRP_VER_ADMIN
from prp.prp_remote import PRPremote
from tests.test_prp_admin_client import _pair
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

HANDSHAKE_2_127_11 = bytes.fromhex('7b506f50542d322e3132372e31312d307d00010100020100030100040200000502000006010007023c'
                                   '00080100')


def _ident(identy_str):
    return get_station_id_obj(identy_str)


def _captured_identity():
    """ as prp_handshake_handler._handle_long_format reads it """
    identy_part, _states = HANDSHAKE_2_127_11.split(b'\x00', 1)
    return _ident(identy_part.decode('ASCII'))


class TestCapture(unittest.TestCase):
    def test_capture_is_2_127_11(self):
        ident = _captured_identity()
        self.assertEqual((ident.software, ident.version, ident.typ), ('PoPT', '2.127.11', 'SYSOP'))

    def test_threshold_from_spec(self):
        self.assertEqual(PRP_VER_ADMIN, '2.127.12')
        self.assertEqual(REMOTE_TOO_OLD, 'remote too old (needs 2.127.12)')


class TestClientGate(unittest.TestCase):

    def setUp(self):
        # the 'version not readable' warning is throttled under one key: each test sees its own first one
        from cfg import log_helpers
        log_helpers._THROTTLE.reset(('prp_admin_ver', 'unreadable'))

    def _client_with(self, ident):
        client, cl, sv = _pair()
        cl.prp_state_manager = SimpleNamespace(get_remote=lambda key: ident if key == 'stat_identy' else None)
        sent = []
        orig = sv.prp_admin.handle_admin_frame
        sv.prp_admin.handle_admin_frame = lambda data, is_tx: (sent.append(bytes(data)), orig(data, is_tx))
        return client, sent

    def test_2_127_11_no_request_goes_out(self):
        client, sent = self._client_with(_captured_identity())
        done = []
        job = client.request('PING', {}, on_done=done.append)
        self.assertEqual((job.state, job.error), (JOB_ERROR, REMOTE_TOO_OLD))    # at once, not after 180 s
        self.assertEqual(sent, [])
        self.assertTrue(client.remote_too_old())
        self.assertEqual(client.remote_version(), '2.127.11')

    def test_without_version_as_before(self):
        """ short handshake form / no identity: no version known, requests go out as today """
        client, sent = self._client_with(None)
        self.assertFalse(client.remote_too_old())
        self.assertEqual(client.request('PING', {}).state, JOB_DONE)
        self.assertTrue(sent)

    def test_2_127_12_and_newer_go_out_counter_check(self):
        for ver in ('2.127.12', '2.127.13', '2.127.58'):
            with self.subTest(ver=ver):
                client, sent = self._client_with(_ident('{PoPT-' + ver + '-0}'))
                self.assertFalse(client.remote_too_old())
                self.assertEqual(client.request('PING', {}).state, JOB_DONE)
                self.assertTrue(sent)

    def test_version_with_appendix_counts_by_digits(self):
        """ PLAN-PROTOKOLL>PRP-27 KANN: there was a VER '2.84.3dev'; '2.127.11-dev' alike - leading digits count """
        for ver, old in (('2.84.3dev', True), ('2.127.11-dev', True), ('2.127.11b', True),
                         ('2.127.12dev', False), ('2.127.13-rc1', False)):
            with self.subTest(ver=ver):
                client, sent = self._client_with(SimpleNamespace(software='PoPT', version=ver, typ='SYSOP'))
                self.assertEqual(client.remote_too_old(), old)
                job = client.request('PING', {})
                self.assertEqual(job.state, JOB_ERROR if old else JOB_DONE)
                self.assertEqual(bool(sent), not old)

    def test_unicode_digits_unreadable_no_crash(self):
        """ PLAN-PROTOKOLL NIT: '²'.isdigit() is True, int('²') raises - such a part counts as unreadable """
        client, sent = self._client_with(SimpleNamespace(software='PoPT', version='2.127.\u00b2', typ='SYSOP'))
        with self.assertLogs('PRP-Admin', level=logging.WARNING):
            self.assertFalse(client.remote_too_old())
        self.assertEqual(client.request('PING', {}).state, JOB_DONE)

    def test_unreadable_version_goes_out_logged(self):
        client, sent = self._client_with(SimpleNamespace(software='PoPT', version='x.y', typ='SYSOP'))
        with self.assertLogs('PRP-Admin', level=logging.WARNING):
            self.assertFalse(client.remote_too_old())
        self.assertEqual(client.request('PING', {}).state, JOB_DONE)


class TestOneVersionRule(unittest.TestCase):
    """ KOORDINATION>PRP-47 / SECURITY>PRP-44: admin gate and signature read a remote version by one rule
    (fnc.str_fnc.version_key) - a station the client asks is also asked to sign, from PRP_VER_ADM_SIG on """

    def test_client_uses_the_shared_key(self):
        from prp.prp_admin import prpAdmin_client
        self.assertFalse(hasattr(prpAdmin_client, '_version_key'))
        self.assertIs(prpAdmin_client.version_key, __import__('fnc.str_fnc', fromlist=['x']).version_key)

    def test_gate_and_signature_agree(self):
        from fnc.str_fnc import version_tuple
        from prp.prp_admin.prpAdmin_sig import remote_supports_sig
        from prp.prp_const import PRP_VER_ADM_SIG
        for ver in ('2.127.11', '2.127.11-dev', '2.127.15', '2.127.15b', '2.128.0-dev', '2.127.\u00b2', 'x.y'):
            with self.subTest(ver=ver):
                ident = SimpleNamespace(software='PoPT', version=ver, typ='SYSOP')
                client, _sent = TestClientGate._client_with(self, ident)
                asked = not client.remote_too_old()
                signed = remote_supports_sig(ident)
                key = __import__('fnc.str_fnc', fromlist=['x']).version_key(ver)
                if key is not None:
                    self.assertEqual(signed, key >= version_tuple(PRP_VER_ADM_SIG))
                    self.assertEqual(asked, key >= version_tuple(PRP_VER_ADMIN))
                else:
                    self.assertTrue(asked)          # unreadable: asked as before, no signature (logged)
                    self.assertFalse(signed)


class TestLoginUnchanged(unittest.TestCase):
    def test_auto_login_to_2_127_11_unchanged(self):
        """ only admin is closed: the PRP auto login after the handshake still goes to a 2.127.11 """
        p = SimpleNamespace(
            is_handshake=True, _to_call_str='MD2PRP', cmd_login_request=mock.Mock(), _call_unproven=lambda: False,
            _prp_auth=SimpleNamespace(is_authenticated=lambda call: False),
            _rights=SimpleNamespace(get_prp_auto_login=lambda call: True, get_auth_password=lambda call: 'x',
                                    get_prp_secret=secret_of(lambda call: 'x'),
                                    get_sys_password=lambda call: ''),
            _state_manager=SimpleNamespace(pending_states={}, get_remote=lambda key: None if key == 'login_ok' else _captured_identity()))
        self.assertTrue(PRPremote.auto_login(p))
        p.cmd_login_request.assert_called_once_with()


class _Lbl:
    def __init__(self):
        self.text = ''

    def configure(self, text=''):
        self.text = text


class TestWindowView(unittest.TestCase):

    def _win(self, ident):
        from gui.prp.admin.station_proxy import StationProxy
        client, cl, _sv = _pair()
        cl.prp_state_manager = SimpleNamespace(get_remote=lambda key: ident)
        # R56: the window reads the row of prp.station_states, built from the admin client as prp_ui_port does
        row = {'uid': 'U1', 'handshake': True, 'remote_too_old': client.remote_too_old(),
               'remote_version': client.remote_version()}
        return SimpleNamespace(_prp=StationProxy(None, row), _client=client, _view=None, _empty_title=_Lbl(),
                               _empty_text=_Lbl(),
                               _empty=mock.Mock(), _nb=mock.Mock(), after_idle=mock.Mock(), focus_tab=mock.Mock())

    def test_old_station_shows_why_no_tabs(self):
        win = self._win(_captured_identity())
        aw.PRPAdminWindow._update_view(win)
        self.assertEqual(win._view, 'old')
        win._nb.grid.assert_not_called()
        win._nb.grid_remove.assert_called_once_with()
        self.assertEqual(win._empty_title.text, aw.tr('prpa_old_title'))
        self.assertIn('2.127.11', win._empty_text.text)
        self.assertIn('2.127.12', win._empty_text.text)

    def test_new_station_tabs_counter_check(self):
        win = self._win(_ident('{PoPT-2.127.58-0}'))
        aw.PRPAdminWindow._update_view(win)
        self.assertEqual(win._view, 'tabs')
        win._nb.grid.assert_called_once_with()


if __name__ == '__main__':
    unittest.main()
