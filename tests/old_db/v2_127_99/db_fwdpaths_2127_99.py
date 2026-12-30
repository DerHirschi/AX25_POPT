# Frozen copy of the fwdPaths part of sql_db/db_main.py of PoPT 2.127.99 (ed934cb3e, VER 2.127.99 R80): the
# helpers, the reads and the insert of the learned forward ways, for tests/test_db_fwdpaths_lastpn.py (way back,
# BBS>DB-37 / KOORDINATION). Never change it. Imports only what these lines need.
import logging
import time
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled
from cfg.logger_config import BBS_LOG




# learned forward ways (fwdPaths / fwdNodes), KOORDINATION>BBS-202 (JAGD_R_ZEILEN_R79 R5-R9): the bounds of the
# MySQL columns - node 10, Address 30, destR 10, path 300, hops TINYINT; at most FWD_HOPS hops (bbs_net_data.HOPS_MAX)
FWD_NODE_MAX, FWD_ADDR_MAX, FWD_REGION_MAX, FWD_PATH_MAX, FWD_HOPS = 10, 30, 10, 300, 30


def _fwd_hops(path) -> list:
    """ [(address, ts) | address, ...] -> [(call, address, ts|None)]: upper case, a call of 1-10 letters and
        digits, a box twice in a row once """
    out = []
    for el in list(path or ()):
        if isinstance(el, (tuple, list)):
            address, ts = (el[0] if el else ''), (el[1] if len(el) > 1 else None)
        else:
            address, ts = el, None
        address = str(address or '').strip().upper().strip('.')
        call = address.split('.')[0].split('-')[0]
        if not call.isalnum() or len(call) > FWD_NODE_MAX or (out and out[-1][0] == call):
            continue
        ts = ts if isinstance(ts, (int, float)) and not isinstance(ts, bool) else None
        out.append((call, address, ts))
        if len(out) >= FWD_HOPS:
            break
    return out


def _fwd_regions(address: str) -> list:
    """ the six regions destR1-6 of an H address: the last two always at the end (DEU.EU), the rest from the
        front; a short address ('MD7BBS.EU') never puts the call in a region (R5); a region over 10 characters
        gives none at all (R9) """
    parts = [p for p in str(address or '').split('.')[1:]]
    if parts and parts[-1] == 'WW':
        parts = parts[:-1]
    if any(not p or len(p) > FWD_REGION_MAX for p in parts):
        return [''] * 6
    if len(parts) > 6:
        parts = parts[:4] + parts[-2:]
    if len(parts) >= 2:
        return parts[:-2] + [''] * (6 - len(parts)) + parts[-2:]
    return [''] * (6 - len(parts)) + parts


def _fwd_time(ts) -> str:
    """ R6: the time of the R: line (never later than now); without one the arrival """
    now = time.time()
    when = now if ts is None else min(float(ts), now)
    return datetime.fromtimestamp(when).strftime(SQL_TIME_FORMAT)


def _fwd_rows_merged(rows) -> list:
    """ R8: rows of older versions may hold the same way in lower case - read as one (first one wins: the order
        of the query), nothing is deleted """
    out, seen = [], set()
    for row in rows or ():
        if not isinstance(row, (tuple, list)) or len(row) < 3:
            out.append(row)
            continue
        row = list(row)
        row[0] = str(row[0] or '').upper()
        row[2] = str(row[2] or '').upper()
        key = (row[0], row[2])
        if key in seen:
            continue
        seen.add(key)
        out.append(tuple(row))
    return out




class FwdPaths2127_99:
    """ The methods as they were (bound to an SQL_Database in the test). """
    def bbs_get_fwdPaths(self):
        q = "SELECT * FROM fwdPaths;"
        return self._send_query(q)

    def bbs_get_fwdPaths_lowHop(self, destBBS: str):
        q = ("SELECT fromBBS, hops, path "
             "FROM fwdPaths "
             "WHERE UPPER(destBBS)=%s "
             f"ORDER BY hops ;")
        return _fwd_rows_merged(self._send_query_bin(q, (str(destBBS or '').upper(),)))

    def bbs_get_fwdPaths_mostCurrent(self, destBBS: str):
        q = ("SELECT fromBBS, hops, path "
             "FROM fwdPaths "
             "WHERE UPPER(destBBS)=%s "
             f"ORDER BY lastUpdate DESC;")
        return _fwd_rows_merged(self._send_query_bin(q, (str(destBBS or '').upper(),)))


    def _fwd_paths_insert(self, path: list):
        """ one learned way (KOORDINATION>BBS-202, JAGD_R_ZEILEN_R79).
            :param path: [(address, ts|None), ...] newest R: line first (bbs_fnc.parse_fwd_paths); a plain address
            string counts too. fromBBS = the newest hop (our partner), destBBS = the lowest (origin). Calls in upper
            case (R8), a box stamped twice in a row once (R7), at most FWD_HOPS hops; lastUpdate = the time of the
            newest R: line, never later than now, and never moves back (R6); every value fits its MySQL column (R9).
        """
        hops = _fwd_hops(path)
        if not hops:
            return False
        path_k = '>'.join(h[0] for h in hops)[:FWD_PATH_MAX]
        regions = _fwd_regions(hops[-1][1])
        time_stamp = _fwd_time(hops[0][2])
        if self.MYSQL:
            update = "ON DUPLICATE KEY UPDATE `lastUpdate` = GREATEST(`lastUpdate`, %s);"
        else:
            update = "ON CONFLICT(path) DO UPDATE SET `lastUpdate` = MAX(`lastUpdate`, %s);"
        query = ("INSERT INTO `fwdPaths` "
                 "(`path`, `destBBS`, `fromBBS`, `hops`, `destR1`, `destR2`, `destR3`, `destR4`, `destR5`, `destR6`, "
                 "`lastUpdate`) "
                 "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) " + update)
        query_data = (path_k, hops[-1][0], hops[0][0], len(hops), *regions, time_stamp, time_stamp)
        res = self._commit_query_bin(query, query_data)
        if res is None:
            log_throttled(BBS_LOG, logging.WARNING, 'fwd_path_insert', f'BBS: forward way {path_k[:60]} not stored')
            return False
        return True

