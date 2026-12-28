"""
P99 (2) (DEV-Direwolf, DIREWOLF>CORE-7, KOORDINATION>CORE-154): what one link measured about its timing, read only.
The timing advice of DEV-Direwolf (core/ext_process/timing_advice.py) reads it through the port
(TxConfirmPortMixin.link_timing_stats); nothing here changes a timer.

Per link (ax25Connection, lazily in its __dict__ - links built without __init__ in tests have none until they count):
    answers_s   the last ANSWERS_MAX answer times from the end of our transmission, s: the samples of _srtt_end, so
                only frames with a TX confirmation (source 'ptt'), Karn and an open poll give none
    i_sent      I frames sent since the link came up (new ones, _send_I)
    repeats     of those sent again: T1 expiry, REJ or SREJ (resend_unACK_buf, the SREJ resend)
    polls_t1    our polls (RR/RNR command with P = 1) because T1 ran out
    rr_in_busy  our RR/RNR queued while port.channel_busy_s() was not None (a foreign carrier: the T2 line);
                counted only on a port with a DCD source (port.dcd_known), else None (the line falls away)

Tk-free, standard library only (Python >= 3.8).
"""
from collections import deque

ANSWERS_MAX = 50


class LinkTiming:
    __slots__ = ('answers', 'i_sent', 'repeats', 'polls_t1', 'rr_in_busy')

    def __init__(self):
        self.answers = deque(maxlen=ANSWERS_MAX)
        self.i_sent = 0
        self.repeats = 0
        self.polls_t1 = 0
        self.rr_in_busy = None

    def answer(self, sample: float):
        self.answers.append(round(float(sample), 3))

    def rr_sent(self, port):
        """ one RR/RNR of ours goes out now; counts it if the port tells a foreign carrier. Only on a port with a
            DCD source (port.dcd_known): elsewhere None from channel_busy_s says nothing, rr_in_busy stays None """
        known, busy_s = getattr(port, 'dcd_known', None), getattr(port, 'channel_busy_s', None)
        if not callable(known) or not callable(busy_s):
            return
        try:
            if known() is not True:
                return
            busy = busy_s()
        except Exception:       # noqa: BLE001  a DCD source that cannot be read: not counted (read only)
            return
        if self.rr_in_busy is None:
            self.rr_in_busy = 0
        if busy is not None:
            self.rr_in_busy += 1


def of(conn) -> LinkTiming:
    """ the counters of a link, created at the first count """
    timing = conn.__dict__.get('_link_timing')
    if timing is None:
        timing = conn.__dict__['_link_timing'] = LinkTiming()
    return timing


def _copy(answers) -> list:
    """ the answers as a list; read from another thread while the link appends: 'deque mutated during iteration'
        is tried again a few times (KOORDINATION KANN to 6ee1b8599), then the samples are left out this time """
    for _try in range(5):
        try:
            return list(answers)
        except RuntimeError:
            continue
    return []


def stats(conn) -> dict:
    """ the dict DEV-Direwolf reads (DIREWOLF>CORE-7): call, answers_s, i_sent, repeats, polls_t1, rr_in_busy (only
        when the port has a DCD source), maxframe and paclen in force now """
    timing = conn.__dict__.get('_link_timing') or LinkTiming()
    out = {'call': str(getattr(conn, 'to_call_str', '') or ''),
           'answers_s': _copy(timing.answers),
           'i_sent': int(timing.i_sent),
           'repeats': int(timing.repeats),
           'polls_t1': int(timing.polls_t1),
           'maxframe': int(getattr(conn, 'parm_MaxFrame', 0) or 0),
           'paclen': int(getattr(conn, 'parm_PacLen', 0) or 0)}
    if timing.rr_in_busy is not None:
        out['rr_in_busy'] = int(timing.rr_in_busy)
    return out
