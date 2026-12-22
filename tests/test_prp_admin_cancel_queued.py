"""
R42 hunt (KOORDINATION>PRP-33): stop of a file download / log fetch right after the next request left the
TX buffer, before the client's progress tick saw it (job still 'queued'). cancel() sent no CANCEL then, and the
server sent the whole answer (a 16 kB range: 36 parts, over a minute of air time at 1200 Bd).
Now a v2 server gets CANCEL for every open job with a Seq; it follows the request in the same queue.
"""
import os
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_client import JOB_QUEUED, JOB_CANCELLED, JOB_DONE
from prp.prp_admin.prpAdmin_handler import SUB_OP_CANCEL, ADMIN_FLAG_V2
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from tests.test_prp_admin_client import _pair


def _line(i):
    return f'2026-12-18 09:{i // 60 % 60:02d}:{i % 60:02d},000 - WARNING - [Port] PoPT: Zeile {i} ' \
           f'{os.urandom(30).hex()}\n'


class TestCancelQueuedJob(unittest.TestCase):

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
        self.client.request('PING', {})                     # remote_v2 known
        self.assertTrue(self.client.remote_v2)

    def _held_cancels(self):
        return [d for _f, d in self.cl.held if d and d[0] == (ADMIN_FLAG_V2 | SUB_OP_CANCEL)]

    def test_cancel_while_queued_sends_cancel(self):
        """ request already gone, progress tick not yet run: state still 'queued' """
        self.cl.hold = True
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        self.assertEqual(job.state, JOB_QUEUED)
        self.assertTrue(self.client.cancel(job.id))
        self.assertEqual(job.state, JOB_CANCELLED)
        self.assertEqual(len(self._held_cancels()), 1)       # CANCEL follows the request
        self.cl.release()                                   # server gets request, then CANCEL
        self.assertFalse(self.sv.prp_admin.sending_parts)   # no part of that answer goes out
        self.cl.hold = False
        self.assertEqual(self.client.request('PING', {}).state, JOB_DONE)

    def test_no_cancel_to_unknown_server(self):
        """ v1 / unknown server: no CANCEL (would only cause a NACK) """
        self.client.remote_v2 = None
        self.cl.hold = True
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        self.assertTrue(self.client.cancel(job.id))
        self.assertEqual(self._held_cancels(), [])

    def test_cancel_of_final_job_sends_nothing(self):
        job = self.client.request('PING', {})
        self.assertEqual(job.state, JOB_DONE)
        self.cl.hold = True
        self.assertFalse(self.client.cancel(job.id))
        self.assertEqual(self.cl.held, [])


if __name__ == '__main__':
    unittest.main()
