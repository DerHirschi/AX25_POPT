"""
RNR channel courtesy (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md, R43, user request 22.12.).

While PoPT hears foreign traffic on the radio channel of a link, it asks the peer with RNR (busy reason 'courtesy')
not to send for a while: every further foreign frame restarts the hold time, at most rnr_courtesy_max_s in a row,
then at least rnr_courtesy_rr_min_s without courtesy. Our own sending is untouched (T1, N2, TX confirmation).
This module holds the settings and the timer of one link and the port's test whether a frame is foreign traffic;
the busy reasons and the frames are in AX25Conn. Protocol code, no Tk.
"""
import time

REASONS = ('app', 'digi', 'ft', 'user', 'courtesy')         # busy reasons of a link (spec 3.1)

# setting: (factory value, low, high); port config keys 'parm_' + name, link overrides by name (spec 5.7)
COURTESY_INT = {
    'rnr_courtesy_hold_s':   (10, 2, 120),
    'rnr_courtesy_max_s':    (120, 0, 600),     # 0: courtesy off (no 'without upper limit')
    'rnr_courtesy_rr_min_s': (10, 5, 120),
    'rnr_courtesy_active_s': (30, 5, 300),
}
COURTESY_BOOL = {
    'rnr_courtesy':     False,
    'rnr_courtesy_ui':  False,      # spec 5.6 (RNR-K1): beacons/APRS do not start the courtesy by default
    'rnr_courtesy_own': False,
}
# port types without a shared radio channel (spec 5.1); ax25Port QUIET_FREE_PORT_TYPES plus the TNC emulator bridge
NO_COURTESY_PORT_TYPES = ('AXIP', 'TELNET', 'INTERN', 'TNC2-EMU', 'MESHTASTIC', 'MESHCORE')
STATES = range(5, 17)       # information transfer (spec 4)


def _bool(value, default: bool) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        text = value.strip().lower()
        if text in ('1', 'true', 'yes', 'ja', 'on', 'an'):
            return True
        if text in ('0', 'false', 'no', 'nein', 'off', 'aus'):
            return False
    return default


def courtesy_cfg(port_cfg=None, overrides=None) -> dict:
    """ the settings of a link: port config ('parm_' + name) as default, overrides (by name) win; a broken or
        missing value gives the factory value, out of range is clipped (spec 5.7) """
    port_cfg, overrides = port_cfg or {}, overrides or {}
    out = {}
    for name, (default, low, high) in COURTESY_INT.items():
        raw = overrides.get(name, port_cfg.get('parm_' + name, default))
        try:
            value = int(float(raw))
        except (TypeError, ValueError):
            value = default
        out[name] = min(max(value, low), high)
    for name, default in COURTESY_BOOL.items():
        out[name] = _bool(overrides.get(name, port_cfg.get('parm_' + name, default)), default)
    return out


class Courtesy:
    """ the courtesy timer of one link (spec 3.3, 4): ready - holding - resting; counters (spec 7) """

    def __init__(self):
        self.holding = False
        self.hold_until = 0.0
        self.since = 0.0            # start of the busy period of the reason 'courtesy'
        self.rest_until = 0.0
        self.time_s = 0.0           # counters
        self.starts = 0
        self.max_ends = 0
        self.told = False           # INFO once per link: the first start

    def heard(self, now: float, cfg: dict, peer_active: bool) -> str:
        """ a counting foreign frame: 'start' (set the reason), 'again' (hold restarted) or '' """
        if self.holding:
            self.hold_until = now + cfg['rnr_courtesy_hold_s']
            return 'again'
        if now < self.rest_until or not peer_active or cfg['rnr_courtesy_max_s'] <= 0:
            return ''
        self.holding = True
        self.since = now
        self.hold_until = now + cfg['rnr_courtesy_hold_s']
        self.starts += 1
        return 'start'

    def tick(self, now: float, cfg: dict) -> str:
        """ 'end' (hold time out), 'max' (upper limit, then rest) or '' """
        if not self.holding:
            return ''
        if cfg['rnr_courtesy_max_s'] > 0 and now - self.since >= cfg['rnr_courtesy_max_s']:
            self._stop(now)
            self.rest_until = now + cfg['rnr_courtesy_rr_min_s']
            self.max_ends += 1
            return 'max'
        if now >= self.hold_until:
            self._stop(now)
            return 'end'
        return ''

    def drop(self, now: float = None):
        """ link reset or end, courtesy switched off: no more holding, nothing sent (spec 3.5) """
        if self.holding:
            self._stop(time.time() if now is None else now)
        self.rest_until = 0.0

    def _stop(self, now: float):
        self.holding = False
        self.time_s += max(0.0, now - self.since)

    def stats(self, now: float = None) -> dict:
        running = (time.time() if now is None else now) - self.since if self.holding else 0.0
        return dict(holding=self.holding, time_s=round(self.time_s + max(0.0, running), 1), starts=self.starts,
                    max_ends=self.max_ends)


def _calls(frame):
    """ (source, destination) of a frame, upper case with SSID """
    return (str(getattr(frame.from_call, 'call_str', '') or '').upper(),
            str(getattr(frame.to_call, 'call_str', '') or '').upper())


def frame_is_ours(frame, own_calls, own_digi=None) -> bool:
    """ spec 3.2 rule 4: a frame we repeat as a digipeater (its next unrepeated digi is ours) or our repeat heard
        back, or our own transmission heard back. own_digi(call_str) -> bool: a via call our digi answers to
        besides own_calls (digi SSID R46 S1, digi alias D5; R52-RNR-3), the port decides as for repeating """
    src, _dst = _calls(frame)
    if src in own_calls:
        return True
    try:
        conf = frame.get_frame_conf()
    except Exception:       # a frame without its conf is no digi frame we can tell: not ours
        return False
    c_bits = [(str(call).upper(), bool(h_bit)) for call, h_bit in conf.get('via_calls_str_c_bit', []) or []]
    next_open = next((call for call, h_bit in c_bits if not h_bit), None)
    done = [call for call, h_bit in c_bits if h_bit]
    # the next unrepeated digi is ours: ours to repeat; the last repeated one is ours: our repeat heard back
    # (covers repeated_by_us, 'MD1ABC*,MD1ABC' of a node that puts its call twice: the last repeated one is ours)
    def ours(call):
        return call in own_calls or (own_digi is not None and own_digi(call))

    return bool((next_open and ours(next_open)) or (done and ours(done[-1])))


def counts_for(frame, conn, own_calls, cfg: dict) -> bool:
    """ spec 3.2: does this frame (heard on the link's port) count as foreign traffic for conn """
    src, dst = _calls(frame)
    peer = str(getattr(conn, 'to_call_str_add', '') or getattr(conn, 'to_call_str', '')).upper()
    me = str(getattr(conn, 'my_call_str_add', '') or getattr(conn, 'my_call_str', '')).upper()
    if peer and peer in (src, dst):
        return False                                    # rule 3: the peer of this link (this link), also via a digi
    if frame.ctl_byte.flag == 'UI' and not cfg['rnr_courtesy_ui']:
        return False                                    # rule 6
    own = set(own_calls or ()) | ({me} if me else set())
    if src in own or dst in own:
        # rules 1, 2: our other links only with the option; they mostly use the same own call as this link (SOLL
        # Plan-Protokoll AX25-46). Our own transmissions never count.
        return bool(cfg['rnr_courtesy_own']) and src not in own
    return True
