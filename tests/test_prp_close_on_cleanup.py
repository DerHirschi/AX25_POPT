"""
F3 (DEV-Logs/berichte/BERICHT_HAENGER_LOGS_SOUND.md): when a connection is cleaned up, its PRP log stream
leaves the log hub at once (was: only when the garbage collector removed the connection).

- PRPLogStream.close(): unsubscribes, drops buffers and the OPT 28 tx buffer, sends no OPT 21, idempotent,
  final (task()/start() afterwards do not re-attach the hub)
- PRPremote.close(): never raises
- AX25Conn.conn_cleanup() and NetRomL4Session.conn_cleanup() call it (tolerant, _DummyPRP has no close)
"""
import logging
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.l4_session import _DummyPRP
from prp.prp_const import PRP_OPT_LOG_STREAM
from prp.prp_log_stream import LogStreamHub
from prp.prp_remote import PRPremote
from tests.test_prp_log_stream import _Root, _activate, T0
from tests.test_prp_netrom_l4 import _pair


def _streaming_root():
    root = _Root(budget=4000)
    _activate(root, log_wait=0)
    ls = root.prp_log_stream
    ls._hub = LogStreamHub()
    ls.start()
    for i in range(40):
        ls.offer(T0, 30, 0, f'line {i} ' + 'x' * 60)
    ls.task()
    root.prp_tx_buffer.get_payload_fm_tx_buffer(32)        # frame started
    return root, ls


def test_log_stream_close_leaves_hub_without_abort_frame():
    root, ls = _streaming_root()
    hub = ls._hub
    assert hub in logging.getLogger().handlers
    sent_before = list(root.sent)
    ls.close()
    assert hub not in logging.getLogger().handlers
    assert hub.subscriber_count == 0
    assert ls.pending_lines == 0
    assert not root.prp_tx_buffer.is_prp_opt_id_in_tx_buff(PRP_OPT_LOG_STREAM)
    assert root.sent == sent_before                         # no OPT 21: the link is gone
    ls.close()                                              # idempotent
    assert hub not in logging.getLogger().handlers


def test_log_stream_task_after_close_does_not_resubscribe():
    # PRP>LOGS-2: State still on and authorized - a tasker tick after conn_cleanup must not re-attach the hub
    root, ls = _streaming_root()
    hub = ls._hub
    ls.close()
    assert ls.is_active
    sent_before = list(root.sent)
    ls.task()
    ls.start()
    assert hub.subscriber_count == 0
    assert hub not in logging.getLogger().handlers
    assert root.sent == sent_before                         # no stop()/OPT 21 frames either


def test_prpremote_close_never_raises():
    prp = mock.Mock(spec=PRPremote)
    prp._uid = 'MD1ABC:MD1BBS'
    prp._log_stream = mock.Mock()
    prp._log_stream.close.side_effect = RuntimeError('boom')
    with mock.patch('prp.prp_remote.logger') as log:
        PRPremote.close(prp)
    assert log.warning.called


def test_prpremote_close_ends_the_shell():
    """ PRIO 104: link gone -> the shell of this connection ends; an error there is logged, never raised """
    prp = mock.Mock(spec=PRPremote)
    prp._uid = 'MD1ABC:MD1BBS'
    prp._log_stream, prp._remote_monitor, prp._prp_admin = mock.Mock(), mock.Mock(), mock.Mock()
    PRPremote.close(prp)
    prp._prp_admin.close_shell.assert_called_once_with('link')
    prp._prp_admin.close_shell.side_effect = RuntimeError('boom')
    with mock.patch('prp.prp_remote.logger') as log:
        PRPremote.close(prp)
    assert log.warning.called


def test_ax25_conn_cleanup_closes_prp():
    prp = mock.Mock()
    conn = mock.Mock(tx_buf_ctl=False, _prp_remote=prp)
    conn.rx_tx_buf_guiData.is_empty = True
    AX25Conn.conn_cleanup(conn)
    prp.close.assert_called_once_with()
    conn.own_port.del_connections.assert_called_once_with(conn=conn)


def test_ax25_conn_cleanup_waits_does_not_close():
    """ early return (tx control buffer not empty): the connection lives on, PRP stays open """
    prp = mock.Mock()
    conn = mock.Mock(tx_buf_ctl=True, _prp_remote=prp)
    AX25Conn.conn_cleanup(conn)
    prp.close.assert_not_called()


def test_ax25_conn_cleanup_without_close():
    conn = mock.Mock(tx_buf_ctl=False, _prp_remote=object())
    conn.rx_tx_buf_guiData.is_empty = True
    AX25Conn.conn_cleanup(conn)                             # no AttributeError


def test_ax25_conn_cleanup_close_error_still_removes_connection():
    prp = mock.Mock()
    prp.close.side_effect = RuntimeError('boom')
    conn = mock.Mock(tx_buf_ctl=False, _prp_remote=prp, uid='MD1ABC:MD1BBS')
    conn.rx_tx_buf_guiData.is_empty = True
    with mock.patch('ax25.ax25_l3.ax25Connection.logger') as log:
        AX25Conn.conn_cleanup(conn)
    assert log.error.called
    conn.own_port.del_connections.assert_called_once_with(conn=conn)
    conn._popt_handler.connection_manager.end_connection.assert_called_once_with(conn)


class _CountPRP:
    def __init__(self, fail=False):
        self.closed, self._fail = 0, fail

    def close(self):
        self.closed += 1
        if self._fail:
            raise RuntimeError('boom')


def _l4_session():
    _eng, a, _b = _pair()
    ended = []
    cm = a._popt_handler.connection_manager
    cm.l4_sessions[a.uid] = a
    cm.end_connection = ended.append
    return a, cm, ended


def test_l4_disconnect_closes_prp_once():
    a, cm, ended = _l4_session()
    a._prp_remote = prp = _CountPRP()
    a.on_netrom_disconnect('disc')
    a.on_netrom_disconnect('disc')                          # second call: nothing more
    assert prp.closed == 1
    assert a.uid not in cm.l4_sessions and ended == [a]


def test_l4_disconnect_real_prp_leaves_hub():
    a, _cm, _ended = _l4_session()
    ls = a.prp.prp_log_stream
    hub = LogStreamHub()
    ls._hub = hub
    ls.start()
    assert hub in logging.getLogger().handlers
    a.on_netrom_disconnect('disc')
    assert hub not in logging.getLogger().handlers


def test_l4_disconnect_close_error_still_ends_session():
    a, cm, ended = _l4_session()
    a._prp_remote = _CountPRP(fail=True)
    with mock.patch('ax25.ax25_netrom.l4_session.logger') as log:
        a.on_netrom_disconnect('disc')
    assert log.error.called
    assert a.uid not in cm.l4_sessions and ended == [a]


def test_l4_disconnect_with_dummy_prp():
    a, cm, ended = _l4_session()
    a._prp_remote = _DummyPRP()                             # no close()
    a.on_netrom_disconnect('disc')
    assert ended == [a]


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
