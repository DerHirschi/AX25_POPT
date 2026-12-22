"""
BID table and BID counter of the BBS (PRIO 58a; DEV-BBS ENTWURF_BID_C3 / SKIZZE_PRIO58_AUTO_MODUS §3,
interface BBS>DB-9; DB part DEV-DB).

bbs_bid: one row per known BID, own and foreign (bid PRIMARY KEY, upper case; origin 'O' own / 'F' foreign;
first_seen UTC 'YYYY-MM-DD HH:MM:SS'; msg_ref = MID/MSGID or NULL; status 'S' stored / 'R' rejected /
'D' mail gone, BID kept). bbs_bid_counter: one row 'own' with the last number handed out.
The BID format (base 36 + call) stays with DEV-BBS: bbs_bid_allocate() gets it as fmt(n) -> str.

bbs_bid_allocate() hands out a number in ONE transaction under the DB lock: v = max(counter, first_value - 1)
+ 1, numbers whose BID is already known (own or foreign) are skipped, the BID row and the counter are written,
committed - only then the BID is returned. An exception rolls everything back: nothing was handed out.
A BID returned once is in bbs_bid, so it is never returned again; the PRIMARY KEY on bid backs this up.

New tables only (migration rule 1): created at the first use, older PoPT versions ignore them. Only the
backfill reads pms_out_msg / pms_in_msg (agreed in BBS>DB-9); it never writes them.
Errors: None/False when the DB is off, sql_Error classes on SQL errors.
"""
from datetime import datetime, timezone

from cfg.logger_config import logger

BID_MAX = 20                    # pms_in_msg keeps foreign BIDs up to 20 characters
BID_ORIGINS = ('O', 'F')
BID_STATES = ('S', 'R', 'D')
BID_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
BID_MAX_TRIES = 10000           # known BIDs skipped in one allocation before giving up (ERROR, None)
_COUNTER = 'own'


def _now() -> str:
    return datetime.now(timezone.utc).strftime(BID_TIME_FORMAT)


def _bid_text(bid) -> str:
    text = str(bid or '').strip().upper()
    if not text or len(text) > BID_MAX:
        raise ValueError(f"BID: empty or longer than {BID_MAX}: {bid!r}")
    return text


def _state(status) -> str:
    if status not in BID_STATES:
        raise ValueError(f"BID: status {status!r} not in {BID_STATES}")
    return status


def _ref(msg_ref):
    return None if msg_ref is None else int(msg_ref)


class BbsBidDBMixin:
    """ Methods of SQL_Database for bbs_bid / bbs_bid_counter (uses _send_query*/transaction of DBBase). """

    _bid_ready = False

    def _bid_tables(self) -> bool:
        if not self._bid_ready:
            if self.db is None:
                return False
            self.check_tables_exists('bbs_bid')
            self._bid_ready = True
        return True

    def _bid_known(self, bid) -> bool:
        return bool(self._send_query_bin("SELECT 1 FROM bbs_bid WHERE bid = %s;", (bid,)))

    def bbs_bid_allocate(self, fmt, first_value=1):
        """
        Next own BID, or None (DB off, or BID_MAX_TRIES known BIDs in a row - logged as ERROR). fmt(v) -> BID text
        (DEV-BBS format, pure); if it raises (e.g. overflow) nothing is handed out and the exception goes up.
        first_value: lowest number to use (e.g. highest own BID found + 1).
        """
        if not self._bid_tables():
            return None
        with self.transaction():
            row = self._send_query_bin("SELECT value FROM bbs_bid_counter WHERE name = %s;", (_COUNTER,))
            stored = int(row[0][0]) if row else None
            v = max(stored or 0, int(first_value) - 1) + 1
            for _ in range(BID_MAX_TRIES):
                bid = _bid_text(fmt(v))
                if not self._bid_known(bid):
                    break
                v += 1
            else:
                logger.error(self._logTag + f"BID: {BID_MAX_TRIES} known BIDs in a row up to number {v - 1}, "
                                            "no BID handed out")
                return None
            self._commit_query_bin("INSERT INTO bbs_bid (bid, origin, first_seen, msg_ref, status) "
                                   "VALUES (%s, %s, %s, %s, %s);", (bid, 'O', _now(), None, 'S'))
            if stored is None:
                self._commit_query_bin("INSERT INTO bbs_bid_counter (name, value) VALUES (%s, %s);", (_COUNTER, v))
            else:
                self._commit_query_bin("UPDATE bbs_bid_counter SET value = %s WHERE name = %s;", (v, _COUNTER))
        return bid if self.db is not None else None

    def bbs_bid_set_ref(self, bid, msg_ref, status='S') -> bool:
        """ After the mail is stored (MID of pms_out_msg). False if the BID is unknown or the DB is off. """
        if not self._bid_tables():
            return False
        bid, status = _bid_text(bid), _state(status)
        with self.transaction():
            if not self._bid_known(bid):
                return False
            self._commit_query_bin("UPDATE bbs_bid SET msg_ref = %s, status = %s WHERE bid = %s;",
                                   (_ref(msg_ref), status, bid))
        return self.db is not None

    def bbs_bid_add_foreign(self, bid, msg_ref=None, status='S') -> bool:
        """ Received or rejected BID. True if new, False if already known (nothing changed) or the DB is off. """
        if not self._bid_tables():
            return False
        bid, status = _bid_text(bid), _state(status)
        with self.transaction():
            if self._bid_known(bid):
                return False
            self._commit_query_bin("INSERT INTO bbs_bid (bid, origin, first_seen, msg_ref, status) "
                                   "VALUES (%s, %s, %s, %s, %s);", (bid, 'F', _now(), _ref(msg_ref), status))
        return self.db is not None

    def bbs_bid_exists(self, bid) -> bool:
        """ Own or foreign BID known; False if the DB is off. """
        if not self._bid_tables():
            return False
        return self._bid_known(_bid_text(bid))

    def bbs_bid_get(self, bid):
        """ (bid, origin, first_seen, msg_ref, status) or None (unknown, or DB off). For tests and display. """
        if not self._bid_tables():
            return None
        row = self._send_query_bin("SELECT bid, origin, first_seen, msg_ref, status FROM bbs_bid WHERE bid = %s;",
                                   (_bid_text(bid),))
        return tuple(row[0]) if row else None

    def bbs_bid_counter(self):
        """ Last number handed out (0 if none yet); None if the DB is off. For display and tests. """
        if not self._bid_tables():
            return None
        row = self._send_query_bin("SELECT value FROM bbs_bid_counter WHERE name = %s;", (_COUNTER,))
        return int(row[0][0]) if row else 0

    def bbs_bid_backfill(self):
        """
        Start, before the first allocation: BIDs of pms_out_msg as own ('O', msg_ref = MID) and of pms_in_msg
        as foreign ('F', msg_ref = MSGID), status 'S'. Idempotent (known BIDs stay as they are; a BID in both
        tables counts as own). One transaction. Duplicates inside the old tables are only logged (WARNING, only on a
        run that adds rows, so not at every start).
        Returns (n_own, n_foreign) newly added; None if the DB is off.
        """
        if not self._bid_tables():
            return None
        now, added = _now(), []
        with self.transaction():
            for table, key, origin in (('pms_out_msg', 'MID', 'O'), ('pms_in_msg', 'MSGID', 'F')):
                before = self._bid_count()
                # MIN(key) per BID: one row per BID even if the old table has it twice
                self._commit_query_bin(
                    f"{self._insert_ignore()} bbs_bid (bid, origin, first_seen, msg_ref, status) "
                    f"SELECT UPPER(BID), %s, %s, MIN({key}), %s FROM {table} "
                    f"WHERE BID IS NOT NULL AND BID <> '' AND LENGTH(BID) <= %s GROUP BY UPPER(BID);",
                    (origin, now, 'S', BID_MAX))
                added.append(self._bid_count() - before)
                if not added[-1]:
                    continue        # nothing new: no warning again at every start (U5a)
                dup = self._send_query(f"SELECT COUNT(*) - COUNT(DISTINCT UPPER(BID)) FROM {table} "
                                       f"WHERE BID IS NOT NULL AND BID <> '';")
                if dup and int(dup[0][0] or 0):
                    logger.warning(self._logTag + f"BID backfill: {int(dup[0][0])} duplicate BIDs in {table} "
                                                  "(kept once)")
        if self.db is None:
            return None
        return added[0], added[1]

    def _bid_count(self) -> int:
        ret = self._send_query("SELECT COUNT(*) FROM bbs_bid;")
        return int(ret[0][0]) if ret else 0
