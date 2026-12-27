"""
R72 PRIO 106: the window "Fern-GPIO" (remote GPIO) - the Tk-free part (sketch DEV-Plan-Wizard SKIZZE_FERN_GPIO.md,
spec doc/protokolle/PRP_GPIO.md sections 7, 8 and 11). The window (gui/automation/guiRemoteGpio.py) only draws what
this module says; every rule and text choice is here and tested without Tk.

    board_pos(phys) -> (row, col)       the 40-pin header as on the board: row 0 = even pins 2..40 (top), row 1 =
                                        odd pins 1..39 (bottom), pin 1 bottom left
    pin_look(pin, target=None) -> Look  symbol, style and the reason key of one row of prp.gpio_client
    symbol(sym, plain)                  the replacement letter where a font lacks the Unicode sign
    hint(rows, peer) -> Hint or None    the one line under the head (H1..H9 of the sketch), most important first
    age_text(age_s, now, lang)          'as of 14:03:12 (2 min ago)' and whether it is stale
    switch_menu(pin) -> [MenuItem]      the click menu of a released output, inside the limits of the LIST
    confirm_text(...)                   the confirmation question with path, frames and time to the answer
    exchange_s(...)                     air time of one exchange (request and answer) at 1200 Bd, section 8
    keyed_peer(pairs, call)             the peer with a key for a call of a table (right click "Fern-GPIO ...")

Texts are keys of cfg/string_tab_automation.py (prefix rg_); placeholders are filled by the window. Peer names come
from the Pi and are already made visible by prp.prp_gpio.client.show_name (T4).
"""
from collections import namedtuple
from collections.abc import Mapping


COLS = 20
INTERVALS = (0, 5, 15, 60)              # prp.prp_gpio.client.INTERVALS (minutes; 0 = off, the default)
MANUAL_MIN_S = 10                       # client.MANUAL_MIN_S: "Abfragen" greyed this long
STALE_OFF_S = 30 * 60                   # interval off: the state counts as old after 30 min
TX_DELAY_S = 0.3                        # section 8: 150 B/s at 1200 Bd, TXDelay 300 ms
BAUD = 1200
PRP_FRAME = 7                           # 8D 81, OPT, LEN 2, CRC16 2
BODY_REQ, BODY_ANS = 13, 17             # appendix B body of a request / an answer
PULSE_MIN_MS = 100                      # poptGPIO.remote_gpio.MIN_PULSE_MS
PULSE_MAX_MS = 5000                     # sketch section 5: "Puls 0,1 - 5,0 s"
ON_FOR_MAX_MIN = 60                     # sketch section 5: "Ein für 1 - 60 min"
SVC_VER_KNOWN = 1

# data sizes of section 8 (DATA of the request, DATA of the answer)
REQ_DATA = {'read': 5, 'sens': 5, 'list': 5, 'pulse': 4}
ANS_DATA = {'read': 17, 'pulse': 5}


AX25_UI_HEAD = 20                       # prp.prp_ui.hub.AX25_UI_HEAD (a test keeps them equal: no core import here)

# the 40-pin header, prp.prp_gpio.header.PINS / BUS (a test keeps them equal): phys -> (kind, bcm), bcm -> bus use
PINS = {
    1: ('3V3', None), 2: ('5V', None), 3: ('GPIO', 2), 4: ('5V', None), 5: ('GPIO', 3), 6: ('GND', None),
    7: ('GPIO', 4), 8: ('GPIO', 14), 9: ('GND', None), 10: ('GPIO', 15), 11: ('GPIO', 17), 12: ('GPIO', 18),
    13: ('GPIO', 27), 14: ('GND', None), 15: ('GPIO', 22), 16: ('GPIO', 23), 17: ('3V3', None), 18: ('GPIO', 24),
    19: ('GPIO', 10), 20: ('GND', None), 21: ('GPIO', 9), 22: ('GPIO', 25), 23: ('GPIO', 11), 24: ('GPIO', 8),
    25: ('GND', None), 26: ('GPIO', 7), 27: ('ID', 0), 28: ('ID', 1), 29: ('GPIO', 5), 30: ('GND', None),
    31: ('GPIO', 6), 32: ('GPIO', 12), 33: ('GPIO', 13), 34: ('GND', None), 35: ('GPIO', 19), 36: ('GPIO', 16),
    37: ('GPIO', 26), 38: ('GPIO', 20), 39: ('GND', None), 40: ('GPIO', 21),
}
BUS = {0: 'ID_SD', 1: 'ID_SC', 2: 'I2C1 SDA', 3: 'I2C1 SCL', 4: '1-Wire', 7: 'SPI0 CE1', 8: 'SPI0 CE0',
       9: 'SPI0 MISO', 10: 'SPI0 MOSI', 11: 'SPI0 SCLK', 14: 'UART TXD', 15: 'UART RXD'}


def airtime_s(info_len: int, digis: int = 0, baud: int = BAUD) -> float:
    """ prp.prp_ui.hub.airtime_s: one UI frame on the air """
    return (AX25_UI_HEAD + 7 * int(digis) + int(info_len)) * 8.0 / max(1, int(baud))


def unknown_pins() -> dict:
    """ every pin of the header with nothing known (before the first rows of the core) """
    return {phys: {'phys': phys, 'kind': kind, 'bcm': bcm, 'bus': BUS.get(bcm, '')}
            for phys, (kind, bcm) in PINS.items()}


def set_req_data(n: int) -> int:
    return 2 + 4 * max(1, int(n))       # 6 B for 1 pin, 34 B for 8 pins


def set_ans_data(n: int) -> int:
    return 6 + 3 * max(1, int(n))       # 9 B for 1 pin, 30 B for 8 pins


def sens_ans_data(n: int) -> int:
    return 9 + 3 * max(0, int(n))       # 27 B for 6 sensors


Look = namedtuple('Look', 'sym style reason locked')
MenuItem = namedtuple('MenuItem', 'op key value dur max_value')      # op 'on' / 'off' / 'on_for' / 'pulse'
Hint = namedtuple('Hint', 'code key buttons')                       # buttons: keys of the window's actions

# signs (sketch section 3: never only the colour) and the letter where an old Tk font lacks the sign
SYM_SUPPLY, SYM_GND, SYM_ON, SYM_OFF, SYM_IN1, SYM_IN0 = '+', '⏚', '▲', '△', '▼', '▽'
SYM_SENSOR, SYM_BUS, SYM_NONE, SYM_UNKNOWN, SYM_WAIT, SYM_ERROR = '◆', '═', '·', '?', '◷', '✗'
SYM_OK, SYM_LOCK, SYM_TIMER = '✓', '⊘', '⏱'        # ⊘: Tk shows no emoji (🔒) with most fonts
PLAIN = {SYM_GND: 'G', SYM_ON: 'O', SYM_OFF: 'o', SYM_IN1: 'I', SYM_IN0: 'i', SYM_SENSOR: 'S', SYM_BUS: 'B',
         SYM_NONE: '.', SYM_WAIT: 'W', SYM_ERROR: 'X', SYM_OK: 'V', SYM_LOCK: 'L', SYM_TIMER: 'T'}

STYLES = ('v33', 'v5', 'gnd', 'id', 'out_on', 'out_off', 'in_1', 'in_0', 'sensor', 'bus', 'none', 'unknown',
          'wait', 'unconfirmed', 'error')
# fill colour of the pin, the board is drawn the same in the light and the dark theme (like a real board)
FILL = {'v33': '#e8901c', 'v5': '#d23a2a', 'gnd': '#2b2b2b', 'id': '#c8c8c8', 'out_on': '#2fae4a',
        'out_off': '#8fb59a', 'in_1': '#2f6fd6', 'in_0': '#9cc0f0', 'sensor': '#8e44ad', 'bus': '#1aa3a3',
        'none': '#9a9a9a', 'unknown': '#9a9a9a', 'wait': '#f1c40f', 'unconfirmed': '#f1c40f', 'error': '#d63031'}
TEXT_ON = {'gnd': '#ffffff', 'v5': '#ffffff', 'out_on': '#ffffff', 'in_1': '#ffffff', 'sensor': '#ffffff',
           'bus': '#ffffff', 'error': '#ffffff'}
LEGEND = (('+', 'v33', 'rg_lg_supply'), (SYM_GND, 'gnd', 'rg_lg_gnd'), (SYM_ON, 'out_on', 'rg_lg_out_on'),
          (SYM_OFF, 'out_off', 'rg_lg_out_off'), (SYM_IN1, 'in_1', 'rg_lg_in_1'), (SYM_IN0, 'in_0', 'rg_lg_in_0'),
          (SYM_SENSOR, 'sensor', 'rg_lg_sensor'), (SYM_BUS, 'bus', 'rg_lg_bus'), (SYM_NONE, 'none', 'rg_lg_none'),
          (SYM_UNKNOWN, 'unknown', 'rg_lg_unknown'), (SYM_WAIT, 'wait', 'rg_lg_wait'),
          (SYM_ERROR, 'error', 'rg_lg_error'), (SYM_LOCK, 'out_off', 'rg_lg_lock'))
BUS_USES = ('I2C', 'SPI', 'UART', 'ID_')        # header.BUS values that mean a bus (1-Wire is a sensor pin)

# results and states of the client (rows()['pins'][i]['pending'] 'refused:<code>', rows()['error'])
REFUSED_KEYS = {'NOT_RELEASED': 'rg_r_not_released', 'TOO_LONG': 'rg_r_too_long', 'CONFLICT': 'rg_r_conflict',
                'HW_ERROR': 'rg_r_hw_error', 'NO_SET_RIGHT': 'rg_h_no_set', 'NO_READ_RIGHT': 'rg_h_no_read',
                'NO_DEVICE': 'rg_h_no_device', 'BUSY': 'rg_h_busy', 'no_key': 'rg_h_no_key',
                'path_too_long': 'rg_h_path', 'busy': 'rg_h_channel', 'bad_answer': 'rg_h_bad_answer',
                'no_answer': 'rg_h_no_answer', 'FORMAT': 'rg_h_code', 'UNKNOWN_TYPE': 'rg_h_code'}


def _get(row, key, default=None):
    return row.get(key, default) if isinstance(row, Mapping) else default


# ------------------------------------------------------------------------------------------------ the board
def board_pos(phys: int) -> tuple:
    """ (row, col): row 0 the even pins (top), row 1 the odd pins (bottom); pin 1 bottom left """
    phys = int(phys)
    if not 1 <= phys <= 2 * COLS:
        raise ValueError(f'phys: 1..{2 * COLS}')
    return (0 if phys % 2 == 0 else 1), (phys - 1) // 2


def symbol(sym: str, plain: bool) -> str:
    """ the sign, or its letter where the font lacks it (old Tk font under Windows, sketch section 3) """
    return PLAIN.get(sym, sym) if plain else sym


def _bus(pin) -> bool:
    return any(str(_get(pin, 'bus') or '').startswith(use) for use in BUS_USES)


def pin_look(pin, target=None) -> Look:
    """ symbol, style, reason key and lock of one row of prp.gpio_client['pins'] (section 11). target: the value
    the window sent for this pin (None: nothing sent) - a confirmed pin that reads otherwise is an error """
    kind = _get(pin, 'kind')
    if kind == '3V3':
        return Look(SYM_SUPPLY, 'v33', 'rg_k_3v3', False)
    if kind == '5V':
        return Look(SYM_SUPPLY, 'v5', 'rg_k_5v', False)
    if kind == 'GND':
        return Look(SYM_GND, 'gnd', 'rg_k_gnd', False)
    if kind == 'ID':
        return Look('', 'id', 'rg_k_id', False)
    readable, out, settable = (_get(pin, 'readable') is True, _get(pin, 'out') is True,
                               _get(pin, 'settable') is True)
    locked = readable and out and not settable
    pending = str(_get(pin, 'pending') or '')
    level = _get(pin, 'level')
    if pending == 'sent':
        return Look(SYM_WAIT, 'wait', 'rg_p_sent', locked)
    if pending.startswith('refused:'):
        code = pending.split(':', 1)[1]
        return Look(SYM_ERROR, 'error', REFUSED_KEYS.get(code, 'rg_h_code'), locked)
    if pending == 'unconfirmed':
        return Look(SYM_UNKNOWN, 'unconfirmed', 'rg_p_unconfirmed', locked)
    if pending == 'confirmed' and target is not None and level is not None and bool(level) != bool(target):
        return Look(SYM_ERROR, 'error', 'rg_p_mismatch', locked)
    if _get(pin, 'sensors'):
        return Look(SYM_SENSOR, 'sensor', 'rg_k_sensor', locked)
    if not readable:
        if _bus(pin):
            return Look(SYM_BUS, 'bus', 'rg_k_bus', False)
        return Look(SYM_NONE, 'none', 'rg_k_none', False)
    if level is None:
        return Look(SYM_UNKNOWN, 'unknown', 'rg_p_unknown', locked)
    if out:
        return Look(SYM_ON if level else SYM_OFF, 'out_on' if level else 'out_off',
                    'rg_k_locked' if locked else 'rg_k_out', locked)
    return Look(SYM_IN1 if level else SYM_IN0, 'in_1' if level else 'in_0', 'rg_k_in', False)


def switchable(pin) -> bool:
    """ a released output of this operator (settable contains the right of the asker, section 9 of the sketch) """
    return (_get(pin, 'kind') == 'GPIO' and _get(pin, 'readable') is True and _get(pin, 'out') is True
            and _get(pin, 'settable') is True)


def timer_text(left_s) -> str:
    """ '⏱07:12' for a running time or pulse (left_s of READ), '' without one """
    if not isinstance(left_s, int) or isinstance(left_s, bool) or left_s <= 0:
        return ''
    minutes, seconds = divmod(left_s, 60)
    if minutes >= 100:
        return f'{SYM_TIMER}{minutes // 60}h{minutes % 60:02d}'
    return f'{SYM_TIMER}{minutes:02d}:{seconds:02d}'


def label(pin, plain=False, width=14) -> str:
    """ the name next to the pin: 'BCM 27 / Lüfter', lock sign and time; cut with '…' (the detail field shows it
    whole) """
    bcm = _get(pin, 'bcm')
    name = str(_get(pin, 'name') or '')
    if bcm is None:
        return ''
    text = name if name and name != f'BCM {bcm}' else f'GPIO{bcm}'
    if pin_look(pin).locked:
        text = symbol(SYM_LOCK, plain) + text
    if len(text) > width:
        text = text[:width - 1] + '…'
    timer = timer_text(_get(pin, 'left_s'))
    return f'{text} {symbol(SYM_TIMER, plain)}{timer[1:]}' if timer else text


def sensor_text(sensor, lang: int) -> str:
    """ '1-Wire 21,4 °C' / '⚠ alt' when stale / '–' never read; the unit in its metric form (section 3.5) """
    name = str(_get(sensor, 'name') or '?')
    value = _get(sensor, 'value')
    if value is None:
        return f'{name} –'
    unit = {'temp': '°C', 'hum': '%', 'press': 'hPa'}.get(_get(sensor, 'what'), '')
    text = f'{name} {number(value, lang, 1)}{(" " + unit) if unit else ""}'
    return text + (' ⚠' if _get(sensor, 'stale') is True else '')


def number(value, lang: int, digits: int = 1) -> str:
    """ decimal sign by language: '21.4' in English, '21,4' in the others of the string table """
    text = f'{float(value):.{digits}f}'
    return text if int(lang) == 1 else text.replace('.', ',')


# ------------------------------------------------------------------------------------------------ the head
def hint(rows, peer: str = '') -> 'Hint or None':
    """ the one hint line under the head (sketch section 6), most important first; None: nothing to say """
    error = str(_get(rows, 'error') or '')
    if error == 'no_key':
        return Hint('H1', 'rg_h_no_key', ('new_peer',))
    if error == 'no_answer':
        return Hint('H2', 'rg_h_no_answer', ('refresh', 'new_peer'))
    if error == 'NO_READ_RIGHT':
        return Hint('H3', 'rg_h_no_read', ())
    if error == 'NO_SET_RIGHT':
        return Hint('H4', 'rg_h_no_set', ())
    if error == 'NO_DEVICE':
        return Hint('H6', 'rg_h_no_device', ())
    if error == 'BUSY':
        return Hint('H6', 'rg_h_busy', ())
    if error == 'busy':
        return Hint('H7', 'rg_h_channel', ('refresh',))
    if error == 'path_too_long':
        return Hint('H7', 'rg_h_path', ())
    if error == 'bad_answer':
        return Hint('H9', 'rg_h_bad_answer', ())
    if error:
        return Hint('H9', 'rg_h_code', ())
    ver = _get(rows, 'svc_ver')
    if isinstance(ver, int) and not isinstance(ver, bool) and ver > SVC_VER_KNOWN:
        return Hint('H9', 'rg_h_newer', ())
    pins = _get(rows, 'pins') or ()
    outs = [p for p in pins if _get(p, 'readable') is True and _get(p, 'out') is True]
    if _get(rows, 'layout') is True and outs and not any(_get(p, 'settable') is True for p in outs):
        return Hint('H4', 'rg_h_read_only', ())
    return None


def error_code(rows) -> str:
    """ the code for "refused (code n)" of H9 """
    error = str(_get(rows, 'error') or '')
    return error[5:] if error.startswith('code ') else error


def age_text(age_s, interval_min: int):
    """ (key, seconds) for the head: 'rg_age_none' (no state yet), else 'rg_age' / 'rg_age_old' with the age in
    seconds. Old: older than twice the interval, with the interval off older than 30 min """
    if not isinstance(age_s, int) or isinstance(age_s, bool) or age_s < 0:
        return 'rg_age_none', None
    limit = 2 * int(interval_min) * 60 if interval_min else STALE_OFF_S
    return ('rg_age_old' if age_s > limit else 'rg_age'), age_s


def ago(seconds: int) -> tuple:
    """ ('rg_ago_s' / 'rg_ago_min' / 'rg_ago_h', number) """
    if seconds < 60:
        return 'rg_ago_s', int(seconds)
    if seconds < 3600:
        return 'rg_ago_min', int(seconds // 60)
    return 'rg_ago_h', int(seconds // 3600)


# ------------------------------------------------------------------------------------------------ switching
def on_max_min(pin) -> int:
    """ the longest 'on for' in minutes the GUI offers: the LIST limit, at most 60 (0 = no limit at the Pi: 60) """
    max_s = _get(pin, 'max_on_s') or 0
    if not isinstance(max_s, int) or max_s <= 0:
        return ON_FOR_MAX_MIN
    return min(ON_FOR_MAX_MIN, max_s // 60)


def pulse_max_ms(pin) -> int:
    ms = _get(pin, 'max_pulse_ms') or 0
    return min(PULSE_MAX_MS, ms) if isinstance(ms, int) and ms >= PULSE_MIN_MS else 0


def switch_menu(pin) -> list:
    """ the click menu of a released output (sketch section 5): durations only inside the limits of the LIST.
    'on' without a time only when the Pi allows no limit (max_on_s 0), else 'on (at most n)' with that time.
    Absolute values only, never 'toggle' (automation plan 3.9.2). [] for any other pin """
    if not switchable(pin):
        return []
    max_s = _get(pin, 'max_on_s') or 0
    max_s = max_s if isinstance(max_s, int) and max_s > 0 else 0
    items = [MenuItem('on', 'rg_m_on' if not max_s else 'rg_m_on_max', 1, max_s, max_s),
             MenuItem('off', 'rg_m_off', 0, 0, 0)]
    if on_max_min(pin) >= 1:
        items.append(MenuItem('on_for', 'rg_m_on_for', 1, min(10, on_max_min(pin)), on_max_min(pin)))
    if pulse_max_ms(pin):
        items.append(MenuItem('pulse', 'rg_m_pulse', 1, min(500, pulse_max_ms(pin)), pulse_max_ms(pin)))
    return items


def duration_text(seconds: int, lang: int) -> str:
    """ '45 s', '10 min', '1 h 30 min' """
    seconds = int(seconds)
    if seconds < 60:
        return f'{seconds} s'
    if seconds < 3600:
        return f'{seconds // 60} min' if seconds % 60 == 0 else f'{number(seconds / 60, lang, 1)} min'
    hours, rest = divmod(seconds, 3600)
    return f'{hours} h' + (f' {rest // 60} min' if rest // 60 else '')


def exchange_s(req_data: int, ans_data: int, digis: int = 0) -> float:
    """ seconds from sending to the answer at 1200 Bd (section 8): request and answer, each frame once more per
    digi on the air, TXDelay per frame """
    copies = 1 + int(digis)
    req = airtime_s(req_data + PRP_FRAME + BODY_REQ, digis, BAUD) + TX_DELAY_S
    ans = airtime_s(ans_data + PRP_FRAME + BODY_ANS, digis, BAUD) + TX_DELAY_S
    return copies * (req + ans)


def switch_cost(op: str, digis: int = 0) -> tuple:
    """ (frames sent by this station, seconds to the answer) for one SET entry or a PULSE """
    if op == 'pulse':
        return 1, exchange_s(REQ_DATA['pulse'], ANS_DATA['pulse'], digis)
    return 1, exchange_s(set_req_data(1), set_ans_data(1), digis)


def refresh_cost(sensors: int, digis: int = 0, layout: bool = True) -> float:
    """ seconds of one refresh: READ and SENS (and LIST while the layout is not known) """
    total = exchange_s(REQ_DATA['read'], ANS_DATA['read'], digis)
    total += exchange_s(REQ_DATA['sens'], sens_ans_data(sensors), digis)
    if not layout:
        total += exchange_s(REQ_DATA['list'], 63, digis)        # section 8: a typical LIST answer
    return total


def action_key(item: MenuItem) -> str:
    """ the text of the confirmation for the menu item """
    if item.op == 'off':
        return 'rg_c_off'
    if item.op == 'pulse':
        return 'rg_c_pulse'
    if item.op == 'on' and not item.dur:
        return 'rg_c_on'
    return 'rg_c_on_for'


def rest_key(pin) -> str:
    return 'rg_v_on' if _get(pin, 'rest') else 'rg_v_off'


# ------------------------------------------------------------------------------------------------ right click
def _norm(call) -> str:
    return str(call or '').strip().rstrip('*').upper()


def keyed_peer(pairs, call) -> str:
    """ the peer with a key of PRP over UI for a call shown in a table ('' = none: no entry in the menu).
    The exact call first (MH: with SSID), else the only pair of the call without SSID (UserDB: base call) """
    call = _norm(call).rsplit(':', 1)[-1]
    if not call:
        return ''
    peers = []
    for pair in pairs or ():
        if isinstance(pair, (list, tuple)) and len(pair) >= 2:
            peers.append(_norm(pair[1]))
    if call in peers:
        return call
    if '-' in call:
        return ''
    same = sorted({p for p in peers if p.split('-')[0] == call})
    return same[0] if len(same) == 1 else ''


def pairs_of(answer) -> list:
    """ [(own, peer)] of a prp.ui_keys answer (frozen or not), [] for anything else """
    pairs = _get(answer, 'pairs')
    if not isinstance(pairs, (list, tuple)):
        return []
    return [(str(p[0]).upper(), str(p[1]).upper()) for p in pairs if isinstance(p, (list, tuple)) and len(p) >= 2]


def own_of(pairs, peer) -> list:
    """ the own calls that have a key with this peer """
    peer = _norm(peer)
    return sorted({own for own, p in pairs if p == peer})


def ports_of(port_cfgs, own) -> list:
    """ the ports whose stations include the own call (port ids sorted) """
    own = _norm(own)
    out = []
    for port_id, cfg in (port_cfgs.items() if isinstance(port_cfgs, Mapping) else ()):
        calls = _get(cfg, 'parm_StationCalls') or ()
        if any(_norm(c) == own for c in calls if isinstance(c, str)):
            out.append(port_id)
    return sorted(out, key=lambda p: (not isinstance(p, int), p if isinstance(p, int) else str(p)))


def vias_of(text) -> tuple:
    """ 'MD2DIG, MD3DIG' -> ('MD2DIG', 'MD3DIG'); the facade checks the calls again (at most 2) """
    return tuple(v.upper() for v in str(text or '').replace(',', ' ').split() if v)


# ------------------------------------------------------------------------------------ port and path per peer
# R72 gap audit: the window kept neither - choosing another peer reset the port and left the path of the one before
# (a peer opened over the wrong digis). Kept in the GUI config (gui_main_parm, mirror), at most PEER_WAYS_MAX peers.
PEER_WAYS_KEY = 'gui_remote_gpio_peers'
PEER_WAYS_MAX = 50


def peer_way(raw, peer) -> tuple:
    """ (port id or None, path text) last used for a peer; (None, '') unknown or not readable """
    way = _get(raw, _norm(peer))
    port = _get(way, 'port')
    vias = _get(way, 'vias')
    vias = [v for v in vias if isinstance(v, str)] if isinstance(vias, (list, tuple)) else []
    return (port if type(port) is int else None), ', '.join(vias_of(' '.join(vias))[:2])


def with_way(raw, peer, port, vias) -> dict:
    """ the kept ways with this one (the newest last; the oldest dropped beyond PEER_WAYS_MAX) """
    out = {str(k): dict(v) for k, v in (raw.items() if isinstance(raw, Mapping) else ()) if isinstance(v, Mapping)}
    out.pop(_norm(peer), None)
    out[_norm(peer)] = {'port': port if type(port) is int else None, 'vias': list(vias_of(' '.join(vias))[:2])}
    while len(out) > PEER_WAYS_MAX:
        out.pop(next(iter(out)))
    return out
