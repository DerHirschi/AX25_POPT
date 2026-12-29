"""
P182 (KOORDINATION>DIREWOLF-58/60, sketch DEV-Direwolf/planung/SKIZZE_GPIO_STATUS_TXSPERRE.md section 1): the live
state of the GPIO signals of one Dire Wolf port, for the query ext.gpio_status (frame "GPIO status").

Rows, only for what is configured on the port:
    ptt       Dire Wolf keys the transmitter: its 'PTT n = 0/1' line (-d o); with 'PTT GPIO n' also the pin level
    dcd_led   Dire Wolf's carrier detect: its 'DCD n = 0/1' line; with 'DCD GPIO n' (an LED) also the pin level
    txinh     'TXINH GPIO n': an input Dire Wolf holds - the pin level only
    popt_dcd  PoPT's own DCD / squelch input (parm_dcd_source 'gpio'): edge_service
    popt_ptt  PoPT's own PTT input (parm_tx_confirm 'gpio'): edge_service
Every row: {sig, pin, dir ('dw_out' | 'dw_in' | 'popt_in'), state ('on' | 'off' | '?'), since_s, changes, source
('dw' | 'edge' | 'pin'), level (True / False / None: the pin read high / low / not readable), hint ('' | 'mismatch'
| 'fallback' | 'no_lines' | 'not_running')}.

READ ONLY: a pin of Dire Wolf is never requested (that would switch its direction and break Dire Wolf's PTT); the
level comes from 'pinctrl get' (one call for every pin asked, at most every LEVELS_TTL_S, no shell). The inputs of
PoPT come from the edges it already has. Nothing here drives an output. Tk-free, Python >= 3.8.
"""
import math
import os
import stat
import threading
import time
from typing import Callable, Dict, Iterable, List, Optional

LEVELS_TTL_S = 0.5          # pin levels read again at most this often (all ports together)
SETTLE_S = 0.3              # a line state younger than this is not compared with the pin (the line comes later)
CONF_CACHE_MAX = 64
ROW_KEYS = ('sig', 'pin', 'dir', 'state', 'since_s', 'changes', 'source', 'level', 'hint')
SIGS = ('ptt', 'dcd_led', 'txinh', 'popt_dcd', 'popt_ptt')

_lock = threading.Lock()
_levels = {'t': None, 'pins': frozenset(), 'got': {}}
_conf_cache: Dict[str, tuple] = {}
_reader = {'fnc': None, 'checked': False}


def _row(sig, pin=None, direction='dw_out', state='?', since_s=None, changes=None, source='dw', level=None,
         hint='') -> dict:
    return dict(sig=sig, pin=pin, dir=direction, state=state, since_s=None if since_s is None else round(since_s, 1),
                changes=changes, source=source, level=level, hint=hint)


# ---------------------------------------------------------------------------- pin levels (read only)
def _pinctrl_reader() -> Optional[Callable[[Iterable[int]], dict]]:
    """ 'pinctrl get a,b,c' through gpio_backend.PinctrlBackend.read_many (a read, it sets nothing up); None without
        pinctrl (not a Raspberry Pi, Windows): levels unknown """
    with _lock:
        if _reader['checked']:
            return _reader['fnc']
    fnc = None
    try:
        from poptGPIO.gpio_backend import PinctrlBackend
        if PinctrlBackend.available():
            fnc = PinctrlBackend().read_many
    except Exception:       # noqa: BLE001  no GPIO on this computer: levels unknown
        fnc = None
    with _lock:
        _reader.update(fnc=fnc, checked=True)
    return fnc


def read_levels(pins, now: Optional[float] = None, reader=None, cached_only: bool = False) -> dict:
    """ {pin: True/False/None} of SoC pins (ints), cached LEVELS_TTL_S for the same or fewer pins.
        cached_only (ext.gpio_state, SECURITY>DIREWOLF-39 SOLL 1): never a program - the cache the admin query
        filled, if fresh, else None """
    pins = frozenset(p for p in pins if isinstance(p, int) and not isinstance(p, bool) and 0 <= p < 64)
    if not pins:
        return {}
    now = time.monotonic() if now is None else now
    with _lock:
        t, have, got = _levels['t'], _levels['pins'], _levels['got']
        if t is not None and now - t < LEVELS_TTL_S and pins <= have:
            return {p: got.get(p) for p in pins}
        if cached_only:
            return {p: (got.get(p) if t is not None and now - t < LEVELS_TTL_S else None) for p in pins}
    fnc = reader if reader is not None else _pinctrl_reader()
    res = {p: None for p in pins}
    if fnc is not None:
        try:
            res.update({p: v for p, v in (fnc(sorted(pins)) or {}).items() if p in res})
        except Exception:   # noqa: BLE001  a failed read: unknown, never 'off'
            pass
    with _lock:
        _levels.update(t=now, pins=pins, got=dict(res))
    return res


def forget():
    """ tests: caches and the reader check """
    with _lock:
        _levels.update(t=None, pins=frozenset(), got={})
        _conf_cache.clear()
        _reader.update(fnc=None, checked=False)


# ---------------------------------------------------------------------------- the conf of the port's instance
def _own_conf_info(path: str):
    """ DirewolfConfInfo of an own direwolf.conf, read again only when it changed; None: not readable or no
        regular file (a FIFO would block, SECURITY>DIREWOLF-7) """
    try:
        real = os.path.realpath(path)
        st = os.stat(real)
    except (OSError, ValueError):
        return None
    if not stat.S_ISREG(st.st_mode):
        return None
    stamp = (real, st.st_mtime_ns, st.st_size)
    with _lock:
        hit = _conf_cache.get(path)
    if hit is not None and hit[0] == stamp:
        return hit[1]
    from core.ext_process.direwolf import read_conf
    info, _err = read_conf(path)
    if info is None:
        return None
    with _lock:
        if len(_conf_cache) > CONF_CACHE_MAX:
            _conf_cache.clear()
        _conf_cache[path] = (stamp, info)
    return info


def conf_info(inst: dict):
    """ the conf PoPT generates for the instance, or its own conf; None: not known """
    from core.ext_process import direwolf_gen as dwg
    if inst.get('conf_mode') == dwg.CONF_MODE_POPT and isinstance(inst.get('gen'), dict):
        try:
            return dwg.parse_conf(dwg.build_conf(inst['gen'], int(inst.get('kiss_port') or 0)))
        except Exception:   # noqa: BLE001  values the checks refuse: not known
            return None
    conf = inst.get('conf')
    return _own_conf_info(str(conf)) if conf else None


def _pins_of(info, attr: str, channel: int) -> List[tuple]:
    """ [(pin or 'chip/n', inverted)] of one channel """
    chips = getattr(info, 'gpiod_chips', {}) or {}
    inv = getattr(info, 'inverted', set()) or set()
    return [(f'{chips[lnr]}/{p}' if lnr in chips else p, lnr in inv)
            for c, p, lnr in getattr(info, attr, ()) if c == channel]


# ---------------------------------------------------------------------------- rows
def _dw_rows(sig, pins, line_state, levels) -> List[dict]:
    """ rows of a Dire Wolf output (PTT, DCD LED); pins [] = the line only (no GPIO: serial, CM108, VOX) """
    on = since = changes = None
    if line_state is not None:
        on, since, changes = line_state
    state = '?' if on is None else ('on' if on else 'off')
    if not pins:
        return [_row(sig, None, 'dw_out', state, since, changes, 'dw', None, 'no_lines' if on is None else '')]
    rows = []
    for pin, inverted in pins:
        level = levels.get(pin) if isinstance(pin, int) else None
        hint = 'no_lines' if on is None else ''
        if on is not None and level is not None and since is not None and since >= SETTLE_S \
                and level != (on != inverted):
            hint = 'mismatch'           # the line and the wire disagree: wrong pin or polarity
        rows.append(_row(sig, pin, 'dw_out', state, since, changes, 'dw', level, hint))
    return rows


def _txinh_rows(pins, levels) -> List[dict]:
    rows = []
    for pin, inverted in pins:
        level = levels.get(pin) if isinstance(pin, int) else None
        state = '?' if level is None else ('on' if level != inverted else 'off')
        rows.append(_row('txinh', pin, 'dw_in', state, None, None, 'pin', level, ''))
    return rows


def _edge_row(sig, pin, svc_pin, inputs, now) -> dict:
    """ an input of PoPT: pin configured, svc_pin the one edge_service holds (None: refused, given up, flooded) """
    if svc_pin is None or inputs is None:
        return _row(sig, pin, 'popt_in', '?', None, None, 'edge', None, 'fallback')
    try:
        st = inputs.state(svc_pin, now)
        ch = inputs.changes(svc_pin, 0, now)
    except Exception:       # noqa: BLE001  the reader stopping: unknown
        st, ch = None, None
    if st is None:
        return _row(sig, svc_pin, 'popt_in', '?', None, None, 'edge', None, '')
    return _row(sig, svc_pin, 'popt_in', 'on' if st[0] else 'off', st[1], ch[1] if ch else None, 'edge', None, '')


def port_status(port_id: int, port_cfg: dict, ext_cfgs, txc=None, edges=None, running: Optional[bool] = None,
                now: Optional[float] = None, level_reader=None, cached_only: bool = False) -> dict:
    """ {'port', 'instance', 'channel', 'running', 'rows', 'gpio' (pin levels readable here)}; rows [] for a port
        without a Dire Wolf of PoPT and without inputs of its own. txc: the port's TxConfirm (or None), edges:
        edge_service.EdgeService (or None), running: the instance runs (None: not known) """
    from poptGPIO.edge_service import dcd_gpio_cfg, ptt_gpio_cfg
    now = time.monotonic() if now is None else now
    pcfg = port_cfg if isinstance(port_cfg, dict) else {}
    name = str(pcfg.get('parm_ext_instance') or '')
    try:
        channel = int(pcfg.get('parm_kiss_channel', 0) or 0)
    except (TypeError, ValueError):
        channel = 0
    inst = next((c for c in (ext_cfgs or ()) if isinstance(c, dict) and c.get('name') == name), None) if name else None
    rows = []
    gpio = False
    if inst is not None:
        info = conf_info(inst)
        ptt = _pins_of(info, 'gpio_pins', channel) if info is not None else []
        dcd = _pins_of(info, 'dcd_gpio_pins', channel) if info is not None else []
        txinh = _pins_of(info, 'txinh_pins', channel) if info is not None else []
        levels = read_levels([p for p, _i in ptt + dcd + txinh], now, level_reader, cached_only)
        gpio = any(v is not None for v in levels.values())
        try:
            sig = txc.signals(now) if txc is not None else {'ptt': None, 'dcd': None}
        except Exception:   # noqa: BLE001  tracker of a port being rebuilt: unknown
            sig = {'ptt': None, 'dcd': None}
        rows += _dw_rows('ptt', ptt, sig.get('ptt'), levels)
        if dcd or sig.get('dcd') is not None:
            rows += _dw_rows('dcd_led', dcd, sig.get('dcd'), levels)
        rows += _txinh_rows(txinh, levels)
        if running is False:
            for r in rows:
                if r['source'] == 'dw':
                    r.update(state='?', hint='not_running')
    inputs = getattr(edges, 'inputs', None) if edges is not None else None
    for sig, cfg_fnc, mapping in (('popt_dcd', dcd_gpio_cfg, 'ports'), ('popt_ptt', ptt_gpio_cfg, 'ptt_ports')):
        try:
            cfg = cfg_fnc(pcfg)
        except Exception:   # noqa: BLE001  values the settings refuse: no input
            cfg = None
        if not cfg:
            continue
        try:
            held = getattr(edges, mapping)().get(port_id) if edges is not None else None
        except Exception:   # noqa: BLE001  the service stopping: the input counts as not held
            held = None
        rows.append(_edge_row(sig, cfg.get('pin'), held, inputs, now))
    return {'port': port_id, 'instance': name, 'channel': channel, 'running': running, 'rows': rows, 'gpio': gpio}


# ---------------------------------------------------------------------------- viewer / operator (F6)
VIEWER_HINTS = ('mismatch', 'fallback', 'no_lines', 'not_running')
VIEWER_ROW_KEYS = ('sig', 'state', 'since_s', 'hint')


def viewer_view(status: dict) -> dict:
    """ P182 F6 (user decision; SECURITY>DIREWOLF-39 MUSS 1): what viewer and operator see of port_status() -
        {'port', 'rows': [{sig, state, since_s (whole seconds), hint}]}. Never pin, level, instance, channel, dir,
        source or changes; a hint only as one of the fixed keys. Built from scratch (an allow list), so a new
        field of port_status never leaks """
    rows = []
    for r in status.get('rows') or ():
        if not isinstance(r, dict) or r.get('sig') not in SIGS:
            continue
        state = r.get('state') if r.get('state') in ('on', 'off') else '?'
        since = r.get('since_s')
        since = (int(since) if isinstance(since, (int, float)) and not isinstance(since, bool)
                 and math.isfinite(since) else None)        # nan / inf: None, never an error (SECURITY-40)
        hint = r.get('hint') if r.get('hint') in VIEWER_HINTS else ''
        rows.append(dict(sig=r['sig'], state=state, since_s=since, hint=hint))
    port = status.get('port')
    return {'port': port if isinstance(port, int) and not isinstance(port, bool) else None, 'rows': rows}
