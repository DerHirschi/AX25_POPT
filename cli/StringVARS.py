import datetime
import logging
import re

from cfg.constant import VER
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.one_wire_fnc import get_1wire_value
from automation.sensors import replace_vars, sensor_lookup
from fnc.str_fnc import get_timedelta_CLIstr, str_to_datetime

"""
    $ver = PoPT 2.xxx.x                         - Bake
    $time = 20:39:00                            - Bake
    $date = 03.03.2024                          - Bake
    $uptime = Zeit seit Programmstart           - Bake
    $channel = Kanal NR
    $portNr = Port NR                           - Bake
    $destName = Name der Gegenstation wenn bekannte, ansonsten Call der Gegenstation
    $destCall = Call der Gegenstation
    $ownCall = Eigener Call
    $lastConnDate = Letzter Connect Datum
    $lastConnTime = Letzter Connect Zeit
    $distance = Distanz zur Gegenstation
    $connNr = Connect Nr
    $parmMaxFrame = Max Frame Einstellungen     - Bake
    $parmPacLen = Pakete Länge Einstellungen    - Bake
    $fwdPartner = Pakete Länge Einstellungen    - Bake
    $shout = die neuesten 3 Gästebuch-Einträge (leer, wenn aus oder leer; BBS-276)
    
    - Raspberry 1Wire Sensoren                  - Bake
"""


def get_channel_id(port=None,
                   port_handler=None,
                   connection=None,
                   user_db=None):
    if not connection:
        return ''
    return str(connection.ch_index)


def get_port_id(port=None,
                port_handler=None,
                connection=None,
                user_db=None):
    if not port:
        return ''
    return str(port.port_id)


def get_ver(port=None,
            port_handler=None,
            connection=None,
            user_db=None):
    return f'PoPT {VER}'


def get_time_str(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    return str(datetime.datetime.now().strftime('%H:%M:%S'))


def get_uptime_str(port=None,
                   port_handler=None,
                   connection=None,
                   user_db=None):
    if not port_handler:
        return '---'
    start_time = port_handler.get_stat_timer()
    return get_timedelta_CLIstr(start_time, r_just=False)


def get_date_str(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    return str(datetime.datetime.now().strftime('%d.%m.%Y'))


def get_destName(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    if not connection or not user_db:
        return ''
    destCall = connection.to_call_str
    if not destCall:
        return ''
    db_entry = user_db.get_entry(destCall)
    if not db_entry:
        return str(destCall)
    if not db_entry.Name:
        return str(destCall)
    return str(db_entry.Name)


def get_destCall(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    if not connection or not user_db:
        return ''
    destCall = connection.to_call_str
    if not destCall:
        return ''
    return str(destCall)


def get_ownCall(port=None,
                port_handler=None,
                connection=None,
                user_db=None):
    if not connection or not user_db:
        return ''
    ownCall = connection.my_call_str
    if not ownCall:
        return ''
    return str(ownCall)


def get_distance(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    if not connection or not user_db:
        return '-'
    destCall = connection.to_call_str
    if not destCall:
        return '-'
    dist = user_db.get_distance(destCall)
    if not dist:
        return '-'
    return str(dist)


def get_connNr(port=None,
               port_handler=None,
               connection=None,
               user_db=None):
    if not connection or not user_db:
        return '0'
    destCall = connection.to_call_str
    if not destCall:
        return '0'
    db_entry = user_db.get_entry(destCall)
    if not db_entry:
        return '0'
    return str(db_entry.Connects)


def get_MaxFrame(port=None,
                 port_handler=None,
                 connection=None,
                 user_db=None):
    if hasattr(connection, 'parm_MaxFrame') and hasattr(connection, 'parm_MaxFrameAuto'):
        return f"{connection.parm_MaxFrame}" + ("-Auto" if connection.parm_MaxFrameAuto else "")
    if hasattr(port, 'port_get_port_cfg'):
        return f"{port.port_get_port_cfg().get('parm_MaxFrame', 1)}" + ("-Auto" if port.port_get_port_cfg().get('parm_MaxFrameAuto', True) else "")
    return '-'


def get_PacLen(port=None,
               port_handler=None,
               connection=None,
               user_db=None):
    if hasattr(connection, 'parm_PacLen'):
        return str(connection.parm_PacLen)
    if hasattr(port, 'port_get_port_cfg'):
        return str(port.port_get_port_cfg().get('parm_PacLen', 0))
    return '-'


def get_lastConnDate(port=None,
                     port_handler=None,
                     connection=None,
                     user_db=None):
    if not connection:
        return '--/--'
    if not getattr(connection, 'last_connect', None):     # a beacon has no connection (SECURITY>CLI-19 NIT 4)
        return '--/--'
    #if type(connection.last_connect) == str:
    #    return connection.last_connect
    try:
        dt_time = str_to_datetime(connection.last_connect).strftime('%d.%m.%Y')
        return str(dt_time)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('stringvars_last_conn', type(ex).__name__),
                      f'StringVARS last connect: {type(ex).__name__}')
        return '--:--'


def get_lastConnTime(port=None,
                     port_handler=None,
                     connection=None,
                     user_db=None):
    if not connection:
        return '--:--'
    if not getattr(connection, 'last_connect', None):
        return '--:--'
    #if type(connection.last_connect) == str:
    #    return connection.last_connect
    try:
        dt_time = str_to_datetime(connection.last_connect).strftime('%H:%M:%S')
        return str(dt_time)
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('stringvars_last_conn', type(ex).__name__),
                      f'StringVARS last connect: {type(ex).__name__}')
        return '--:--'

def get_fwdPartner(port=None,
                     port_handler=None,
                     connection=None,
                     user_db=None):
    ret = ''
    fwd_cfg = POPT_CFG.get_BBS_cfg().get('fwd_bbs_cfg', {})
    for bbs_call, bbs_cfg in fwd_cfg.items():
        ret += f"{bbs_call}.{bbs_cfg.get('regio', '')}\n"
    return ret

SHOUT_N = 3
SHOUT_WIDTH = 79
SHOUT_INDENT = '  | '       # SECURITY>BBS-142: a follow-on line never starts with free text (fwd_connect)
# a line of a text may reach a BBS / FBB / TNN peer or a mail (bbs_main auto mail): no line of an entry may start
# (also after blanks) like a command or control line of the other side - '#' (comment / PoPT CLI), '/' (/EX, /ACK),
# '*' (*** reconnected, *** done), '[' (SID), '>' and '<' (FBB F> and prompts), '!' and ';' (TNN, FBB comment), '$'
_SHOUT_RISKY = ('#', '/', '*', '[', '>', '<', '!', ';', '$', '.', '-')


def _shout_safe(line: str) -> str:
    return '_' + line if line.lstrip().startswith(_SHOUT_RISKY) else line


def shout_lines(rows) -> list:
    """ KOORDINATION>BBS-276: one entry 'dd.mm. hh:mm CALL: text', wrapped to 79 (follow-on lines indented); the
        text from other stations is cleaned like at SHOUT (no control characters), its '$' is never replaced again
        (replace_vars: one pass) and no line starts like a command line of the other side: the first one starts
        with the date, each follow-on line with SHOUT_INDENT (SECURITY>BBS-142: no free text at a line start -
        ax25_l3/fwd_connect reads answers like 'reconnected to X' or 'disconnected' without a sign before them) """
    import re
    import textwrap
    from cli.cli_commands.cli_cmd_guestbook import clean_text
    out = []
    for row in rows or ():
        try:
            _entry_id, ts, call, text = row
        except (TypeError, ValueError):
            continue
        if isinstance(ts, datetime.datetime):
            when = ts.strftime('%d.%m. %H:%M')
        else:
            try:
                when = datetime.datetime.strptime(str(ts or '')[:19], '%Y-%m-%d %H:%M:%S').strftime('%d.%m. %H:%M')
            except ValueError:
                when = '--.--. --:--'
        call = ''.join(ch for ch in clean_text(call).upper() if ch.isalnum() or ch == '-')[:9]
        # SECURITY>BBS-142 KANN: '***' (TNN / FlexNet answers, '*** reconnected') only as '**' in the output, the
        # entry in the database stays as it is
        text = re.sub(r'\*{3,}', '**', clean_text(text))
        lines = textwrap.wrap(f'{when} {call}: {text}', SHOUT_WIDTH,
                              subsequent_indent=SHOUT_INDENT, break_on_hyphens=False) or ['']
        out += [_shout_safe(line) for line in lines]
    return out


def get_shout(port=None,
              port_handler=None,
              connection=None,
              user_db=None):
    """ $shout: the newest 3 guestbook entries; '' while the guestbook is off, without a database and on a database
        error (fail closed, no error text in a C-text); empty: a short hint for the user of the connection """
    try:
        from cli.cli_commands.cli_cmd_guestbook import guestbook_cfg
        if not guestbook_cfg()['on']:
            return ''
        get = getattr(port_handler, 'get_database', None)
        db = get() if callable(get) else None
        if db is None or not callable(getattr(db, 'gb_list', None)):
            return ''
        rows = list(db.gb_list(SHOUT_N) or [])[:SHOUT_N]
    except Exception as ex:
        log_throttled(logger, logging.ERROR, ('stringvars_shout', type(ex).__name__),
                      f'StringVARS $shout: {type(ex).__name__}')
        return ''
    if not rows:
        return _shout_empty(connection)
    return '\n'.join(shout_lines(rows))


def _shout_empty(connection) -> str:
    """ BBS-566: the guestbook is on and empty - a short hint in the language of the connection's user; without a
        connection (a beacon) nothing """
    if connection is None:
        return ''
    from fnc.str_fnc import get_strTab
    lang = getattr(getattr(connection, 'user_db_ent', None), 'Language', None)
    lang = lang if isinstance(lang, int) and not isinstance(lang, bool) and 0 <= lang < 11 else 1
    return get_strTab('bbs_gb_shout_empty', lang)


STRING_VARS = {
    '$ver': get_ver,
    '$time': get_time_str,
    '$uptime': get_uptime_str,
    '$date': get_date_str,
    '$channel': get_channel_id,
    '$portNr': get_port_id,
    '$destName': get_destName,
    '$destCall': get_destCall,
    '$ownCall': get_ownCall,
    '$lastConnDate': get_lastConnDate,
    '$lastConnTime': get_lastConnTime,
    '$distance': get_distance,
    '$connNr': get_connNr,
    '$parmMaxFrame': get_MaxFrame,
    '$parmPacLen': get_PacLen,
    '$fwdPartner': get_fwdPartner,
    '$shout': get_shout,
}


# R83-1 C11 (KOORDINATION>CORE-354): a Telnet link has no MaxFrame - the C-text / info said 'Max-Frame: -'. On a
# Telnet port (or where no value is known) the label with its variable goes, with the ' - ' before it; AX.25 keeps it
# KOORDINATION>CORE-357: the C-text is the sysop's - a usual label in any spelling goes too (Max-Frame, MaxFrame,
# Max Frame, Frames, upper/lower case, with or without ':'); in any other text the variable itself becomes
# NO_MAXFRAME_TEXT, never '-'
_MAXFRAME_LABEL = re.compile(r'[ \t]*-?[ \t]*(?:max[ \t_-]?frames?|frames?)[ \t]*[:=]?[ \t]*'
                             r'\$parmMaxFrame(?![A-Za-z0-9_])', re.IGNORECASE)
_MAXFRAME_VAR = re.compile(r'\$parmMaxFrame(?![A-Za-z0-9_])')
NO_MAXFRAME_PORTS = ('TELNET',)
NO_MAXFRAME_TEXT = 'n/a'


def _no_maxframe(port, connection) -> bool:
    if str(getattr(port, 'port_kind', '') or '').upper() in NO_MAXFRAME_PORTS:
        return True
    try:
        return get_MaxFrame(port=port, connection=connection) == '-'
    except Exception as ex:     # noqa: BLE001  a text variable never breaks the text: the label stays
        log_throttled(logger, logging.WARNING, ('stringvars_maxframe',), f'StringVARS: MaxFrame: {ex!r}')
        return False


def replace_StringVARS(input_string: str,
                       port=None,
                       port_handler=None,
                       connection=None,
                       user_db=None,
                       ):
    if not '$' in input_string:
        return input_string
    if connection:
        port = connection.own_port
    if port and not port_handler:
        port_handler = port.popt_handler
    if port_handler and not user_db:
        user_db = port_handler.get_userDB()
    if '$parmMaxFrame' in input_string and _no_maxframe(port, connection):
        input_string = _MAXFRAME_VAR.sub(NO_MAXFRAME_TEXT, _MAXFRAME_LABEL.sub('', input_string))

    # ONE pass over the text (review R19 S-A2): whole variable names only, so '$gpio1' does not eat
    # '$gpio17', '$1wire-1' not '$1wire-10' and '$load' not '$loadavg'; a value is not scanned again.
    sensors = sensor_lookup()
    wire_cfg = POPT_CFG.get_1wire_sensor_cfg()

    def _lookup(name):
        key = '$' + name
        fnc = STRING_VARS.get(key)
        if callable(fnc):
            return str(fnc(port=port, port_handler=port_handler, connection=connection, user_db=user_db))
        val = sensors(name)                 # sensor store (DEV-Automation S3)
        if val is not None:
            return val
        if key in wire_cfg:                 # 1-Wire before the first reading of the sensor thread
            val = get_1wire_value(key)
            return 'n/a' if val is None else val
        return None
    input_string = replace_vars(input_string, _lookup)
    return input_string
