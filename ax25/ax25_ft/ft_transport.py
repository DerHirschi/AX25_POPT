"""
File transfer on other transports than AX25Conn (DEV-FileTransfer S7, PLAN_DATEI: FT over NET/ROM L4).

AX25Conn has its own copies of these hooks (_ft_check_incoming_ft, _ft_handle_rx, _ft_queue_handling,
_ft_cron). A transport that wants file transfers calls the functions here with itself as `conn`; it needs
the attributes ft_obj, ft_queue, rx_buf_last_data, send_data(data, file_trans=True), get_tx_buff_len,
is_tx_buff_empty, clear_tx_buff() and get_tx_buff (FileTransport), _send_gui_QSO_rx(data).

    ft_rx(conn, data)        -> True: the frame belongs to a transfer (no CLI, no QSO window)
    ft_cron(conn)            -> True: a transfer is active (call once per cron of the transport)
    ft_disconnected(conn)    the transport is gone: end the transfer (a partial file stays '.part')
    l4_backlog(circuit)      bytes queued on a NET/ROM L4 circuit and not sent yet (its "TX buffer")
"""
from cfg.logger_config import logger
from ax25.ax25_ft.ax25FileTransfer import ft_rx_header_lookup


def ft_rx(conn, data) -> bool:
    """ like AX25Conn: header detection on the frame, then the running transfer takes it """
    if getattr(conn, 'app_bind', None) is not None:
        return False
    data = bytes(data)
    if conn.ft_obj is None:
        ret = ft_rx_header_lookup(data=data, last_pack=conn.rx_buf_last_data)
        if ret:
            ret.connection = conn
            conn.ft_obj = ret
    if conn.ft_obj is None:
        return False
    return bool(conn.ft_obj.ft_rx(data))


def _queue_handling(conn) -> bool:
    if conn.ft_obj is not None:
        if not conn.ft_obj.done:
            return True
        rest = bytes(conn.ft_obj.ft_rx_buf or b'')
        conn.ft_obj = None
        if rest:
            conn._send_gui_QSO_rx(rest)
    if conn.ft_queue:
        conn.ft_obj = conn.ft_queue.pop(0)
        return True
    return False


def ft_cron(conn) -> bool:
    if getattr(conn, 'app_bind', None) is not None:
        return False
    if not _queue_handling(conn):
        return False
    return bool(conn.ft_obj.ft_crone())


def ft_disconnected(conn):
    ft = getattr(conn, 'ft_obj', None)
    queue = list(getattr(conn, 'ft_queue', None) or ())
    for job in ([ft] if ft is not None else []) + queue:
        try:
            if not job.done:
                job.param_wait = 0
                job.abort = True
                if job.class_protocol is not None:
                    job.class_protocol.close_file()
                job.ft_end()
        except Exception as ex:
            logger.warning(f"FT: cleanup after disconnect failed: {ex!r}")
    conn.ft_obj = None
    if hasattr(conn, 'ft_queue'):
        conn.ft_queue = []


def l4_backlog(circuit) -> int:
    """ user data of an L4 circuit not yet sent as a frame (tx_in + txq from the first unsent item) """
    if circuit is None:
        return 0
    try:
        pending = sum(len(d) for d in list(circuit.tx_in))
        txq = list(circuit.txq)
        unacked = min(int(circuit.unacked), len(txq))
        pending += sum(len(item[0]) for item in txq[unacked:])
        return pending
    except Exception:
        return 0
