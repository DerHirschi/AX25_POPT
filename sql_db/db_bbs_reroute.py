"""
One automatic reroute of a refused PN (PRIO 154 T3, R80; spec doc/protokolle/bbs_forward.md 3.8.1, interface
BBS>KOORDINATION-516, KOORDINATION>DB-39; DB part DEV-DB).

Table pms_fwd_reroute (group 'bbs', new table only - migration rule 1, older PoPT versions ignore it):
one row per BID = the BID had its one try. BID is the primary key: the mark is an atomic INSERT
(SECURITY>BBS-116 SOLL 2), a second take of the same BID gives 'known' and changes nothing.

bbs_reroute_take writes the mark and, with a new partner, the new pms_fwd_q row (a copy of the refused row
<bid>-<from_partner>) in ONE transaction: both or neither. Nothing else is written (SD cards, PRIO 164).
Which partner, when and why stays with DEV-BBS. Bound values only (B-0047). DB off: None / {} / 0, never an
exception.
"""
from cfg.logger_config import logger

REROUTE_FOR_MAX = 500           # BIDs per bbs_reroute_for call
_FWD_ID_MAX = 20                # pms_fwd_q.FWDID varchar(20)
_COLS = ('BID', 'from_partner', 'to_partner', 'reason', 'ts')
# pms_fwd_q columns copied unchanged from the refused row
_FWD_COPY = ('BID', 'MID', 'from_call', 'from_bbs', 'from_bbs_call', 'to_call', 'to_bbs', 'to_bbs_call', 'size',
             'subject', 'type')


class _RerouteAbort(Exception):
    """ bbs_reroute_take: roll the transaction back, answer 'error' """


def _str(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('utf-8', 'replace')
    return '' if value is None else str(value)


def _row(row) -> dict:
    d = dict(zip(_COLS, row))
    for key in ('BID', 'from_partner', 'to_partner', 'reason'):
        d[key] = _str(d[key])
    d['ts'] = float(d['ts'] or 0)
    return {'bid': d['BID'], 'from_partner': d['from_partner'], 'to_partner': d['to_partner'],
            'reason': d['reason'], 'ts': d['ts']}


class BbsRerouteDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list, transaction). """

    def bbs_reroute_take(self, bid, from_partner, to_partner, reason, ts):
        """
        'ok': mark written (and with to_partner the new queue row <bid>-<to_partner>: copy of <bid>-<from_partner>,
        fwd_bbs_call to_partner, flag 'F', try 0, tx_time ''). 'known': the BID has its mark already, nothing
        changed. 'error': nothing written (no refused row to copy, the new FWDID exists or is too long, bad
        arguments, an SQL error). None if the DB is off.
        """
        bid, src, dst, reason = _str(bid).strip(), _str(from_partner).strip(), _str(to_partner).strip(), _str(reason)
        if not bid or not src:
            return 'error'
        if self.db is None:
            return None
        try:
            with self.transaction():
                if self._run("SELECT 1 FROM pms_fwd_reroute WHERE BID = %s;", (bid,)):
                    return 'known'
                if dst:
                    new_id, old_id = f"{bid}-{dst}", f"{bid}-{src}"
                    if len(new_id) > _FWD_ID_MAX or self._run("SELECT 1 FROM pms_fwd_q WHERE FWDID = %s;", (new_id,)):
                        raise _RerouteAbort(f"FWDID {new_id} exists or is too long")
                    if not self._run("SELECT 1 FROM pms_fwd_q WHERE FWDID = %s;", (old_id,)):
                        raise _RerouteAbort(f"no queue row {old_id}")
                self._run("INSERT INTO pms_fwd_reroute (BID, from_partner, to_partner, reason, ts) "
                          "VALUES (%s, %s, %s, %s, %s);", (bid, src, dst, reason[:16], float(ts)), commit=True)
                if dst:
                    cols = ', '.join(_FWD_COPY)
                    self._run(f"INSERT INTO pms_fwd_q (FWDID, {cols}, fwd_bbs_call, flag, try, tx_time) "
                              f"SELECT %s, {cols}, %s, 'F', 0, '' FROM pms_fwd_q WHERE FWDID = %s;",
                              (new_id, dst, old_id), commit=True)
                    if not self._run("SELECT 1 FROM pms_fwd_q WHERE FWDID = %s;", (new_id,)):
                        raise _RerouteAbort(f"queue row {new_id} not written")
                if self.db is None:
                    return None
                return 'ok'
        except _RerouteAbort as e:
            logger.warning(self._logTag + f"BBS reroute of {bid}: nothing written ({e})")
            return 'error'
        except (TypeError, ValueError) as e:
            logger.warning(self._logTag + f"BBS reroute of {bid}: bad value ({e})")
            return 'error'
        except Exception as e:      # SQL error: _call_backend logged it, the block is rolled back
            if self.db is None:
                return None
            logger.warning(self._logTag + f"BBS reroute of {bid}: rolled back ({type(e).__name__})")
            return 'error'

    def bbs_reroute_get(self, bid):
        """ {bid, from_partner, to_partner, reason, ts} or None (no mark, or the DB is off). """
        ret = self._run(f"SELECT {', '.join(_COLS)} FROM pms_fwd_reroute WHERE BID = %s;", (_str(bid),))
        return _row(ret[0]) if ret else None

    def bbs_reroute_for(self, bids) -> dict:
        """ {bid: dict as bbs_reroute_get} for the BIDs that have a mark; at most REROUTE_FOR_MAX BIDs, more raise
            ValueError. {} if none or the DB is off. """
        bids = list(dict.fromkeys(_str(b) for b in (bids or ()) if b))
        if len(bids) > REROUTE_FOR_MAX:
            raise ValueError(f"bbs_reroute_for: at most {REROUTE_FOR_MAX} BIDs per call")
        if not bids:
            return {}
        marks, data = self._in_list(bids)
        ret = self._run(f"SELECT {', '.join(_COLS)} FROM pms_fwd_reroute WHERE BID IN {marks};", data)
        return {d['bid']: d for d in (_row(r) for r in ret or ())}

    def bbs_reroute_cleanup(self, before_ts) -> int:
        """ Deletes the marks older than before_ts (epoch); returns the number of rows, 0 if the DB is off. """
        before = float(before_ts)
        try:
            with self.transaction():
                ret = self._run("SELECT COUNT(*) FROM pms_fwd_reroute WHERE ts < %s;", (before,))
                n = int(ret[0][0]) if ret else 0
                if n:
                    self._run("DELETE FROM pms_fwd_reroute WHERE ts < %s;", (before,), commit=True)
        except Exception as e:      # SQL error: logged by _call_backend, rolled back; the BBS tries again tomorrow
            logger.warning(self._logTag + f"BBS reroute cleanup rolled back ({type(e).__name__})")
            return 0
        return n if self.db is not None else 0
