"""R72 hunt (KOORDINATION): NetClient._step_up made every answer that was not 200 'Refused: step-up failed'. A login
that had ended (401), a listener going down (503) or a limit (429) read like a wrong password: the step-up dialog
counted the right password as a wrong try and left only Cancel after MAX_TRIES.

  * only 403 Refused (wrong password, brake, not admin) is STEP_UP_FAILED
  * Lost, 401 and 503 are NoConnection; 429 and the rest keep their class (through _refusal)
  * the dialog counts only an error whose class is Refused as a try
Real NetClient against a real listener over loopback (tests/test_gui_net_client_r71); calls MD<n>xxx.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import unittest
from unittest import mock

from core.ui_port.async_tickets import NO_CONNECTION
from core.ui_port.net import client as nc
from test_gui_net_client_r71 import ADMIN, PW, Base, wait_for

NO_CONN = f'NoConnection: {NO_CONNECTION}'


class TestStepUpAnswers(Base):
    def step_up_with(self, status, answer):
        c, _, _ = self.logged_in(ADMIN)
        got = []
        with mock.patch.object(c, '_ctl_request', return_value=(status, answer)):
            c.step_up_async(PW, lambda *a: got.append(a))
            wait_for(self, c, lambda: got)
        return got[0]

    def test_403_refused_is_a_failed_step_up(self):
        self.assertEqual(self.step_up_with(403, {'error': 'Refused', 'msg': 'step-up failed'}),
                         (False, nc.STEP_UP_FAILED, None))

    def test_401_and_503_are_no_connection(self):
        self.assertEqual(self.step_up_with(401, {'error': 'AuthFailed', 'msg': 'token unknown'}),
                         (False, NO_CONN, None))
        self.assertEqual(self.step_up_with(503, {'error': 'Unavailable', 'msg': 'stopping'}),
                         (False, NO_CONN, None))
        for status in (401, 503):                       # the status decides, also without a class in the body
            self.assertEqual(self.step_up_with(status, {}), (False, NO_CONN, None), status)

    def test_429_keeps_its_class(self):
        ok, error, value = self.step_up_with(429, {'error': 'TooMany', 'msg': 'too many requests'})
        self.assertEqual((ok, value), (False, None))
        self.assertTrue(error.startswith('TooMany'), error)
        self.assertNotEqual(error, nc.STEP_UP_FAILED)

    def test_other_errors_keep_their_class(self):
        ok, error, _ = self.step_up_with(500, {'error': 'RuntimeError', 'msg': 'internal error'})
        self.assertTrue(error.startswith('RuntimeError'), error)
        ok, error, _ = self.step_up_with(400, {})
        self.assertFalse(ok)
        self.assertNotEqual(error, nc.STEP_UP_FAILED)

    def test_right_password_after_the_login_ended_is_no_wrong_try(self):
        # the station ended the login: the right password must not read as a wrong one (what the hunt found)
        c, _, _ = self.logged_in(ADMIN)
        store = self.listener.api.store
        store.end(store.logins()[0], 'idle')
        got = []
        c.step_up_async(PW, lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertEqual(got[0], (False, NO_CONN, None))

    def test_wrong_password_still_refused(self):
        c, _, _ = self.logged_in(ADMIN)
        got = []
        c.step_up_async('not-the-password', lambda *a: got.append(a))
        wait_for(self, c, lambda: got)
        self.assertEqual(got[0], (False, nc.STEP_UP_FAILED, None))


class TestDialogCountsOnlyRefused(unittest.TestCase):
    def counted(self, error):
        from gui.gui_classes import step_up_dialog
        dlg = step_up_dialog.StepUpDialog.__new__(step_up_dialog.StepUpDialog)
        dlg._failed, dlg._tr = 0, str
        for attr in ('_state', '_pw', '_send'):
            setattr(dlg, attr, mock.MagicMock())
        with mock.patch.object(step_up_dialog.StepUpDialog, 'winfo_exists', return_value=True, create=True):
            dlg._done(False, error)     # no window: its parts are stand-ins, only the count is checked
        return dlg._failed

    def test_counts(self):
        self.assertEqual(self.counted(nc.STEP_UP_FAILED), 1)
        self.assertEqual(self.counted(NO_CONN), 0)
        self.assertEqual(self.counted('TooMany: too many requests, refused'), 0)


if __name__ == '__main__':
    unittest.main()
