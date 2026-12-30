"""
P99 (2): AX.25 timing advice from the Dire Wolf lines of the port's own sessions (sketch
DEV-Direwolf/planung/SKIZZE_P99_2_TIMING.md, approved by the coordination 28.12.; user 25.12.: "first a proposal,
automatic only after release, with limits").

Measured (TimingLog, fed by the port's TxConfirm, core/ext_process/tx_confirm.py):
    transmissions   handing over to Dire Wolf -> 'PTT n = 1' -> 'PTT n = 0', the bytes of its frames
    carriers        'DCD n = 1' -> 'DCD n = 0', and whether a frame of the channel was decoded right after
    stations        the callsigns heard on the channel ('[n.m] SRC>DST...', the receive lines)
Per link (optional, port.link_timing_stats() of DEV-Core; without it T1/T2/Maxframe have no data):
    answers_s, i_sent, repeats, polls_t1, rr_sent, rr_in_busy, maxframe, paclen

advise() turns that into rows - pure, no Tk, no I/O. A row only proposes from MIN_* samples on and always says on
what it rests (n, time span, median, p95). TXDELAY is a consistency check only: never proposed shorter than set
(coordination 28.12.). What Dire Wolf cannot see (the radio's real key-up time, the DCD time of the others) is a
hint, never a value.

Threads: the TimingLog is fed from the instance's reader thread (under TxConfirm's lock) and read by the facade
query (snapshot(), its own lock). Python >= 3.8, stdlib only.
"""
import math
import re
import threading
from collections import deque
from typing import Dict, List, Optional

from core.ext_process import fec_airtime
from core.ext_process.ext_const import DW_HEAD_TIME

BURSTS_MAX = 2000           # transmissions kept per port
CARRIERS_MAX = 2000         # carriers kept per port
CALLS_MAX = 500             # stations kept per port (oldest go first)
WINDOW_S = 24 * 3600.0      # only samples of the last 24 h count
ACTIVE_S = 600.0            # a station heard within this time is active (persistence)
DECODE_AFTER_S = 2.0        # a frame decoded within this time after a carrier ended belongs to it

MIN_BURSTS = 30             # transmissions before TXD / TXDELAY are proposed
MIN_ANSWERS = 20            # answer times (all links) before T1 is proposed
MIN_I_SENT = 20             # I frames before Maxframe is proposed
MIN_RR = 20                 # own RR/RNR before T2 says anything
MIN_CARRIERS = 50           # carriers before the slottime hint

STUFFING = 1.03             # bit stuffing, estimate for mixed data
FCS_FLAG_BYTES = 3          # FCS 2 + one flag between frames
OVERHEAD_MAX_S = 5.0        # a measured overhead beyond this is no TXDELAY (a stuck PTT, a lost line)
BURST_MAX_S = 60.0

PERSIST_MIN = 32
PERSIST_MAX = 255
REPEAT_RATE_MAX = 0.20      # Maxframe -1 above this share of repeated I frames
BURST_T1_SHARE = 0.5        # ... or when a full burst takes longer than this share of T1
RR_BUSY_SHARE = 0.10        # T2 hint above this share of own RR sent into a foreign carrier
HIDDEN_SHARE = 0.20         # slottime hint above this share of carriers without a decoded frame
T1_FACTOR = 1.5             # T1 at least p95 of the answer times x this
T1_FLOOR_MS = 1000
# SECURITY>DIREWOLF-27: the automatic (not the display) must not follow one station: T1 and Maxframe of the whole
# port are changed automatically only from at least AUTO_CALLS_MIN calls with enough samples each, each call one
# vote (its own p95 / repeat share), the median of the votes decides
AUTO_CALLS_MIN = 3
CALL_ANSWERS_MIN = 5        # answer times of one call before it votes on T1
CALL_I_MIN = 5              # I frames to one call before it votes on Maxframe

STATE_NO_DATA = 'no_data'
STATE_OK = 'ok'
STATE_PROPOSE = 'propose'
STATE_HINT = 'hint'

# row -> (form field of the port settings or None (other window), port config key)
ROWS = (
    ('txd', 'txd', 'parm_TXD'),
    ('kiss_txd', None, 'parm_kiss_TXD'),
    ('persist', None, 'parm_kiss_Pers'),
    ('slottime', None, 'parm_kiss_Slot'),
    ('t1_min', 't1_min', 'parm_T1_min'),
    ('t2', None, 'parm_T2'),
    ('maxframe', 'maxframe', 'parm_MaxFrame'),
    ('fec', None, None),            # R82: Dire Wolf's FEC transmit in the air time (a hint only, nothing to set)
)
ROW_FIELD = {key: field for key, field, _cfg in ROWS}
ROW_CFG = {key: cfg for key, _field, cfg in ROWS}

_CALL = r'[A-Z0-9]{1,6}(?:-[0-9]{1,2})?'
_RX_SRC_RE = re.compile(r'^\[([0-9]{1,2})\.[0-9]{1,2}' + DW_HEAD_TIME + r'\] (' + _CALL + r')>', re.ASCII)


def _median(values):
    vals = sorted(values)
    if not vals:
        return None
    mid = len(vals) // 2
    return vals[mid] if len(vals) % 2 else (vals[mid - 1] + vals[mid]) / 2.0


def _p95(values):
    vals = sorted(values)
    if not vals:
        return None
    return vals[min(len(vals) - 1, int(math.ceil(0.95 * len(vals))) - 1)]


def _int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def airtime_s(nbytes: int, baud: int, nframes: int = 1, fec=None) -> float:
    """ seconds the frames of one transmission take on the air at baud (FCS, flags, stuffing estimated); fec
        (fec_airtime.port_fec): Dire Wolf's FX.25 on top, per frame - the frames of a burst taken as equally long """
    baud = max(1, _int(baud, 1200))
    frames = max(1, int(nframes))
    bits = (max(0, int(nbytes)) + FCS_FLAG_BYTES * frames) * 8 * STUFFING
    extra = frames * fec_airtime.extra_s(max(0, int(nbytes)) // frames, baud, fec) if fec else 0.0
    return bits / float(baud) + extra


class TimingLog:
    """ the measurements of one port's Dire Wolf channel, bounded rings. All note_* take a monotonic time """

    def __init__(self, channel: int = 0):
        self.channel = int(channel)
        self._lock = threading.Lock()
        self._bursts = deque(maxlen=BURSTS_MAX)     # (t_on, wait_s, dur_s, nbytes, nframes)
        self._carriers = deque(maxlen=CARRIERS_MAX)  # [t_on, t_off, decoded]
        self._calls = {}                            # call -> last heard
        self._dcd_on = None
        self._dcd_decoded = False
        self._rx_prefix = f'[{self.channel}.'

    def note_burst(self, t_handover: Optional[float], t_on: float, t_off: float, nbytes: int, nframes: int):
        dur = t_off - t_on
        if dur <= 0 or dur > BURST_MAX_S or nframes <= 0:
            return
        wait = None if t_handover is None else max(0.0, t_on - t_handover)
        with self._lock:
            self._bursts.append((t_on, wait, dur, int(nbytes), int(nframes)))

    def note_dcd(self, on: bool, t: float):
        with self._lock:
            if on:
                if self._dcd_on is None:
                    self._dcd_on = t
                    self._dcd_decoded = False
            elif self._dcd_on is not None:
                self._carriers.append([self._dcd_on, t, self._dcd_decoded])
                self._dcd_on = None
                self._dcd_decoded = False

    def note_line(self, line: str, t: float):
        """ any other line of the instance: a receive line of this channel marks a station and its carrier """
        text = str(line)
        if not text.startswith(self._rx_prefix):
            return
        m = _RX_SRC_RE.match(text)
        if not m or int(m.group(1)) != self.channel:
            return
        with self._lock:
            calls = self._calls
            calls.pop(m.group(2), None)
            calls[m.group(2)] = t
            while len(calls) > CALLS_MAX:
                calls.pop(next(iter(calls)))
            if self._dcd_on is not None:        # decoded while the carrier still stands
                self._dcd_decoded = True
            elif self._carriers and self._carriers[-1][1] >= t - DECODE_AFTER_S:
                self._carriers[-1][2] = True    # Dire Wolf writes the frame right after the carrier ended

    def snapshot(self, now: float) -> dict:
        """ plain copies of the samples of the last WINDOW_S """
        since = now - WINDOW_S
        with self._lock:
            bursts = [b for b in self._bursts if b[0] >= since]
            carriers = [tuple(c) for c in self._carriers if c[0] >= since and c[1] <= now - DECODE_AFTER_S]
            active = sum(1 for t in self._calls.values() if t >= now - ACTIVE_S)
            first = min([b[0] for b in bursts] + [c[0] for c in carriers] + list(self._calls.values()) or [now])
        return {'bursts': bursts, 'carriers': carriers, 'active': active, 'span_s': max(0.0, now - first)}


def _basis(values, span_s, scale=1.0, digits=0):
    med, p95 = _median(values), _p95(values)
    return {'n': len(values), 'span_s': int(span_s),
            'median': None if med is None else round(med * scale, digits),
            'p95': None if p95 is None else round(p95 * scale, digits)}


def _row(key, current, state, why, proposed=None, basis=None, auto=False):
    return {'key': key, 'field': ROW_FIELD[key], 'cfg_key': ROW_CFG[key], 'current': current,
            'proposed': proposed, 'state': state, 'why': why, 'basis': basis or {'n': 0}, 'auto': bool(auto)}


def _off_by(a, b, rel=0.2, absolute=0):
    return abs(a - b) > max(absolute, rel * abs(b))


def _advise_overhead(cfg, snap, fec=None) -> List[dict]:
    baud = _int(cfg.get('parm_baud'), 1200)
    txd = _int(cfg.get('parm_TXD'), 400)
    k_txd, k_tail = _int(cfg.get('parm_kiss_TXD'), 30), _int(cfg.get('parm_kiss_Tail'), 15)
    over = []
    for _t, _wait, dur, nbytes, nframes in snap['bursts']:
        o = dur - airtime_s(nbytes, baud, nframes, fec)      # R82: Dire Wolf's FX.25 bytes are no TXDELAY
        if 0.0 <= o <= OVERHEAD_MAX_S:
            over.append(o)
    basis = _basis(over, snap['span_s'], 1000.0)
    if len(over) < MIN_BURSTS:
        return [_row('txd', txd, STATE_NO_DATA, 'adv_why_few_tx', basis=basis),
                _row('kiss_txd', k_txd, STATE_NO_DATA, 'adv_why_few_tx', basis=basis)]
    med_ms = basis['median']
    rows = []
    prop = int(round(med_ms / 10.0) * 10)
    if _off_by(prop, txd, absolute=50):
        rows.append(_row('txd', txd, STATE_PROPOSE, 'adv_why_txd', prop, basis))
    else:
        rows.append(_row('txd', txd, STATE_OK, 'adv_why_ok', basis=basis))
    expect_ms = (k_txd + k_tail) * 10
    if med_ms > expect_ms + max(100, 0.2 * expect_ms):
        # Dire Wolf keys longer than the KISS values say (its conf wins?): raise to match - never shorter
        prop_k = max(k_txd, int(math.ceil(med_ms / 10.0)) - k_tail)
        rows.append(_row('kiss_txd', k_txd, STATE_HINT, 'adv_why_kiss_txd_long', prop_k, basis))
    else:
        rows.append(_row('kiss_txd', k_txd, STATE_OK, 'adv_why_kiss_txd_kept', basis=basis))
    return rows


def _advise_channel(cfg, snap) -> List[dict]:
    pers = _int(cfg.get('parm_kiss_Pers'), 80)
    slot = _int(cfg.get('parm_kiss_Slot'), 40)
    rows = []
    n = snap['active']
    p_basis = {'n': n, 'span_s': int(snap['span_s']), 'median': None, 'p95': None}
    if snap['span_s'] < ACTIVE_S:
        rows.append(_row('persist', pers, STATE_NO_DATA, 'adv_why_short', basis=p_basis))
    else:
        prop = max(PERSIST_MIN, min(PERSIST_MAX, int(round(255.0 / (n + 1)))))
        if _off_by(prop, pers, absolute=16):
            rows.append(_row('persist', pers, STATE_PROPOSE, 'adv_why_persist', prop, p_basis))
        else:
            rows.append(_row('persist', pers, STATE_OK, 'adv_why_ok', basis=p_basis))
    carriers = snap['carriers']
    hidden = [0.0 if c[2] else 1.0 for c in carriers]
    c_basis = {'n': len(carriers), 'span_s': int(snap['span_s']), 'median': None,
               'p95': None, 'share': round(sum(hidden) / len(hidden), 2) if hidden else None}
    if len(carriers) < MIN_CARRIERS:
        rows.append(_row('slottime', slot, STATE_NO_DATA, 'adv_why_few_dcd', basis=c_basis))
    elif c_basis['share'] > HIDDEN_SHARE:
        rows.append(_row('slottime', slot, STATE_HINT, 'adv_why_hidden', basis=c_basis))
    else:
        rows.append(_row('slottime', slot, STATE_OK, 'adv_why_ok', basis=c_basis))
    return rows


def _advise_links(cfg, links, span_s, fec=None) -> List[dict]:
    t1_min = _int(cfg.get('parm_T1_min'), 3000)
    t1_max = _int(cfg.get('parm_T1_max'), 30000)
    t2 = _int(cfg.get('parm_T2'), 2888)
    t2_auto = bool(cfg.get('parm_T2_auto', True))
    mf = _int(cfg.get('parm_MaxFrame'), 3)
    mf_auto = bool(cfg.get('parm_MaxFrameAuto', True))
    if links is None:
        return [_row('t1_min', t1_min, STATE_NO_DATA, 'adv_why_no_links'),
                _row('t2', t2, STATE_NO_DATA, 'adv_why_no_links', auto=t2_auto),
                _row('maxframe', mf, STATE_NO_DATA, 'adv_why_no_links', auto=mf_auto)]
    answers, i_sent, repeats, rr_sent, rr_busy = [], 0, 0, 0, 0
    per_call = {}           # call -> [answers, i_sent, repeats] (several links of one call are one call)
    paclen = _int(cfg.get('parm_PacLen'), 160)
    for link in links:
        if not isinstance(link, dict):
            continue
        got = [float(a) for a in (link.get('answers_s') or ())
               if isinstance(a, (int, float)) and not isinstance(a, bool) and 0 < a < 600]
        answers += got
        n_i, n_rep = max(0, _int(link.get('i_sent'))), max(0, _int(link.get('repeats')))
        i_sent += n_i
        repeats += n_rep
        call = link.get('call')
        if isinstance(call, str) and call:
            # base call without SSID: MD1AAA-1, -2, -3 are one station, one vote (SECURITY>DIREWOLF-28)
            entry = per_call.setdefault(call.strip().upper().split('-', 1)[0], [[], 0, 0])
            entry[0] += got
            entry[1] += n_i
            entry[2] += n_rep
        rr_sent += max(0, _int(link.get('rr_sent')))
        rr_busy += max(0, _int(link.get('rr_in_busy')))
        paclen = max(paclen, _int(link.get('paclen'), 0))
    rows = []
    a_basis = _basis(answers, span_s, 1.0, 2)
    if len(answers) < MIN_ANSWERS:
        rows.append(_row('t1_min', t1_min, STATE_NO_DATA, 'adv_why_few_answers', basis=a_basis))
    else:
        prop = _t1_of(a_basis['p95'], t1_max)
        if _off_by(prop, t1_min):
            rows.append(_row('t1_min', t1_min, STATE_PROPOSE, 'adv_why_t1', prop, a_basis))
        else:
            rows.append(_row('t1_min', t1_min, STATE_OK, 'adv_why_ok', basis=a_basis))
    votes = [_p95(v[0]) for v in per_call.values() if len(v[0]) >= CALL_ANSWERS_MIN]
    rows[-1]['auto_proposed'] = _t1_of(_median(votes), t1_max) if len(votes) >= AUTO_CALLS_MIN else None
    rows[-1]['basis']['calls'] = len(votes)
    r_basis = {'n': rr_sent, 'span_s': int(span_s), 'median': None, 'p95': None,
               'share': round(rr_busy / rr_sent, 2) if rr_sent else None}
    if rr_sent < MIN_RR:
        rows.append(_row('t2', t2, STATE_NO_DATA, 'adv_why_few_rr', basis=r_basis, auto=t2_auto))
    elif r_basis['share'] > RR_BUSY_SHARE:
        rows.append(_row('t2', t2, STATE_HINT, 'adv_why_t2_busy', basis=r_basis, auto=t2_auto))
    else:
        rows.append(_row('t2', t2, STATE_OK, 'adv_why_ok', basis=r_basis, auto=t2_auto))
    baud = _int(cfg.get('parm_baud'), 1200)
    burst = airtime_s(mf * (paclen + 20), baud, mf, fec)
    m_basis = {'n': i_sent, 'span_s': int(span_s), 'median': None, 'p95': None,
               'share': round(repeats / i_sent, 2) if i_sent else None, 'burst_s': round(burst, 1)}
    if i_sent < MIN_I_SENT:
        rows.append(_row('maxframe', mf, STATE_NO_DATA, 'adv_why_few_i', basis=m_basis, auto=mf_auto))
    elif mf > 1 and (m_basis['share'] > REPEAT_RATE_MAX or burst > BURST_T1_SHARE * t1_min / 1000.0):
        why = 'adv_why_mf_repeats' if m_basis['share'] > REPEAT_RATE_MAX else 'adv_why_mf_burst'
        rows.append(_row('maxframe', mf, STATE_HINT if mf_auto else STATE_PROPOSE, why, mf - 1, m_basis,
                         auto=mf_auto))
    else:
        rows.append(_row('maxframe', mf, STATE_OK, 'adv_why_ok', basis=m_basis, auto=mf_auto))
    shares = [v[2] / v[1] for v in per_call.values() if v[1] >= CALL_I_MIN]
    m_basis['calls'] = len(shares)
    if rows[-1]['proposed'] is None:
        rows[-1]['auto_proposed'] = None
    elif burst > BURST_T1_SHARE * t1_min / 1000.0:
        rows[-1]['auto_proposed'] = mf - 1      # own frames and own T1 only: no station can cause this
    elif len(shares) >= AUTO_CALLS_MIN and _median(shares) > REPEAT_RATE_MAX:
        rows[-1]['auto_proposed'] = mf - 1
    else:
        rows[-1]['auto_proposed'] = None
    return rows


def _t1_of(p95_s, t1_max: int):
    if p95_s is None:
        return None
    return max(T1_FLOOR_MS, min(t1_max, int(math.ceil(p95_s * T1_FACTOR * 10.0)) * 100))


def auto_value(row: dict):
    """ the value the automatic may set from a row: rows from the links carry 'auto_proposed' (None = the
        automatic leaves it, SECURITY>DIREWOLF-27), the others their proposal """
    return row.get('auto_proposed') if 'auto_proposed' in row else row.get('proposed')


def _fec_label(fec) -> str:
    if isinstance(fec, tuple):
        return f'FX.25 {fec[1]}'
    return {fec_airtime.OFF: 'off', fec_airtime.UNKNOWN: '?'}.get(fec, '-')


def _advise_fec(cfg, snap, fec) -> List[dict]:
    """ R82: does Dire Wolf send what the air time assumes? With FX.25 set, the overhead left after the FX.25 air
        time must lie nearer to TXDELAY + TXTAIL than the one left after the plain air time - else Dire Wolf sends
        no FX.25 (Dire Wolf 1.6 ignores FX25TX in the conf without a word: measured on ws2). UNKNOWN (FX25TX 1,
        IL2P, other values): no correction, a hint """
    label = _fec_label(fec)
    if fec == fec_airtime.UNKNOWN:
        return [_row('fec', label, STATE_HINT, 'adv_why_fec_unknown')]
    if not isinstance(fec, tuple):
        return [_row('fec', label, STATE_OK, 'adv_why_fec_none')]
    baud = _int(cfg.get('parm_baud'), 1200)
    expect = (_int(cfg.get('parm_kiss_TXD'), 30) + _int(cfg.get('parm_kiss_Tail'), 15)) / 100.0
    with_fec, plain = [], []
    for _t, _wait, dur, nbytes, nframes in snap['bursts']:
        o_fec, o_plain = dur - airtime_s(nbytes, baud, nframes, fec), dur - airtime_s(nbytes, baud, nframes)
        if -OVERHEAD_MAX_S <= o_fec <= OVERHEAD_MAX_S and 0.0 <= o_plain <= OVERHEAD_MAX_S:
            with_fec.append(o_fec)
            plain.append(o_plain)
    basis = _basis(with_fec, snap['span_s'], 1000.0)
    if len(with_fec) < MIN_BURSTS:
        return [_row('fec', label, STATE_NO_DATA, 'adv_why_few_tx', basis=basis)]
    if abs(_median(plain) - expect) < abs(_median(with_fec) - expect):
        return [_row('fec', label, STATE_HINT, 'adv_why_fec_missing', basis=basis)]
    return [_row('fec', label, STATE_OK, 'adv_why_fec_ok', basis=basis)]


def advise(port_cfg: dict, snap: Optional[dict], links=None, fec=None) -> List[dict]:
    """ the rows for one port in the order of ROWS. snap: TimingLog.snapshot() or None (no TX confirmation:
        every row of the transmissions has no data); links: port.link_timing_stats() or None; fec: the port's
        FEC transmit (fec_airtime.port_fec, R82; None: no Dire Wolf of PoPT - the air time as before) """
    cfg = port_cfg if isinstance(port_cfg, dict) else {}
    if snap is None:
        snap = {'bursts': [], 'carriers': [], 'active': 0, 'span_s': 0.0}
    rows = (_advise_overhead(cfg, snap, fec) + _advise_channel(cfg, snap)
            + _advise_links(cfg, links, snap['span_s'], fec) + _advise_fec(cfg, snap, fec))
    if not snap['bursts'] and not snap['carriers']:
        for row in rows[:4]:
            if row['state'] == STATE_NO_DATA:
                row['why'] = 'adv_why_no_txc'
    return rows


def shown_rows(rows: List[dict], limit: int = 3) -> List[dict]:
    """ the GUI's few lines (settings without scroll): proposals first, then hints """
    order = {STATE_PROPOSE: 0, STATE_HINT: 1}
    return sorted((r for r in rows if r['state'] in order), key=lambda r: order[r['state']])[:limit]


def summary(rows: List[dict]) -> Dict[str, int]:
    out = {STATE_PROPOSE: 0, STATE_HINT: 0, STATE_OK: 0, STATE_NO_DATA: 0}
    for row in rows:
        out[row['state']] = out.get(row['state'], 0) + 1
    return out


LINKS_MAX = 256             # links of one port taken into the advice at most


def collect(port_cfg: dict, live_port, now: float) -> dict:
    """ the advice of one port from its live object (ext.timing_advice, timing_auto): {'rows', 'txc', 'links'}.
        live_port: the running port or None; its TxConfirm (_txc) gives the measurements, link_timing_stats()
        (DEV-Core) the per-link data - a fault there costs only the link rows """
    tracker = getattr(live_port, '_txc', None)
    log = getattr(tracker, 'timing', None)
    snap = log.snapshot(now) if isinstance(log, TimingLog) else None
    links = None
    stats = getattr(live_port, 'link_timing_stats', None)
    if callable(stats):
        try:
            got = stats()
        except Exception:       # DEV-Core's part: only the link rows have no data
            got = None
        links = list(got)[:LINKS_MAX] if isinstance(got, (list, tuple)) else None
    fec = None
    tx_fec = getattr(live_port, 'tx_fec', None)
    if callable(tx_fec):
        try:
            fec = tx_fec()
        except Exception:       # the port's part: the air time as without FEC
            fec = None
    rows = advise(dict(port_cfg) if isinstance(port_cfg, dict) else {}, snap, links, fec)
    return {'rows': rows, 'txc': snap is not None, 'links': links is not None}
