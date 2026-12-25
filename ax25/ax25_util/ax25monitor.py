from ax25.ax25_netrom.ax25NetRom import NetRom_decode_UI_mon, NetRom_decode_I_mon
from ax25.ax25_l2.ax25dec_enc import bytearray2hexstr
from ax25.ax25_l2.ax25_xid import describe_xid
from prp.prp_dec_fnc import decode_prp_metadata
import logging

from prp.prp_mon_decoder import render_prp_mon
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
# from ax25.ax25NetRom import NetRom_decode_I
from ax25aprs.aprs_dec import format_aprs_f_monitor
from cfg.constant import ENCODINGS, PARAM_MAX_MON_WIDTH
from fnc.mon_decode import payload_text, CTRL_RATIO


def _pacsat_of(ax25_frame_conf: dict, pacsat_fn) -> str:
    """ the PACSAT line (pb_monitor on), '' otherwise or on any error: the frame is shown as before. Handed in with
    the frame ('mon_pacsat', from the core), else pacsat_fn(conf) of the caller (core: pb_rx.monitor_text, it reads
    the FT config), else ''. This module loads nothing itself """
    if 'mon_pacsat' in ax25_frame_conf:
        return str(ax25_frame_conf.get('mon_pacsat') or '')
    if pacsat_fn is None:
        return ''
    try:
        return str(pacsat_fn(ax25_frame_conf) or '')
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('mon_pacsat',), f'PACSAT monitor text failed: {ex!r}')
        return ''


def frame_dist_fn(ax25_frame_conf: dict):
    """ distance lookup of the calls of a frame: the core puts USER_DB distances into the frame as 'mon_dist'
    {call: km} (streams, dual port); a call without an entry -> 0 (no distance shown). Tk-free, no data source """
    table = ax25_frame_conf.get('mon_dist') if isinstance(ax25_frame_conf, dict) else None
    if not isinstance(table, dict):
        table = {}

    def dist(call_str):
        try:
            return float(table.get(call_str, 0) or 0)
        except (TypeError, ValueError):
            return 0
    return dist


def eax_mon_view(ax25_frame_conf: dict):
    """
    (conf, marker) for the monitor. A frame whose source SSID has bit 0x40 cleared belongs to a
    modulo-128 connection of other stations (PE1CHL): its control field has two octets. The codec
    keeps the modulo-8 reading for L2 and adds the modulo-128 reading as conf['eax']; the monitor
    shows that one. Marker: ' [EAX]', ' [EAX?]' (I/S frame with the bit cleared whose bytes do not
    fit modulo 128), ' [DAMA]'. U frames keep one control octet at modulo 128 too: their modulo-8
    reading is right, they get ' [EAX]' without a second reading.
    """
    marker = ''
    if 'eax' in ax25_frame_conf:
        view = ax25_frame_conf.get('eax')
        if view:
            ax25_frame_conf = dict(ax25_frame_conf)
            ax25_frame_conf.update(
                ctl_mon_str=view.get('mon_str', ''),
                ctl_hex=view.get('ctl_hex', ''),
                ctl_nr=view.get('nr', -1),
                ctl_ns=view.get('ns', -1),
                ctl_pf=view.get('pf', False),
                pid_hex=view.get('pid_hex', '0x0'),
                pid_flag=view.get('pid_flag', ''),
                payload=view.get('payload', b''),
                payload_len=view.get('payload_len', 0),
                netrom_cfg=view.get('netrom_cfg', {}),
            )
            marker += ' [EAX]'
        elif ax25_frame_conf.get('ctl_type') in ('I', 'S'):
            marker += ' [EAX?]'
        else:
            marker += ' [EAX]'
    if ax25_frame_conf.get('dama'):
        marker += ' [DAMA]'
    return ax25_frame_conf, marker


def monitor_frame_inp(ax25_frame_conf: dict, mon_cfg: dict, dist_fn=None, pacsat_fn=None):
    """
    dist_fn(call) -> km (0: none), handed in by the core (its USER_DB distance); None: frame_dist_fn(frame).
    pacsat_fn(conf) -> PACSAT line, handed in by the core (pb_rx.monitor_text); None: 'mon_pacsat' of the frame.
    mon_cfg['own_loc']: the own locator (APRS distances), from the caller's config.
    mon_cfg     = {
        "port_name": '',
        "distance" : False,
        "aprs_dec" : False,
        "nr_dec"   : False,
        "hex_out"  : False,
        "decoding" : 'Auto',
    }
    """

    port_name    = mon_cfg.get('port_name', '')
    dec_distance = mon_cfg.get('distance' , True)
    dec_aprs     = mon_cfg.get('aprs_dec' , False)
    dec_nr       = mon_cfg.get('nr_dec'   , False)
    hex_out      = mon_cfg.get('hex_out'  , False)
    decoding     = mon_cfg.get('decoding' , 'Auto')

    # port_name   = port_cfg.get('parm_PortName', '')
    own_loc     = str(mon_cfg.get('own_loc', '') or '')

    if dist_fn is None:
        dist_fn = frame_dist_fn(ax25_frame_conf)
    ax25_frame_conf, eax_marker = eax_mon_view(ax25_frame_conf)
    hex_str     = ''
    aprs_data   = ''
    ctl_flag    = ax25_frame_conf.get('ctl_flag', '')
    ctl_cmd     = ax25_frame_conf.get('ctl_cmd', '')
    ctl_hex     = ax25_frame_conf.get('ctl_hex', '')
    ctl_mon_str = ax25_frame_conf.get('ctl_mon_str', '') + eax_marker
    pid_flag    = ax25_frame_conf.get('pid_flag', '')
    pid_hex     = ax25_frame_conf.get('pid_hex', '')
    from_call   = ax25_frame_conf.get('from_call_str', '')
    to_call     = ax25_frame_conf.get('to_call_str', '')
    rx_time     = ax25_frame_conf.get('rx_time')
    payload_len = ax25_frame_conf.get('payload_len', 0)
    payload     = ax25_frame_conf.get('payload', b'')
    netrom_cfg  = ax25_frame_conf.get('netrom_cfg', {})
    # Distance
    if dec_distance:
        from_call_d = round(dist_fn(from_call))
        if from_call_d > 0:
            from_call += f"({from_call_d} km)"
        to_call_d = round(dist_fn(to_call))
        if to_call_d > 0:
            to_call += f"({to_call_d} km)"

    via_calls = []
    for call_str, c_bit in ax25_frame_conf.get('via_calls_str_c_bit', []):
        if dec_distance:
            dist = round(dist_fn(call_str))
            dist = f"({dist} km)" if dist > 0 else ''
        else:
            dist = ''
        via_calls.append(call_str + '*' + dist) if c_bit else via_calls.append(call_str + dist)

    ############################
    out_str = f"{port_name} {rx_time.strftime('%H:%M:%S')}: {from_call} to {to_call}"
    out_str += ' via ' + ' '.join(via_calls) if via_calls else ''
    out_str += ' cmd' if ctl_cmd else ' rpt'
    # out_str += f' ({ax25_frame.ctl_byte.hex}) {ax25_frame.ctl_byte.mon_str}'
    out_str += f' {ctl_mon_str}'
    out_str += f'\n   ├─▶ ctl={ctl_hex} pid={pid_hex}({pid_flag})'\
        if int(pid_hex, 16) else ''
    out_str += ' len={}\n'.format(payload_len) if payload_len else '\n'

    # ==============================
    # PRP Erkennung & Metadaten
    # ==============================
    # prp_mon: an der Eingangsstelle zusammengesetzt (prp_mon_decoder), prp_dec = off/short/full
    prp_dec = mon_cfg.get('prp_dec', 'short')
    if ax25_frame_conf.get('prp_mon') is not None and prp_dec != 'off':
        prp_str, payload = render_prp_mon(ax25_frame_conf['prp_mon'], prp_dec, bool(hex_out), PARAM_MAX_MON_WIDTH)
        out_str += prp_str
        if not payload and not hex_out:
            return out_str
        prp_packets, rest_data = None, payload
    else:
        prp_packets, rest_data = decode_prp_metadata(payload)
    if prp_packets:
        n = 0
        for prp_meta in prp_packets:
            # >>> PRP-spezifische Zeile <<<
            n += 1
            if n < len(prp_packets) or hex_out or rest_data:
                out_str += f"   ├─▶ "
            else:
                out_str += f"   └─▶ "

            if prp_meta['is_batch']:
                out_str += f"[PRP-Batch] opt={prp_meta['opt_id']} tx={int(prp_meta['tx'])} len={prp_meta['payload_len']}"
            elif prp_meta['port_id'] is not None:
                out_str += f"[PRP-Monitor] port={prp_meta['port_id']} ({'TX' if prp_meta['tx'] else 'RX'}) len={prp_meta['payload_len']}"
            else:

                ctl_typ  = prp_meta['opt_typ']
                ctl_typ  = f"({ctl_typ})" if ctl_typ else ""
                out_str += f"[PRP-CTL]{ctl_typ} opt={prp_meta['opt_id']} tx={int(prp_meta['tx'])} len={prp_meta['payload_len']}"
            if prp_meta['compressed']:
                out_str += " (compressed)\n"
            else:
                out_str += "\n"

            # Optional: Hex nur vom PRP-Header zeigen (schöner)
            if hex_out:
                hex_str = bytearray2hexstr(payload)
                out_str += "┌──┴─▶ PRP HEX▽\n"
                while len(hex_str) > PARAM_MAX_MON_WIDTH:
                    out_str += f"├►{hex_str[:PARAM_MAX_MON_WIDTH]}\n"
                    hex_str = hex_str[PARAM_MAX_MON_WIDTH:]
                if hex_str:
                    if n < len(prp_packets) or rest_data or hex_out:
                        out_str += f"├►{hex_str}\n"
                        out_str +=  "└──┐\n"
                    else:
                        out_str += f"└►{hex_str}\n"

        if not out_str.endswith('\n'):
            out_str += '\n'
        if not rest_data and not hex_out:
            return out_str
        payload = rest_data

    # ==============================
    # Hex, hex
    # ==============================
    if hex_out:
        try:
            hex_str = bytearray2hexstr(ax25_frame_conf.get('ax25_raw', b''))
        except Exception as e:
            logger.error(f"ax25monitor.py> decoding to hex Error: {e}")

    if hex_str:
        out_str += "┌──┴─▶ HEX▽\n"
        while len(hex_str) > PARAM_MAX_MON_WIDTH:
            out_str += f"├►{str(hex_str[:PARAM_MAX_MON_WIDTH])}\n"
            hex_str  = hex_str[PARAM_MAX_MON_WIDTH:]

        if hex_str:
            if netrom_cfg or payload:
                out_str += f"├►{str(hex_str)}\n"
                out_str += "└──┐\n"
            else:
                out_str += f"└►{str(hex_str)}\n"

    # ==============================
    # NetROM, rom
    # ==============================
    if netrom_cfg and dec_nr:  # Net-Rom
        if ctl_flag == 'UI':
            data = NetRom_decode_UI_mon(netrom_cfg=netrom_cfg)
            out_str += data
            if not out_str.endswith('\n'):
                out_str += '\n'
            return out_str

        if ctl_flag == 'I' and pid_hex == '0xcf':
            data    = NetRom_decode_I_mon(netrom_cfg)
            out_str += data
            if not out_str.endswith('\n'):
                out_str += '\n'
            return out_str

    # ==============================
    # APRS, s
    # ==============================
    if ctl_flag == 'UI' and dec_aprs:
        aprs_data = format_aprs_f_monitor(ax25_frame_conf, own_locator=own_loc, dist_fn=dist_fn)

    # ==============================
    # Payload, load
    # ==============================
    if payload:
        if netrom_cfg:
            payload = f'NET/ROM: <BIN> {payload_len} Bytes'
            decoding = ''
        elif ax25_frame_conf.get('ctl_flag') == 'XID' and isinstance(payload, (bytes, bytearray)):
            # XID parameters readable (PLAN_PROTOKOLL P4), not as text/<BIN>
            payload = describe_xid(bytes(payload))
            decoding = ''
        elif pid_hex in ('0xbb', '0xbd') and _pacsat_of(ax25_frame_conf, pacsat_fn):
            # PACSAT broadcast (B-0558, ft_cfg.pb_monitor; '' falls through to the branches below)
            payload = _pacsat_of(ax25_frame_conf, pacsat_fn)
            decoding = ''
        elif pid_hex in ('0xcc', '0xcd') and isinstance(payload, (bytes, bytearray)):
            # IP / ARP (TNN IPROUTE)
            from core.routing.ip.ip_codec import describe, describe_arp
            payload = describe(bytes(payload)) if pid_hex == '0xcc' else describe_arp(bytes(payload))
            decoding = ''
        elif isinstance(payload, (bytes, bytearray)):
            # fall back chain instead of <BIN> on a decode error (user report 22.12.), fnc/mon_decode.py
            payload, decoding = payload_text(payload, decoding, mon_cfg.get('bin_ctrl_ratio', CTRL_RATIO))
        else:
            if decoding in ENCODINGS:
                try:
                    payload = payload.decode(decoding)
                except UnicodeDecodeError:
                    decoding = 'UnicodeDecodeError'
                    payload = f'<BIN> {payload_len} Bytes'
                except Exception as ex:
                    logger.warning(f"Decoding Error: {ex}")
                    logger.warning(f"       payload: {payload}")
                    decoding = 'DecodeError'
                    payload = f'<BIN> {payload_len} Bytes'
        out_str += f"┌──┴─▶ Payload▽ ({decoding})\n" if decoding else "┌──┴─▶ Payload▽\n"

        payload       = payload.replace('\r', '\n')
        payload_lines = payload.split('\n')
        while '' in payload_lines:
            payload_lines.remove('')
        l_i = len(payload_lines)
        for line in payload_lines:
            while len(line) > PARAM_MAX_MON_WIDTH:
                out_str += f"├►{str(line[:PARAM_MAX_MON_WIDTH])}\n"
                line = line[PARAM_MAX_MON_WIDTH:]
            l_i -= 1
            if line:
                if not l_i and not aprs_data:
                    out_str += f"└►{str(line)}\n"
                else:
                    out_str += f"├►{str(line)}\n"
        if aprs_data:
            out_str += "└──┐\n"

    if not out_str.endswith('\n'):
        out_str += '\n'
    if dec_aprs and aprs_data:
        out_str += aprs_data
        if not out_str.endswith('\n'):
            out_str += '\n'
    return out_str

def cli_monitor_frame_inp(ax25_frame_conf: dict, mon_cfg: dict, dist_fn=None, pacsat_fn=None):
    """
    dist_fn, pacsat_fn as monitor_frame_inp.
    mon_cfg     = {
        "port_name": '',
        "distance" : False,
        "decoding" : 'Auto',
    }
    """

    port_name    = mon_cfg.get('port_name', '')
    dec_distance = mon_cfg.get('distance' , True)

    decoding     = mon_cfg.get('decoding' , 'Auto')

    if dist_fn is None:
        dist_fn = frame_dist_fn(ax25_frame_conf)
    ax25_frame_conf, eax_marker = eax_mon_view(ax25_frame_conf)
    #ctl_flag    = ax25_frame_conf.get('ctl_flag', '')
    ctl_cmd     = ax25_frame_conf.get('ctl_cmd', '')
    ctl_hex     = ax25_frame_conf.get('ctl_hex', '')
    ctl_mon_str = ax25_frame_conf.get('ctl_mon_str', '') + eax_marker
    pid_flag    = ax25_frame_conf.get('pid_flag', '')
    pid_hex     = ax25_frame_conf.get('pid_hex', '')
    from_call   = ax25_frame_conf.get('from_call_str', '')
    to_call     = ax25_frame_conf.get('to_call_str', '')
    rx_time     = ax25_frame_conf.get('rx_time')
    payload_len = ax25_frame_conf.get('payload_len', 0)
    payload     = ax25_frame_conf.get('payload', b'')
    netrom_cfg  = ax25_frame_conf.get('netrom_cfg', {})
    # Distance
    if dec_distance:
        from_call_d = round(dist_fn(from_call))
        if from_call_d > 0:
            from_call += f"({from_call_d} km)"
        to_call_d = round(dist_fn(to_call))
        if to_call_d > 0:
            to_call += f"({to_call_d} km)"

    via_calls = []
    for call_str, c_bit in ax25_frame_conf.get('via_calls_str_c_bit', []):
        if dec_distance:
            dist = round(dist_fn(call_str))
            dist = f"({dist} km)" if dist > 0 else ''
        else:
            dist = ''
        via_calls.append(call_str + '*' + dist) if c_bit else via_calls.append(call_str + dist)

    ############################
    out_str = (f"{port_name} {rx_time.strftime('%H:%M:%S')}:\n"
               f"{from_call} > {to_call}")
    out_str += ' via ' + ' '.join(via_calls) if via_calls else ''
    out_str += ' cmd' if ctl_cmd else ' rpt'
    # out_str += f' ({ax25_frame.ctl_byte.hex}) {ax25_frame.ctl_byte.mon_str}'
    out_str += f' {ctl_mon_str}'
    out_str += f'\n   ├─▶ ctl={ctl_hex} pid={pid_hex}({pid_flag})'\
        if int(pid_hex, 16) else ''
    out_str += ' len={}\n'.format(payload_len) if payload_len else '\n'

    # ==============================
    # PRP Erkennung & Metadaten
    # ==============================
    prp_dec = mon_cfg.get('prp_dec', 'short')
    if ax25_frame_conf.get('prp_mon') is not None and prp_dec != 'off':
        prp_str, payload = render_prp_mon(ax25_frame_conf['prp_mon'], prp_dec, False, PARAM_MAX_MON_WIDTH)
        out_str += prp_str
        if not payload:
            return out_str
        prp_packets, rest_data = None, payload
    else:
        prp_packets, rest_data = decode_prp_metadata(payload)
    if prp_packets:
        n = 0
        for prp_meta in prp_packets:
            # >>> PRP-spezifische Zeile <<<
            n += 1
            if n < len(prp_packets) or rest_data:
                out_str += f"   ├─▶ "
            else:
                out_str += f"   └─▶ "

            if prp_meta['is_batch']:
                out_str += f"[PRP-Batch] opt={prp_meta['opt_id']} tx={int(prp_meta['tx'])} len={prp_meta['payload_len']}"
            elif prp_meta['port_id'] is not None:
                out_str += f"[PRP-Monitor] port={prp_meta['port_id']} ({'TX' if prp_meta['tx'] else 'RX'}) len={prp_meta['payload_len']}"
            else:

                ctl_typ  = prp_meta['opt_typ']
                ctl_typ  = f"({ctl_typ})" if ctl_typ else ""
                out_str += f"[PRP-CTL]{ctl_typ} opt={prp_meta['opt_id']} tx={int(prp_meta['tx'])} len={prp_meta['payload_len']}"
            if prp_meta['compressed']:
                out_str += " (compressed)\n"
            else:
                out_str += "\n"



        if not out_str.endswith('\n'):
            out_str += '\n'
        if not rest_data:
            return out_str
        payload = rest_data


    # ==============================
    # Payload, load
    # ==============================
    if payload:
        if netrom_cfg:
            payload = f'NET/ROM: <BIN> {payload_len} Bytes'
            decoding = ''
        elif ax25_frame_conf.get('ctl_flag') == 'XID' and isinstance(payload, (bytes, bytearray)):
            # XID parameters readable (PLAN_PROTOKOLL P4), not as text/<BIN>
            payload = describe_xid(bytes(payload))
            decoding = ''
        elif pid_hex in ('0xbb', '0xbd') and _pacsat_of(ax25_frame_conf, pacsat_fn):
            # PACSAT broadcast (B-0558, ft_cfg.pb_monitor; '' falls through to the branches below)
            payload = _pacsat_of(ax25_frame_conf, pacsat_fn)
            decoding = ''
        elif pid_hex in ('0xcc', '0xcd') and isinstance(payload, (bytes, bytearray)):
            # IP / ARP (TNN IPROUTE)
            from core.routing.ip.ip_codec import describe, describe_arp
            payload = describe(bytes(payload)) if pid_hex == '0xcc' else describe_arp(bytes(payload))
            decoding = ''
        elif isinstance(payload, (bytes, bytearray)):
            # fall back chain instead of <BIN> on a decode error (user report 22.12.), fnc/mon_decode.py
            payload, decoding = payload_text(payload, decoding, mon_cfg.get('bin_ctrl_ratio', CTRL_RATIO))
        else:
            if decoding in ENCODINGS:
                try:
                    payload = payload.decode(decoding)
                except UnicodeDecodeError:
                    decoding = 'UnicodeDecodeError'
                    payload = f'<BIN> {payload_len} Bytes'
                except Exception as ex:
                    logger.warning(f"Decoding Error: {ex}")
                    logger.warning(f"       payload: {payload}")
                    decoding = 'DecodeError'
                    payload = f'<BIN> {payload_len} Bytes'
        out_str += f"┌──┴─▶ Payload▽ ({decoding})\n" if decoding else "┌──┴─▶ Payload▽\n"

        payload       = payload.replace('\r', '\n')
        payload_lines = payload.split('\n')
        while '' in payload_lines:
            payload_lines.remove('')
        l_i = len(payload_lines)
        for line in payload_lines:
            while len(line) > PARAM_MAX_MON_WIDTH:
                out_str += f"├►{str(line[:PARAM_MAX_MON_WIDTH])}\n"
                line = line[PARAM_MAX_MON_WIDTH:]
            l_i -= 1
            if line:
                if not l_i:
                    out_str += f"└►{str(line)}\n"
                else:
                    out_str += f"├►{str(line)}\n"

    if not out_str.endswith('\n'):
        out_str += '\n'

    return out_str


