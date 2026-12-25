"""
R42 hunt (KOORDINATION>PRP-33, pair run 2 'linkdrop'): after the connection ended, an open PRP-Admin job stayed
'sent'/'receiving' until its timeout (180 s + 4x transfer time). The window switched to another station or to
the new PRP instance of a fast reconnect without a word, and the old job's on_done never ran.
Now PRPremote.close() (conn_cleanup) ends the open jobs with 'link closed' and releases their part buffers, and
the window polls the old client once before it leaves the station, so the user sees why the transfer stopped.
"""
import logging
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from gui.prp.admin import admin_window as aw
from prp.prp_admin import prpAdmin_handler
from prp.prp_admin.prpAdmin_client import JOB_DONE, JOB_ERROR, JOB_FINAL
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from prp.prp_remote import PRPremote
from tests.test_prp_admin_client import _pair


def _line(i):
    return f'2026-12-18 09:{i // 60 % 60:02d}:{i % 60:02d},000 - WARNING - [Port] PoPT: Zeile {i} ' \
           f'{os.urandom(30).hex()}\n'


class TestClientLinkClosed(unittest.TestCase):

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
        self.client._update_progress = lambda: None         # fake root has no TX buffer: deliver only
        self.client.poll()                                  # the PING is delivered

    def test_open_job_ends_link_closed_on_done_runs(self):
        done = []
        self.cl.hold = True                                 # the link breaks: no answer comes
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500}, on_done=done.append)
        self.assertNotIn(job.state, JOB_FINAL)
        self.assertEqual(self.client.link_closed(), 1)
        self.assertEqual((job.state, job.error), (JOB_ERROR, 'link closed'))
        self.assertFalse(self.client.has_active_jobs())
        self.assertEqual(self.client.poll(), [job])
        self.assertEqual(done, [job])

    def test_part_buffer_released(self):
        """ a v2 answer half received: its part buffer goes with the job """
        self.cl.hold = True
        job = self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
        with mock.patch.object(self.client._admin, 'cancel_request') as cancel:
            self.client.link_closed()
        cancel.assert_called_once_with(job.seq, remote=False)   # nothing goes to the dead link

    def test_final_jobs_untouched_counter_check(self):
        job = self.client.request('PING', {})
        self.assertEqual(job.state, JOB_DONE)
        self.assertEqual(self.client.link_closed(), 0)
        self.assertEqual((job.state, job.error), (JOB_DONE, ''))

    def test_release_failing_still_ends_every_job(self):
        self.cl.hold = True
        jobs = [self.client.request('GET_LOGS', {'log': 'popt', 'lines': 500}) for _ in range(2)]
        with mock.patch.object(self.client._admin, 'cancel_request', side_effect=RuntimeError('x')):
            with self.assertLogs('PRP-Admin', level='WARNING'):
                self.assertEqual(self.client.link_closed(), 2)
        self.assertEqual([j.state for j in jobs], [JOB_ERROR, JOB_ERROR])


class TestRemoteCloseEndsJobs(unittest.TestCase):

    def _remote(self, client):
        p = SimpleNamespace(_log_stream=mock.Mock(), _remote_monitor=mock.Mock(), _uid='MD1C00:MD1NOD')
        if client is not None:
            p._prp_admin_client = client
        return p

    def test_close_ends_admin_jobs(self):
        client = mock.Mock()
        PRPremote.close(self._remote(client))
        client.link_closed.assert_called_once_with()

    def test_close_without_admin_window(self):
        """ counter check: no admin client on this link (window never opened) """
        PRPremote.close(self._remote(None))

    def test_close_never_raises(self):
        client = mock.Mock()
        client.link_closed.side_effect = RuntimeError('x')
        p = self._remote(client)
        with self.assertLogs('PoPT', level='WARNING'):
            PRPremote.close(p)
        p._log_stream.close.assert_called_once_with()          # the rest of the cleanup ran before


class _Tree:
    def __init__(self, uids):
        self.items = list(uids)

    def get_children(self, _parent):
        return list(self.items)

    def delete(self, uid):
        self.items.remove(uid)

    def __getattr__(self, name):
        return lambda *a, **k: None


class TestWindowReportsBeforeLeaving(unittest.TestCase):

    # R56: the window reads rows of prp.station_states and keeps one StationProxy per uid; a new PRP instance on
    # the same uid (quick reconnect) has another 'inst'. Step 2a: each has a ClientProxy - when its station is
    # gone or replaced, its open jobs end with 'link closed' (reported) before the window selects another
    ROW = {'uid': 'U1', 'inst': 1, 'ch_id': 1, 'call': 'MD1ABC', 'state': 'admin'}

    def _win(self, found):
        from gui.prp.admin.station_proxy import StationProxy
        polled = []
        old = StationProxy(None, self.ROW)
        client = SimpleNamespace(station=old, link_closed=lambda: polled.append(1) or ['job'])
        win = SimpleNamespace(
            _all_prp=lambda: found, _st_tree=_Tree(['U1']), _uid='U1', _prp=old, _gui_root=None,
            _stations={'U1': old}, _clients={'U1': client}, _st_empty=mock.Mock(),
            _report_done=lambda jobs: polled.append(('reported', tuple(jobs))),
            _select=lambda uid: polled.append(('select', uid)), _command_failed=lambda *a: None,
            _station_state=lambda prp: 'admin')
        return win, old, polled

    def test_station_gone_reported_before_switch(self):
        win, _old, polled = self._win({})
        aw.PRPAdminWindow._scan_stations(win)
        self.assertEqual(polled[:2], [1, ('reported', ('job',))])
        self.assertEqual(win._clients, {})

    def test_station_replaced_reported_before_select(self):
        win, _old, polled = self._win({'U1': dict(self.ROW, inst=2)})
        aw.PRPAdminWindow._scan_stations(win)
        self.assertEqual(polled, [1, ('reported', ('job',)), ('select', 'U1')])

    def test_station_still_there_not_closed_counter_check(self):
        win, old, polled = self._win({'U1': dict(self.ROW)})
        aw.PRPAdminWindow._scan_stations(win)
        self.assertEqual(polled, [])
        self.assertIs(win._stations['U1'], old)             # the same proxy, its row updated
        win._all_prp = lambda: {}                           # and then gone: closed once
        aw.PRPAdminWindow._scan_stations(win)
        self.assertEqual(polled[:1], [1])


if __name__ == '__main__':
    logging.disable(logging.NOTSET)
    unittest.main()
