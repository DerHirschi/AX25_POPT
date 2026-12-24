import re
from datetime import datetime, timedelta

from ax25aprs.aprs_dec import parse_aprs_fm_aprsframe
from cfg.logger_config import logger

# Common station bugs: humidity 100 % sent as 'h100' (spec: 'h00'),
# pressure below 1000 hPa sent with 4 digits ('b9876' instead of 'b09876').
# Both only inside the WX field run (directly after the digits of the previous field),
# never in the comment.
_WX_FIX_HUM   = re.compile(r'(?<=\d)h100(?=b\d)')
_WX_FIX_PRESS = re.compile(r'(?<=\d)b(9\d{3})(?!\d)')

WX_KEEP_DAYS_DEFAULT = 365      # PRIO 23 F2; 0 = keep forever


def wx_keep_days(aprs_cfg=None) -> int:
    """ Days a WX packet stays in the DB (POPT_CFG aprs_ais 'aprs_wx_keep_days'); 0 = forever """
    if aprs_cfg is None:
        from cfg.popt_config import POPT_CFG
        aprs_cfg = POPT_CFG.get_CFG_aprs_ais()
    try:
        days = int(aprs_cfg.get('aprs_wx_keep_days', WX_KEEP_DAYS_DEFAULT))
    except (AttributeError, TypeError, ValueError):
        return WX_KEEP_DAYS_DEFAULT
    return max(0, days)


def wx_purge_cutoff(keep_days: int, now: datetime = None):
    """ Oldest rx_time that is kept; None = delete nothing (keep_days 0) """
    if keep_days <= 0:
        return None
    return (now or datetime.now()) - timedelta(days=keep_days)


def wx_purge_old(db, keep_days: int = None, now: datetime = None, should_stop=None) -> int:
    """ Delete WX packets older than the retention (nightly job, never the Tk thread).
    db: SQL DB with aprsWX_delete_older (DEV-DB, batch-wise); returns the number of rows deleted. """
    if keep_days is None:
        keep_days = wx_keep_days()
    cutoff = wx_purge_cutoff(keep_days, now)
    if cutoff is None or not hasattr(db, 'aprsWX_delete_older'):
        return 0
    deleted = db.aprsWX_delete_older(cutoff, should_stop=should_stop) or 0
    if deleted:
        logger.debug(f"APRS-WX: {deleted} packets older than {keep_days} days deleted")   # DB-Nightjob logs INFO
    return deleted


class APRSwx:
    def __init__(self, aprs_main, port_handler):
        logger.info("APRS-WX: Init")
        self._aprs_main     = aprs_main
        self._port_handler  = port_handler

        self._wx_update_tr = False
        self._wx_update_n = 0           # S2 facade (aprs.state wx_version): goes up with every new WX packet

    # =========================
    def aprs_wx_msg_rx(self, aprs_pack):
        if not aprs_pack.get("weather", False):
            return False
        new_aprs_pack = self._correct_wrong_wx_data(aprs_pack)
        from_aprs = new_aprs_pack.get('from', '')
        if from_aprs:
            ########
            # db
            db = self._get_db()
            if db:
                db.aprsWX_insert_data(new_aprs_pack)

            user_db = self._get_userDB()
            user_db.set_typ(aprs_pack.get('from', ''), 'APRS-WX')

            self._wx_update_tr = True
            self._wx_update_n += 1
            return True
        return False

    @staticmethod
    def _correct_wrong_wx_data(aprs_pack):
        raw = aprs_pack.get('raw', '')
        if raw and ':' in raw:
            head, info = raw.split(':', 1)
            fixed = _WX_FIX_PRESS.sub(r'b0\1', _WX_FIX_HUM.sub('h00', info))
            if fixed != info:
                # only the WX fields are corrected (before: every 'b9' in the whole packet)
                raw = f'{head}:{fixed}'
                new_pack = parse_aprs_fm_aprsframe(raw)
                new_pack['locator'] = str(aprs_pack.get('locator', ''))
                new_pack['distance'] = float(aprs_pack.get('distance', -1))
                new_pack['port_id'] = str(aprs_pack.get('port_id', ''))
                new_pack['rx_time'] = aprs_pack['rx_time']
                return new_pack
        return aprs_pack

    def get_wx_data(self, last_rx_days=1):
        db = self._get_db()
        if not db:
            return []
        return list(db.aprsWX_get_data_f_wxTree(last_rx_days=last_rx_days))
        # return dict(self.aprs_wx_msg_pool)

    def get_wx_data_f_call(self, call: str):
        db = self._get_db()
        if not db:
            return []
        return list(db.aprsWX_get_data_f_call(call))

    def delete_wx_data(self):
        db = self._get_db()
        if db:
            db.aprsWX_delete_data()

    def get_update_count(self) -> int:
        """ number of new WX packets so far; unlike get_update_tr reading it changes nothing """
        return self._wx_update_n

    def get_update_tr(self):
        if not self._wx_update_tr:
            return False
        self._wx_update_tr = False
        return True

    ######################################
    def _get_userDB(self):
        try:
            return self._port_handler.get_userDB()
        except Exception as ex:
            logger.error(ex)
            return None

    def _get_db(self):
        return self._port_handler.get_database()

