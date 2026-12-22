"""
R42 hunt (KOORDINATION>PRP-33 follow-up, PRP-Admin over the L4 radio model): the first job after the admin
window opened - a big log, a file download - could not be stopped at the server. remote_v2 became True only when
a v2 answer was complete, so cancel() sent no CANCEL while the first answer came in parts, and the server sent it
to the end (about 240 s of air time at 1200 Bd for 300 log lines). Spec prp.md sub-op 17: the client sends CANCEL
for every open request with a Seq. A part of the answer proves the server is v2.
"""
import os
import tempfile
import time
import unittest
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_client import JOB_CANCELLED, JOB_DONE, JOB_RECEIVING
from prp.prp_admin.prpAdmin_handler import SUB_OP_CANCEL, ADMIN_FLAG_V2
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from tests.test_prp_admin_client import _pair


def _line(i):
    return f'2026-12-18 09:{i // 60 % 60:02d}:{i % 60:02d},000 - WARNING - [Port] PoPT: Zeile {i} ' \
           f'{os.urandom(30).hex()}\n'


class TestCancelFirstAnswer(unittest.TestCase):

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
        self.assertIsNone(self.client.remote_v2)            # window just opened: nothing known yet

    def _first_part(self):
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        for _ in range(200):                                # compression runs in a thread: wait for part 1
            self.sv.prp_admin.task()
            if self.client._admin.part_progress(job.seq) is not None:
                break
            time.sleep(0.02)
        self.assertTrue(self.sv.prp_admin.sending_parts)
        self.assertIsNotNone(self.client._admin.part_progress(job.seq))
        return job

    def test_cancel_before_progress_tick_stops_server(self):
        job = self._first_part()
        self.assertTrue(self.client.cancel(job.id))
        self.assertEqual(job.state, JOB_CANCELLED)
        self.assertFalse(self.sv.prp_admin.sending_parts)   # CANCEL came, the rest of the answer is dropped
        self.assertEqual(self.client.request('PING', {}).state, JOB_DONE)

    def test_part_makes_server_known_v2(self):
        job = self._first_part()
        self.client.poll()
        self.assertEqual(job.state, JOB_RECEIVING)
        self.assertTrue(self.client.remote_v2)
        self.assertTrue(self.client.cancel(job.id))
        self.assertFalse(self.sv.prp_admin.sending_parts)

    def test_no_part_yet_unknown_server_no_cancel_counter_check(self):
        """ nothing came yet from a server of unknown version: no CANCEL (an old one answers NACK) """
        self.cl.hold = True
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        self.assertTrue(self.client.cancel(job.id))
        self.assertEqual([d for _f, d in self.cl.held if d and d[0] == (ADMIN_FLAG_V2 | SUB_OP_CANCEL)], [])


if __name__ == '__main__':
    unittest.main()
