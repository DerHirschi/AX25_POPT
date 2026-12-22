"""
PoPT (NR-F1): what the routing layers see of the L2 queue of a neighbour link.

The L2 connection (AX25Conn, DEV-AX25) offers one public query, l3_tx_queue_len: the L3 frames handed
to it that wait for the L2 window. The routing never touches the queue itself. To know whether one
frame still waits, every L3 frame put into the queue is counted per neighbour (peer.l3_enq); the
queue is FIFO, so a frame has left it once at least as many frames followed it as the queue holds.
"""


def l2_queue(peer) -> int:
    """L3 frames to this neighbour still waiting in its L2 connection; 0 without one. Never raises."""
    conn = getattr(peer, 'conn', None)
    if conn is None:
        return 0
    try:
        return max(0, int(getattr(conn, 'l3_tx_queue_len', 0) or 0))
    except (TypeError, ValueError):
        return 0


def count_l3_enqueue(peer, conn, send):
    """Run send() (conn.send_l3_frame) and add the frames it queued to peer.l3_enq. A frame over 256
    bytes becomes several (PID 0x08 segments); without the query it counts as one."""
    before = l2_queue(peer) if getattr(peer, 'conn', None) is conn else 0
    result = send()
    after = l2_queue(peer) if getattr(peer, 'conn', None) is conn else 0
    added = after - before if after > before else 1
    try:
        peer.l3_enq = int(getattr(peer, 'l3_enq', 0) or 0) + added
    except (AttributeError, TypeError, ValueError):
        pass        # a peer object without attributes (test fakes): nothing to count
    return result
