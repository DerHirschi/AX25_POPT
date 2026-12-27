"""
    PoPT - monitor text, Tk-free (PRIO 65 D4, sketch DEV-Logs/berichte/SKIZZE_PRIO65_D4_STATIONSMONITOR.md 8.2).

    The main monitor (gui/guiMain/frames/guiMain_MonFrame.py) and the station monitor windows
    (gui/station_monitor/window.py) turn frame dicts into the same text:

        mon_conf = mon_conf_from(distance=True, aprs_dec=True, nr_dec=True, prp_dec='1', hex_out=False,
                                 decoding='Auto')
        text, spans = format_batch(frames, mon_conf, colors)
        # spans: [(tag, start, end)] as character offsets into text, for Text.tag_add('1.0 + {start}c', ...)

    Port colours per port: port_tag_options(port_cfg) -> (tx options, rx options) for Text.tag_config().
    N182 point 3 (B-0569): format_batch(..., pacsat=True) marks a PACSAT line (pacsat_source) with PACSAT_TAG and
    PACSAT_TAG + ':' + its source call - the main monitor opens the FT manager on it with a double click.
"""
from ax25.ax25_util.ax25monitor import monitor_frame_inp
from ax25aprs.aprs_dec import parse_aprs_fm_ax25frame, symbol_field_offset
from ax25aprs.aprs_symbol import symbol_of
from cfg.constant import DEF_PORT_MON_TX_COL, DEF_PORT_MON_BG_COL, DEF_PORT_MON_RX_COL
from fnc.str_fnc import tk_filter_bad_chars
from gui.guiMain.mon_color_model import tag_name


def mon_conf_from(distance=False, aprs_dec=False, nr_dec=False, prp_dec='', hex_out=False,
                  decoding='Auto', own_loc='') -> dict:
    """ the decoder switches of the monitor as monitor_frame_inp() takes them ('port_name' is set per frame).
    Distances come with the frames ('mon_dist', computed by the core); own_loc from the config mirror """
    return {
        "own_loc": str(own_loc or ''),
        "distance": bool(distance),
        "aprs_dec": bool(aprs_dec),
        "nr_dec": bool(nr_dec),
        "prp_dec": str(prp_dec),
        "hex_out": bool(hex_out),
        "decoding": str(decoding),
    }


def frame_tag(frame: dict) -> str:
    """ port colour tag of a frame: tx<port> / rx<port> """
    port_id = (frame.get('port_conf') or {}).get('parm_PortNr', -1)
    return f"tx{port_id}" if frame.get('tx', False) else f"rx{port_id}"


def aprs_symbol_key(frame: dict):
    """ APRS symbol (table, code) of a UI frame, or None (DEV-APRS: symbol_of on the decoded packet) """
    if frame.get('ctl_flag') != 'UI':
        return None
    try:
        return symbol_of(parse_aprs_fm_ax25frame(frame))
    except Exception:       # noqa: BLE001 - a broken packet only means no symbol
        return None


PACSAT_TAG = 'pacsat'
PACSAT_DEST = 'QST-1'                       # PACSAT broadcasts (B-0569): UI frames with PID 0xBB / 0xBD to QST-1
PACSAT_PIDS = ('0xbb', '0xbd')


def pacsat_source(frame: dict) -> str:
    """ the source call of a PACSAT line (a UI frame with PID 0xBB / 0xBD to QST-1), '' for every other frame """
    if frame.get('ctl_flag') != 'UI' or str(frame.get('pid_hex', '') or '').lower() not in PACSAT_PIDS:
        return ''
    if str(frame.get('to_call_str', '') or '').strip().upper() != PACSAT_DEST:
        return ''
    call = str(frame.get('from_call_str', '') or '').strip().upper()
    return call if call and all(c.isalnum() or c == '-' for c in call) else ''     # a Tk tag name: no blanks


def pacsat_call_of(tags) -> str:
    """ the source call of the PACSAT tag among the tags of a text index, '' without one """
    for tag in tags or ():
        if str(tag).startswith(PACSAT_TAG + ':'):
            return str(tag)[len(PACSAT_TAG) + 1:]
    return ''


def format_batch(frames, mon_conf: dict, colors=None, symbol_at=None, pacsat=False) -> tuple:
    """ (text, [(tag, start, end)]): the monitor lines of frames (already cleaned for Tk) and their tags as
    character offsets into the text. colors: active MonitorColors or None (G6b category colours, RX frames only).
    symbol_at: a list that gets, per frame, the offset of its APRS symbol image - in the SYMBOL line of the APRS
    block (ax25aprs.aprs_dec.symbol_field_offset, R69 user wish: not in front of the header any more) - or None.
    pacsat: a PACSAT line gets the spans PACSAT_TAG and PACSAT_TAG:<source call> (N182 point 3, main monitor) """
    parts = []
    spans = []
    pos = 0
    conf = dict(mon_conf)
    for frame in frames or ():
        port_conf = frame.get('port_conf') or {}
        conf['port_name'] = port_conf.get('parm_PortName', '')
        var = tk_filter_bad_chars(monitor_frame_inp(frame, conf))
        end = pos + len(var)
        spans.append((frame_tag(frame), pos, end))
        src = pacsat_source(frame) if pacsat else ''
        if src:
            spans.extend(((PACSAT_TAG, pos, end), (f'{PACSAT_TAG}:{src}', pos, end)))
        if symbol_at is not None:
            at = symbol_field_offset(var)
            symbol_at.append(None if at is None else pos + at)
        # GUI-2-45 b (R49): a category colours received frames only; own TX keeps the TX colour of its port
        if colors is not None and not frame.get('tx', False):
            cat = colors.category(frame)
            if cat:
                spans.append((tag_name(cat), pos, end))
        parts.append(var)
        pos = end
    return ''.join(parts), spans


def port_tag_options(port_cfg: dict) -> tuple:
    """ (tx, rx) keyword dicts for Text.tag_config() from a port configuration (as the main monitor) """
    port_cfg = port_cfg or {}
    tx_fg = port_cfg.get('parm_mon_clr_tx', DEF_PORT_MON_TX_COL)
    bg = port_cfg.get('parm_mon_clr_bg', DEF_PORT_MON_BG_COL)
    rx_fg = port_cfg.get('parm_mon_clr_rx', DEF_PORT_MON_RX_COL)
    return (dict(foreground=tx_fg, background=bg, selectbackground=tx_fg, selectforeground=bg),
            dict(foreground=rx_fg, background=bg, selectbackground=rx_fg, selectforeground=bg))
