"""
Bug hunt R67 (Koordination): the link ends in the middle of a transfer (DISC, DM, N2 / T3 out ->
AX25Conn.end_connection). Before, the transfer only got ft_abort() and was dropped together with the queue:
ft_end() never ran for #BIN#, AutoBin, YAPP and YAPP-C - no history entry, no end in the FT log, the upload
reservation and the UDB fetch gate of the peer stayed held (until their 30 min safety nets). Now every protocol
ends as ABORT on both sides, a partial RX file stays '.popt-part' for a resume, queued jobs end too.
"""
import os
import shutil
import tempfile
import time
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_ft import ft_history
from ax25.ax25_ft.ax25FileTransfer import FileTransport
from ax25.ax25_ft.ft_rx_guard import PART_EXT
from ax25.ax25_ft.ft_transport import REASON_LINK_UNSTARTED, ft_link_end
from cfg.constant import FT_MODES
from cfg.log_helpers import Throttle
from tests.ft_loopback import FtLoopback, ft_env, tree_files, worker_busy

PROTOS = ('Bin', 'AutoBin', 'Yapp', 'YappC', 'DIDADIT')


def _link(ft_obj, queue=()):
    """ the parts of an AX25Conn that end_connection touches """
    conn = mock.Mock()
    conn.ft_obj = ft_obj
    conn.ft_queue = list(queue)
    return conn


class TestLinkEndsMidTransfer(unittest.TestCase):
    def setUp(self):
        # ft_end logs a failing step throttled per step: a fresh throttle, so an earlier test (or the order of the
        # tests) cannot swallow the line this test waits for (Testwache R67: flaky by order)
        throttle = mock.patch('cfg.log_helpers._THROTTLE', Throttle())
        throttle.start()
        self.addCleanup(throttle.stop)
        self.tmp = tempfile.mkdtemp(prefix='ft_link_end_')
        self.src = os.path.join(self.tmp, 'src.bin')
        with open(self.src, 'wb') as f:
            f.write(os.urandom(40000))
        self.rx_dir = os.path.join(self.tmp, 'rx')
        os.mkdir(self.rx_dir)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _running(self, proto):
        """ a loopback with the transfer under way on both sides (a slow link: one frame per step) """
        lb = FtLoopback(link_frames=1)
        lb.start_tx(self.src, proto)
        deadline = time.monotonic() + 60
        while time.monotonic() < deadline:
            if not lb.step() and worker_busy():
                time.sleep(0.002)       # DIDADIT: MD5 / file check in a worker
                continue
            rx = lb.rx.ft_obj
            if rx is not None and rx.time_start and (rx.rx_count or 0) > 1000:
                return lb
        self.fail(f'{proto}: transfer did not get under way')

    def _end(self, proto, side):
        with ft_env(self.rx_dir):
            lb = self._running(proto)
            ft = (lb.rx if side == 'rx' else lb.tx).ft_obj
            conn = _link(ft)
            AX25Conn.end_connection(conn)
            entries = list(ft_history._all())
        return ft, conn, entries

    def test_every_protocol_ends_as_abort(self):
        for proto in PROTOS:
            for side in ('rx', 'tx'):
                with self.subTest(proto=proto, side=side):
                    ft, conn, entries = self._end(proto, side)
                    self.assertTrue(ft.done)
                    self.assertIsNone(conn.ft_obj)
                    self.assertEqual(conn.ft_queue, [])
                    self.assertEqual(len(entries), 1)
                    self.assertEqual(entries[0]['result'], 'ABORT')
                    self.assertEqual(entries[0]['dir'], side.upper())

    def test_partial_rx_file_stays_for_a_resume(self):
        for proto in ('Bin', 'AutoBin', 'Yapp'):
            with self.subTest(proto=proto):
                self._end(proto, 'rx')
                files = tree_files(self.rx_dir)
                self.assertTrue(any(f.endswith(PART_EXT) for f in files), files)
                self.assertNotIn('SRC.BIN', [os.path.basename(f) for f in files])
                shutil.rmtree(self.rx_dir)
                os.mkdir(self.rx_dir)

    def test_end_hook_of_the_running_and_the_queued_transfer_runs(self):
        """ UDB GET (ft_udb.send_file on_end): the fetch gate of the peer is freed at once, not after 30 min """
        with ft_env(self.rx_dir):
            lb = self._running('AutoBin')
            running = lb.tx.ft_obj
            running.end_hook = run_hook = mock.Mock()
            queued = FileTransport(filename=self.src, protocol='AutoBin', connection=lb.tx, tx_wait=0,
                                   direction='TX')
            queued.end_hook = queue_hook = mock.Mock()
            AX25Conn.end_connection(_link(running, [queued]))
        run_hook.assert_called_once_with()
        queue_hook.assert_called_once_with()
        self.assertTrue(queued.done)

    def test_queued_job_has_its_own_reason(self):
        """ Koordination R67: a job the link took along unstarted is no plain ABORT in the history """
        with ft_env(self.rx_dir):
            lb = self._running('AutoBin')
            running = lb.tx.ft_obj
            queued = FileTransport(filename=self.src, protocol='AutoBin', connection=lb.tx, tx_wait=0,
                                   direction='TX')
            AX25Conn.end_connection(_link(running, [queued]))
            entries = list(ft_history._all())
        by_start = {bool(e['start']): (e['result'], e['reason']) for e in entries}
        self.assertEqual(by_start[True], ('ABORT', ''))                         # was running: plain abort
        self.assertEqual(by_start[False], ('ABORT', REASON_LINK_UNSTARTED))     # never started
        self.assertEqual(queued._trace_result(), f'ABORT ({REASON_LINK_UNSTARTED})')

    def test_reason_text_in_every_language(self):
        from ax25.ax25_ft.ft_fmt import reason_text
        from cfg.string_tab_ft import STR_TABLE_FT
        texts = STR_TABLE_FT['ft_rsn_link_unstarted']
        self.assertEqual(len(texts), len(STR_TABLE_FT['ft_rsn_store']))     # DE, EN and the 9 translations
        self.assertEqual(texts[1], REASON_LINK_UNSTARTED)
        self.assertEqual(len(set(texts[2:])), 9)                             # real texts, not the English fallback
        for lang, text in enumerate(texts):
            self.assertEqual(reason_text(REASON_LINK_UNSTARTED, lambda k, i=lang: STR_TABLE_FT[k][i]), text)

    def test_ft_end_that_raises_still_ends_the_link(self):
        """ Koordination R67: ft_end throws -> the link is taken down all the same """
        with ft_env(self.rx_dir):
            lb = self._running('Bin')
            ft = lb.rx.ft_obj
            conn = _link(ft)
            conn.vr = conn.vs = 3
            with mock.patch.object(FileTransport, 'ft_end', side_effect=RuntimeError('boom')), \
                    self.assertLogs(level='WARNING'):
                AX25Conn.end_connection(conn)
        conn.link_disco.assert_called_once_with(reconnect=True)
        conn.set_T1.assert_called_once_with()
        self.assertEqual((conn.vr, conn.vs), (0, 0))
        self.assertIsNone(conn.ft_obj)

    def test_ended_transfer_is_not_ended_twice(self):
        ft = mock.Mock(done=True)
        conn = _link(ft)
        ft_link_end(conn)
        ft.ft_abort.assert_not_called()
        ft.ft_end.assert_not_called()
        self.assertIsNone(conn.ft_obj)

    def test_a_failing_abort_still_ends(self):
        ft = mock.Mock(done=False, class_protocol=None)
        ft.ft_abort.side_effect = OSError('boom')
        conn = _link(ft)
        with self.assertLogs(level='WARNING'):
            ft_link_end(conn)
        ft.ft_end.assert_called_once_with()
        self.assertIsNone(conn.ft_obj)

    def test_a_broken_transfer_never_costs_the_end_of_the_link(self):
        """ Core R67: an exception in the FT end must not skip link_disco, T1 and vr/vs """
        class Broken:
            @property
            def done(self):
                raise RuntimeError('broken')
        conn = _link(Broken(), ['not a job'])
        conn.uid = 'MD1TX:MD2RX'
        conn.vr = conn.vs = 5
        with self.assertLogs(level='ERROR'):
            AX25Conn.end_connection(conn, reconn=False)
        conn.link_disco.assert_called_once_with(reconnect=False)
        conn.set_T1.assert_called_once_with()
        self.assertEqual((conn.vr, conn.vs), (0, 0))
        self.assertIsNone(conn.ft_obj)
        self.assertEqual(conn.ft_queue, [])

    def test_a_failing_end_step_costs_no_other_step(self):
        """ Testwache R67: ft_end - a failing step (FT log, statistics, result) is logged, the others run and the
            UDB gate of the peer is freed once """
        from ax25.ax25_ft import ax25FileTransfer as aft
        stats = mock.Mock()
        stats.count_end.side_effect = OSError(28, 'No space left on device')
        for target in ((aft, 'trace_end'), (aft, 'FT_STATS'), (FileTransport, '_trace_result')):
            with self.subTest(target=target[1]):
                with ft_env(self.rx_dir):
                    lb = self._running('Bin')
                    ft = lb.rx.ft_obj
                    ft.end_hook = gate = mock.Mock()
                    conn = _link(ft)
                    if target[1] == 'FT_STATS':
                        patch = mock.patch.object(aft, 'FT_STATS', stats)
                    else:
                        patch = mock.patch.object(*target, side_effect=OSError(28, 'No space left on device'))
                    with patch, self.assertLogs(level='ERROR') as logs:
                        AX25Conn.end_connection(conn)
                    entries = list(ft_history._all())
                gate.assert_called_once_with()
                self.assertTrue(ft.done)
                conn.link_disco.assert_called_once_with(reconnect=True)
                self.assertEqual(len(entries), 1, 'the history entry still comes')
                self.assertTrue(any('end of the transfer' in line for line in logs.output), logs.output)
                ft.ft_end()                                 # a second end does nothing again
                gate.assert_called_once_with()

    def test_protocol_list_is_complete(self):
        """ a new protocol in FT_MODES needs its line here ('Text' has no receiver of its own) """
        self.assertEqual(set(FT_MODES) - {'Text'}, set(PROTOS))


if __name__ == '__main__':
    unittest.main()
