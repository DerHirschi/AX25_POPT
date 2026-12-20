import aprslib
from UserDB.UserDBmain import USER_DB
from ax25aprs.aprs_constant import APRS_CQ_ADDRESSES, APRS_SW_ID_TAP, APRS_FALLBACK_FORMATS
from ax25aprs import aprs_is_override


def parse_aprs_with_fallback(packet):
    """ For RF frames: aprslib.parse(); if aprslib does not know the format, try the PoPT parser
    (aprs_is_override.parse, already used for the APRS-IS stream) and accept only
    APRS_FALLBACK_FORMATS (e.g. '<IGATE,' status).
    Such packets are marked 'popt_fallback' (receive/display only, never digi/IGate).
    Raises the aprslib exception otherwise, like aprslib.parse(). """
    try:
        return aprslib.parse(packet)
    except aprslib.UnknownFormat:
        try:
            pack = aprs_is_override.parse(packet)
        except (aprslib.UnknownFormat, aprslib.ParseError):
            pack = {}
        if pack.get('format', '') not in APRS_FALLBACK_FORMATS:
            raise
    if isinstance(packet, bytes):
        packet = aprs_is_override._unicode_packet(packet)
    pack['raw'] = packet.rstrip("\r\n")     # the fallback keeps only the body in 'raw'
    pack['popt_fallback'] = True
    return pack
from fnc.loc_fnc import coordinates_to_locator, locator_distance


def parse_aprs_fm_ax25frame(ax25frame_conf: dict, on_error=None):
    """ on_error(raw, error_text): told about frames the parser drops (monitor statistics, G5) """
    aprs_msg_input = f"{ax25frame_conf.get('from_call_str', '')}>{ax25frame_conf.get('to_call_str', '')}"
    for call_str, c_bit in ax25frame_conf.get('via_calls_str_c_bit', []):
        aprs_msg_input += f",{call_str}"
        if c_bit:
            aprs_msg_input += "*"
    # print(aprs_msg_input)
    try:
        aprs_msg_input += f":{ax25frame_conf.get('payload', b'').decode('UTF-8')}"  # FIXME UTF-8 ??
    except UnicodeDecodeError as ex:
        # print(f"APRS Data decoding error: {ax25frame.data}")
        _tell(on_error, aprs_msg_input + ':' + ax25frame_conf.get('payload', b'').decode('UTF-8', 'replace'), ex)
        return {}
    try:
        return parse_aprs_with_fallback(aprs_msg_input)
    except aprslib.UnknownFormat as ex:
        _tell(on_error, aprs_msg_input, ex)
        return {}
    except aprslib.ParseError as ex:
        _tell(on_error, aprs_msg_input, ex)
        return {}


def _tell(on_error, raw, error):
    if on_error is None:
        return
    try:
        on_error(raw, f'{type(error).__name__}: {error}')
    except Exception:   # noqa: BLE001 - statistics must not disturb the RX path
        pass


def parse_aprs_fm_aprsframe(aprs_frame):
    try:
        return aprslib.parse(aprs_frame)
    except aprslib.UnknownFormat:
        return {}
    except aprslib.ParseError as e:
        # print(e)
        # print(aprs_msg_input)
        return {}


def format_aprs_f_aprs_mon(aprs_frame, own_locator):
    # aprs_frame = "12:12:21", aprs_frame
    ret = f"{aprs_frame['rx_time'].strftime('%d.%m.%y %H:%M:%S')}: {aprs_frame['from']} to {aprs_frame['to']}"
    if aprs_frame['path']:
        ret += " via " + ' '.join(aprs_frame['path'])
    ret += ":\n"

    msg = format_aprs_f_monitor(aprs_pack=aprs_frame, own_locator=own_locator)

    return ret + msg + '\n'


def format_aprs_f_monitor(ax25frame_conf=None, own_locator='', aprs_pack=None):
    if ax25frame_conf:
        if ax25frame_conf.get('ctl_flag', '') != 'UI':
            return ''
        aprs_msg = parse_aprs_fm_ax25frame(ax25frame_conf)
    elif aprs_pack:
        aprs_msg = aprs_pack
    else:
        return ''
    if not aprs_msg:
        return ''
    symbol = '  '
    ret, dist = format_aprs_msg(aprs_msg, own_locator, aprs_msg)
    if 'subpacket' in aprs_msg.keys():
        ret += '├►SUBPACKET    :\n' + format_aprs_msg(aprs_msg['subpacket'], own_locator, aprs_msg)[0]
    if 'weather' in aprs_msg.keys():
        ret += '├►WEATHER ☀☁   :\n' + format_aprs_msg(aprs_msg['weather'], own_locator, aprs_msg)[0]
        symbol = '☀☁'
    if 'format' in aprs_msg.keys():
        if 'message' == aprs_msg['format']:
            # symbol = '✉  '
            symbol = ' ＠'
        if 'telemetry-message' == aprs_msg['format']:
            # symbol = ' ℡'
            symbol = ' ☍'
        if 'telemetry' == aprs_msg['format']:
            symbol = ' ☍'
        if 'beacon' == aprs_msg['format']:
            symbol = ' ▣'
        if 'wx' == aprs_msg['format']:
            symbol = '☀☁'
        if 'object' == aprs_msg['format']:
            symbol = ' ✚'
        if 'status' == aprs_msg['format']:
            symbol = ' ۩'

    if ret:

        if 'text' in aprs_msg.keys():
            if aprs_msg['text']:
                if aprs_msg['text'].startswith('\n'):
                    ret += f"└┬►TEXT\n ▽{aprs_msg['text']}\n"
                else:
                    ret += f"└┬►TEXT\n ▽\n{aprs_msg['text']}\n"
            else:
                ret += f"└─►TEXT        : n/a\n"
        elif 'comment' in aprs_msg.keys():
            if aprs_msg['comment']:
                if aprs_msg['comment'][0] == '\n':
                    ret += f"└┬►COMMENT\n ▽{aprs_msg['comment']}\n"
                else:
                    ret += f"└┬►COMMENT\n ▽\n{aprs_msg['comment']}\n"
            else:
                ret += f"└─►COMMENT     : n/a\n"
        elif 'status' in aprs_msg.keys():
            ret += f"└►STATUS       : {aprs_msg['status']}\n"

        ret = ret.replace('\r', '\n')
        if len(ret) > 1:
            if ret[-2:] == '\n\n':
                ret = ret[:-1]

        last_via = ''
        for el in aprs_msg['path']:
            if '*' in el:
                via_dis = USER_DB.get_distance(el[:-1])
                if via_dis:
                    last_via += f"{el[:-1]}({via_dis} km)"
                else:
                    last_via += f"{el[:-1]} "

        via_str = ''
        if last_via:
            via_str = f" via {last_via}"
        if dist:
            dist = f" ({dist} km)"
        else:
            dist = ''
        ret = f"┌──┴─▶ APRS▽ {symbol}: {aprs_msg['from']}{dist}{via_str}\n" + ret
    # print(ret)
    return ret


def format_aprs_msg(aprs_frame: aprslib.parse, own_locator, full_aprs_frame: aprslib.parse):
    ret = ''
    dist = ''
    typ = ''
    loc = ''
    for k in aprs_frame:
        if aprs_frame[k]:
            # if k not in ['from', 'to',  'symbol_table', 'symbol', 'subpacket', 'weather']:
            if k not in ['from', 'to', 'raw', 'symbol_table', 'symbol', 'subpacket', 'weather']:
                if k == 'via':
                    if aprs_frame[k]:
                        ret += f"├►{k.upper().ljust(13)}: {aprs_frame[k]}\n"
                elif k == 'path':
                    ret += f"├►{'PATH'.ljust(13)}: {' '.join(aprs_frame[k])}\n"
                elif k == 'messagecapable':
                    ret += f"├►{'M-CAPABLE'.ljust(13)}: {aprs_frame[k]}\n"
                elif k == 'gpsfixstatus':
                    ret += f"├►{'GPS-FIX'.ljust(13)}: {aprs_frame[k]}\n"
                    """
                    if k in ['text', 'comment']:
                        if aprs_frame[k][0] == '\n':
                            ret += f"└┬►{k.upper()}\n ▽{aprs_frame[k]}\n"
                        else:
                            ret += f"└┬►{k.upper()}\n ▽\n{aprs_frame[k]}\n"
                    else:
                    """

                elif k == 'telemetry':
                    typ = "APRS-TELEMETRIE"
                    ret += f"├►{k.upper().ljust(13)}:\n"
                    for tele_k in aprs_frame[k].keys():
                        ret += f"├►{k.upper().ljust(13)}-{tele_k.ljust(4)}: {aprs_frame[k][tele_k]}\n"
                elif k == 'longitude':
                    ret += f"├►{k.upper().ljust(13)}: {aprs_frame[k]}\n"
                    loc = coordinates_to_locator(latitude=aprs_frame['latitude'],
                                                 longitude=aprs_frame['longitude'])
                    ret += f"├►LOCATOR      : {loc}\n"

                    if own_locator and loc:
                        dist = locator_distance(own_locator, loc)
                        ret += f"├►DISTANCE     : {dist} km\n"
                    # if db_ent:
                    #     db_ent.Distance = dist
                elif k in ['tPARM', 'tUNIT', 'tEQNS']:
                    typ = "APRS-TELEMETRIE"
                    ret += f"└┬►{k.upper().ljust(13)}\n"
                    for ind in range(len(aprs_frame[k])):
                        el = aprs_frame[k][ind]
                        if ind + 1 < len(aprs_frame[k]):
                            ret += f" ├► {el}\n"
                        else:
                            ret += f" └► {el}\n"
                elif k in ['text', 'comment', 'status']:
                    pass
                else:
                    ret += f"├►{k.upper().ljust(13)}: {aprs_frame[k]}\n"
        if k in ['weather', 'wx']:
            typ = 'APRS-WX'

    if loc:
        db_ent = USER_DB.get_entry(full_aprs_frame.get('from', ''), add_new=False)
        if db_ent:
            db_ent.LOC = loc
            db_ent.Lat = aprs_frame['latitude']
            db_ent.Lon = aprs_frame['longitude']
            if type(dist) is float:
                db_ent.Distance = float(dist)
            if not db_ent.TYP and typ:
                db_ent.TYP = typ

    return ret, dist


def extract_ack(text):
    start_index = text.find('{')  # Finde den Index der ersten öffnenden Klammer
    end_index = text.find('}')    # Finde den Index der ersten schließenden Klammer

    if start_index == -1 or end_index == -1:  # Überprüfe, ob beide Klammern im String vorhanden sind
        return text, None

    value = text[start_index + 1:end_index]  # Extrahiere den Wert zwischen den Klammern
    if start_index > 0:  # Überprüfe, ob es Text vor der öffnenden Klammer gibt
        text_before = text[:start_index]  # Extrahiere den Text vor der öffnenden Klammer
        return text_before, value

    return '', value


def get_last_digi_fm_path(pack: dict):
    path = pack.get('path', [])
    res = ''
    for call in path:
        if call[-1] == '*':
            res = call[:-1]
    return res

def is_cq_call(aprs_call: str):
    for cq_call in APRS_CQ_ADDRESSES:
        if aprs_call.startswith(cq_call):
            return True
    return False

def get_aprs_software(to_call: str):
    if not to_call:
        return 'Unknown'

    # Prefix bestimmen (z. B. APDW19 -> APDW)
    for length in (6, 5, 4, 3):
        prefix = to_call[:length]
        if prefix in APRS_SW_ID_TAP:
            return APRS_SW_ID_TAP[prefix]

    return APRS_SW_ID_TAP.get('APRS', 'Unknown')