"""
PoPT (NR-F1): what the routing layers see of the L2 queue of a neighbour link.

The L2 connection (AX25Conn, DEV-AX25) offers one public query, l3_tx_queue_len: the L3 frames handed
to it that wait for the L2 window. The routing never touches the queue itself. To know whether one
frame still waits, every L3 frame put into the queue is counted per neighbour (peer.l3_enq); the
queue is FIFO, so a frame has left it once at least as many frames followed it as the queue holds.
"""

from core.routing.constants import L2_DATA_STATE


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
    if not result:
        return result           # nothing queued: nothing to count
    after = l2_queue(peer) if getattr(peer, 'conn', None) is conn else 0
    added = after - before if after > before else 1
    try:
        peer.l3_enq = int(getattr(peer, 'l3_enq', 0) or 0) + added
    except (AttributeError, TypeError, ValueError):
        pass        # a peer object without attributes (test fakes): nothing to count
    return result


def l2_unacked(peer) -> int:
    """PoPT (NR-F5): I frames of this neighbour link sent and not yet acknowledged by L2 (its window), in the
    data state; 0 without a link or when it cannot be read. Never raises. On an L3 link every I frame is an L3
    frame (or a PID 0x08 segment of one), so the FIFO count of l3_enq goes on through the window."""
    conn = getattr(peer, 'conn', None)
    if conn is None:
        return 0
    try:
        state = getattr(conn, 'l3_state_id', None)
        if state is not None and int(state) < L2_DATA_STATE:
            return 0
        return len(getattr(conn, 'tx_buf_unACK', None) or {})
    except (TypeError, ValueError):
        return 0


def l2_seq_mark(peer):
    """(link, V(R), V(A)) of the neighbour's L2 link in the data state, read only; None if it cannot be read
    (no link, link in setup / reset / teardown, fakes without sequence variables). V(A) is the oldest
    unacknowledged N(S), V(S) if all is acknowledged: sending alone does not move it. The link is the connection
    object itself, compared with 'is' (review DEV-Plan-Protokoll: id() of a freed object may come back for a new
    one); the mark is replaced every sample and dropped on a link reset, so it keeps an old link only briefly."""
    conn = getattr(peer, 'conn', None)
    if conn is None:
        return None
    try:
        state = getattr(conn, 'l3_state_id', None)
        if state is not None and int(state) < L2_DATA_STATE:
            return None     # S0-S4: not in the data state, nothing counts
        vs = int(getattr(conn, 'vs'))
        unack = getattr(conn, 'tx_buf_unACK', None) or {}
        return conn, int(getattr(conn, 'vr')), int(next(iter(unack), vs))
    except Exception:
        return None     # no sequence variables (fake link): no progress is seen


def l2_progress(peer, tic: int) -> int:
    """PoPT (NR-F5): tic10 of the last L2 progress seen on the link (an I frame of ours acknowledged or one of
    the neighbour's taken in sequence), 0 if none seen. Call it about once per second; a sample after a gap of
    more than 2 s, another L2 connection or the engine's link reset (it clears peer.l2_track) start a new base
    without progress. Never raises."""
    try:
        mark = l2_seq_mark(peer)
        old = getattr(peer, 'l2_track', None)
        peer.l2_track = None if mark is None else (mark, tic)
        if mark is not None and old is not None:
            old_mark, old_tic = old
            if tic - old_tic <= 200 and mark[0] is old_mark[0] and mark[1:] != old_mark[1:]:
                peer.l2_progress = tic
        return int(getattr(peer, 'l2_progress', 0) or 0)
    except (AttributeError, TypeError, ValueError):
        return 0        # a peer object without attributes (test fakes): no progress
