import datetime
import logging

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
}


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
