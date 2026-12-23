"""
R42 hunt (PRP-Admin over the L4 radio model): disconnect requested on the server side while an admin answer
went out in parts. end_streams() dropped the stream queue, but the admin server queued the next part on every
task, so the DISC waited for the whole rest (7 parts, about 300 s at 1200 Bd) and the client saw a missing part.
Now end_streams() also drops the admin answers not yet queued (as on logout, abort_responses).
"""
import os
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from prp.prp_remote import PRPremote
from tests.test_prp_admin_client import _pair


def _line(i):
    return f'2026-12-18 09:{i // 60 % 60:02d}:{i % 60:02d},000 - WARNING - [Port] PoPT: Zeile {i} ' \
           f'{os.urandom(30).hex()}\n'


class TestDiscoDropsAdminParts(unittest.TestCase):

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        with open(os.path.join(self._tmp.name, 'popt_2026.log'), 'w') as fh:
            fh.write(''.join(_line(i) for i in range(300)))
        for p in (mock.patch.object(prpAdminMod_log, 'CFG_logging_path', self._tmp.name),
                  mock.patch.object(prpAdmin_handler.PRPAdminHandler, 'remote_logged_in',
                                    property(lambda s: True))):
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(self._tmp.cleanup)
        self.client, self.cl, self.sv = _pair()
        self.job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        for _ in range(200):                                # compression runs in a thread: wait for part 1
            self.sv.prp_admin.task()
            if self.client._admin.part_progress(self.job.seq) is not None:
                break
            time.sleep(0.02)
        self.assertTrue(self.sv.prp_admin.sending_parts)

    def _remote(self, admin):
        return SimpleNamespace(_prp_admin=admin, _tx_buffer=mock.Mock(**{'drop_stream.return_value': 0}),
                               _log_stream=mock.Mock(), _remote_monitor=mock.Mock(), _uid='MD2BBB:MD2SAW',
                               close=lambda: None)

    def test_disco_drops_admin_parts(self):
        PRPremote.end_streams(self._remote(self.sv.prp_admin))
        self.assertFalse(self.sv.prp_admin.sending_parts)
        sent = []
        self.sv.prp_tx_reliable = lambda *a, **k: sent.append(a) or True
        for _ in range(5):
            self.sv.prp_admin.task()
        self.assertEqual(sent, [])                          # no part after the disconnect request

    def test_admin_failure_still_drops_stream(self):
        """ B-0318: a failing admin drop is logged, the stream queue is dropped anyway """
        admin = mock.Mock(**{'abort_responses.side_effect': RuntimeError('x')})
        p = self._remote(admin)
        with self.assertLogs('PoPT', level='WARNING'):
            PRPremote.end_streams(p)
        p._tx_buffer.drop_stream.assert_called_once_with()

    def test_without_disco_parts_go_on_counter_check(self):
        sent = []
        self.sv.prp_tx_reliable = lambda *a, **k: sent.append(a) or True
        for _ in range(5):
            self.sv.prp_admin.task()
        self.assertTrue(sent)


if __name__ == '__main__':
    unittest.main()
