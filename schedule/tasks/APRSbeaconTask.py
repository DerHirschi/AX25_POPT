import logging

from cfg.constant import CLI_TYP_SYSOP
from cfg.log_helpers import log_throttled
from ax25aprs.aprs_checks import beacon_text_one_line
from ax25aprs.aprs_constant import APRS_SW_ID, APRS_POS_BEACON_COMMENT_MAX
from cfg.popt_config import POPT_CFG
from cli.StringVARS import replace_StringVARS
from cfg.logger_config import logger
from fnc.loc_fnc import decimal_degrees_to_aprs, locator_to_coordinates


def beacon_position(ais_cfg: dict):
    """ (lat, lon) of the own beacon: ais_lat/ais_lon; at 0/0 (not set) the middle of the locator (APRS locator,
    else the own locator of the station settings, R69 L5, as the APRS wizard does). (None, None): no position """
    try:
        lat, lon = float(ais_cfg.get('ais_lat', 0.0) or 0.0), float(ais_cfg.get('ais_lon', 0.0) or 0.0)
    except (TypeError, ValueError):
        lat, lon = 0.0, 0.0
    if lat or lon:
        return lat, lon
    for loc in (ais_cfg.get('ais_loc', ''), POPT_CFG.get_guiCFG_locator()):
        loc = str(loc or '').strip()
        if not loc:
            continue
        try:
            lat, lon = locator_to_coordinates(loc)
        except Exception:       # noqa: BLE001 - not a locator: try the next one
            continue
        if lat or lon:
            return float(lat), float(lon)
    return None, None


class APRSbeaconTask:
    def __init__(self, porthandler, beacon_conf: dict):
        """
        :param beacon_conf:

        task_typ            = 'APRS-BEACON',
        be_scheduler_cfg    = dict(getNew_schedule_config()),
        be_text             = '',
        be_symbol           = '',
        be_from             = 'NOCALL',
        be_via              = '',
        be_wide             = 0,
        be_ports            = [],
        be_enabled          = True,
        """
        self._conf = beacon_conf
        self._port_handler = porthandler
        self._text = ''

    def _send_APRS_beacon(self):
        """
        ui_conf = {
            'max_conn': 0,
            'port_id': 0,
            'own_call': 'MDBLA1',
            'dest_call': 'MDBLA2',
            'via_calls': ['MDBLA5', 'MDBLA8'],
            'text': b'TEST',
            'cmd_poll': (False, False),
            'pid': 0xF0
        }
        """
        self._text = self._conf.get('be_text', '')
        self._text = replace_StringVARS(self._text,
                                        port_handler=self._port_handler,
                                        )
        self._text = beacon_text_one_line(self._text)[:APRS_POS_BEACON_COMMENT_MAX]     # N162 (5)
        # T1: never write the replaced text back - self._conf is the scheduler's long-lived copy,
        # the $Var placeholders ($time, sensor values ...) must stay for the next send
        beacon_cfg = dict(self._conf)
        beacon_cfg['be_text'] = str(self._text)
        self._text = self._build_aprs_beacon(beacon_cfg)
        if not self._text:
            return
        via_str  = self._conf.get('be_via', '')
        wide     = self._conf.get('be_wide', 0)
        via_list = via_str.split(' ')
        while '' in via_list:
            via_list.remove('')
        if wide:
            via_list.append(f"WIDE{wide}-{wide}")
        for port in self._conf.get('be_ports', []):
            ais = self._port_handler.get_aprs_ais()
            aprs_pack = {
                'port_id': port,
                'from': self._conf.get('be_from', 'NOCALL'),
                'to': APRS_SW_ID,
                'path': via_list,
                'raw_message_text': self._text,
            }
            if hasattr(ais, 'send_it'):
                ais.send_it(aprs_pack)
                if hasattr(ais, 'count_stat'):
                    ais.count_stat('bcn:tx')    # statistics only, one per port


    def send_it(self):
        self._send_APRS_beacon()

    @staticmethod
    def _build_aprs_beacon(aprs_beacon_cfg: dict):
        ais_cfg = POPT_CFG.get_CFG_aprs_ais()
        """ 
        aprs_beacon_cfg = dict(
            be_from='NOCALL',
            be_via='',
            be_wide=0,
            be_symbol      = ("\\", '-'),
            be_text    = ''
        )
        """
        from_call        = aprs_beacon_cfg.get('be_from', 'NOCALL')
        stat_cfg         = POPT_CFG.get_stat_CFG_fm_call(from_call)
        if stat_cfg.get('stat_parm_cli', '') == CLI_TYP_SYSOP:
            msg_typ = '='
        else:
            msg_typ = '!'

        msg_text         = aprs_beacon_cfg.get('be_text', '')
        lat, lon         = beacon_position(ais_cfg)
        if lat is None:
            # R69 L5: never a beacon at 0 N 0 E (an APRS position nobody set)
            log_throttled(logger, logging.WARNING, ('aprs_beacon_no_pos', str(from_call)[:12]),
                          f"APRS beacon {from_call}: no position (APRS settings: locator or lat/lon), not sent")
            return ''
        if not aprs_beacon_cfg.get('be_symbol', '\\0'):
            return ''
        symbol1, symbol2 = aprs_beacon_cfg.get('be_symbol', '\\0')
        try:
            coordinate = decimal_degrees_to_aprs(lat, lon)
        except Exception as ex:
            logger.error(ex)
            return ''
        return f'{msg_typ}{coordinate[0]}{symbol1}{coordinate[1]}{symbol2}{msg_text[:APRS_POS_BEACON_COMMENT_MAX]}'

