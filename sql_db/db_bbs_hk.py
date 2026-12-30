"""
Housekeeping of the BBS, DB part (A7, R83; spec doc/protokolle/bbs_housekeeping.md, KOORDINATION>DB-40,
BBS>DB-31/-32, DB>BBS-30). The rules (lifetimes, LT:, HOLDTIME, return, archive) live in bbs/bbs_housekeeping.py;
here only the queries, portions and transactions.

Stages of a mail: active -> 'X' expired (bbs_hk_expire) -> final (bbs_hk_purge). bbs_hk_restore takes 'X' back.

Table (group 'bbs', new table only - migration rule 1, pms_in_msg keeps its columns, no ALTER, no migration):

  pms_in_hk   one row per expired mail: MSGID (key), BID, prev_flag (flag before 'X'), ts (epoch of the expiry)

An older PoPT ignores the table and does not know 'X': it shows such mails as normal mails again, nothing is lost.

Safety in SQL, not only in the BBS rules (a row may change between the night's SELECT and the write):
* expire never touches 'X', 'DL', 'H' or 'E', a mail with an open queue row (HK_QUEUE_OPEN) or a center mark
  (MC:, bbs_mark_set);
* purge deletes only mails in 'X' or 'DL' without an open queue row and without a center mark.
Every write call is ONE transaction for its portion (at most HK_PORTION_MAX mails): all of it or nothing.

Indexes: none new. The queue check reads pms_fwd_q by its key FWDID (= BID + '-' + partner) as a range; the marks
by the key of pms_in_mark (MSGID, mark); the candidates by the key MSGID. Purge deletes pms_out_msg / pms_fwd_q
rows with one IN list per portion (one scan of pms_out_msg per portion, at most hk_max_portions a night).
Errors: [] / {} / 0 when the DB is off, never an exception for that; ValueError for a bad argument;
sql_Error classes on SQL errors (the transaction is rolled back).
"""
import time

from cfg.logger_config import logger
from sql_db.db_bbs_bid import BID_MAX, _now as _bid_now
from sql_db.db_bbs_mark import CENTER_PREFIX

HK_FLAG = 'X'
HK_PORTION = 200                    # default portion (bbs_hk_cfg hk_portion)
HK_PORTION_MAX = 1000
HK_HEADER_MAX = 2048               # bytes of the header (R: lines) in the candidates
HK_ARCHIVE_MAX = 50                # mails with text per bbs_hk_archive_rows call (memory)
HK_QUEUE_OPEN = ('F', 'S=', 'SW', '$')     # = SQL_Database.FWD_Q_GUI_ACTIVE_FLAGS (test keeps them equal)
HK_NEVER_EXPIRE = (HK_FLAG, 'DL', 'H', 'E')
HK_PURGE_FLAGS = (HK_FLAG, 'DL')
_TRASH_LOG_ACTIONS = ('trash', 'discard')


def _portion(msgids) -> list:
    out = []
    for value in msgids or ():
        if isinstance(value, bool):
            raise ValueError(f"housekeeping: bad MSGID {value!r}")
        out.append(int(value))
    out = sorted(set(out))
    if len(out) > HK_PORTION_MAX:
        raise ValueError(f"housekeeping: more than {HK_PORTION_MAX} mails in one portion")
    return out


def _text(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('utf-8', 'replace')
    return '' if value is None else str(value)


class BbsHousekeepingDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list, transaction; BbsHoldMixin._hold_tables). """

    def _hk_tables(self) -> bool:
        """ pms_in_hk is in the 'bbs' group: created with the hold tables at the first use. """
        if not self._hold_tables():
            return False
        if not getattr(self, '_hk_ready', False):
            tables = self._call_backend(lambda db: db.get_all_tables()) or ()
            if 'pms_in_hk' not in {str(t).lower() for t in tables}:
                self.check_tables_exists('bbs')
            self._hk_ready = True
        return self.db is not None

    def _hk_open_sql(self, alias: str) -> tuple:
        """ (sql, data): EXISTS of an open queue row of the mail `alias` (range on the key FWDID). """
        lo = f"CONCAT({alias}.BID, '-')" if self.MYSQL else f"({alias}.BID || '-')"
        hi = f"CONCAT({alias}.BID, '.')" if self.MYSQL else f"({alias}.BID || '.')"
        marks, data = self._in_list(HK_QUEUE_OPEN)
        return (f"EXISTS (SELECT 1 FROM pms_fwd_q q WHERE q.FWDID >= {lo} AND q.FWDID < {hi} "
                f"AND q.BID = {alias}.BID AND q.flag IN {marks})"), tuple(data)

    def _hk_qrows_sql(self, alias: str) -> str:
        """ COUNT of all queue rows of the mail `alias` (any flag), same key range, no placeholder. """
        lo = f"CONCAT({alias}.BID, '-')" if self.MYSQL else f"({alias}.BID || '-')"
        hi = f"CONCAT({alias}.BID, '.')" if self.MYSQL else f"({alias}.BID || '.')"
        return (f"(SELECT COUNT(*) FROM pms_fwd_q r WHERE r.FWDID >= {lo} AND r.FWDID < {hi} "
                f"AND r.BID = {alias}.BID)")

    @staticmethod
    def _hk_mark_sql(alias: str) -> tuple:
        """ (sql, data): EXISTS of a center mark (MC:) of the mail `alias` (key prefix MSGID). """
        return (f"EXISTS (SELECT 1 FROM pms_in_mark k WHERE k.MSGID = {alias}.MSGID AND k.mark >= %s "
                f"AND k.mark < %s)"), (CENTER_PREFIX, CENTER_PREFIX[:-1] + chr(ord(CENTER_PREFIX[-1]) + 1))

    def bbs_hk_candidates(self, after_msgid=0, limit=HK_PORTION, skip_flags=('E',)) -> list:
        """
        One portion for the rules, by MSGID: the mails with MSGID > after_msgid, at most `limit` (<= HK_PORTION_MAX),
        without the text. Each a dict: msgid, bid, typ, flag, new, rx_time, time, to_call, from_call, subject,
        to_bbs, from_bbs, header (the R: lines, at most HK_HEADER_MAX bytes, text), q_rows (queue rows of the BID,
        any flag), open_q (an open queue row), marked (a center mark), hk_ts (expired since or, for 'DL', the clock
        start of bbs_hk_seen; epoch or None),
        trash_ts (last 'trash'/'discard' of the hold log, epoch, or None). Read only. [] when the DB is off.
        The next portion starts after the last msgid; [] or fewer than limit: the end of the table.
        """
        limit = int(limit)
        if not 0 < limit <= HK_PORTION_MAX:
            raise ValueError(f"bbs_hk_candidates: limit {limit} not in 1..{HK_PORTION_MAX}")
        if not self._hk_tables():
            return []
        open_sql, open_data = self._hk_open_sql('m')
        mark_sql, mark_data = self._hk_mark_sql('m')
        skip, skip_data = self._in_list([str(f) for f in skip_flags or ()])
        log, log_data = self._in_list(_TRASH_LOG_ACTIONS)
        rows = self._run(
            "SELECT m.MSGID, m.BID, m.typ, m.flag, m.new, m.rx_time, m.time, m.to_call, m.from_call, m.subject, "
            f"m.to_bbs, m.from_bbs, SUBSTR(m.header, 1, {HK_HEADER_MAX}), {self._hk_qrows_sql('m')}, "
            f"CASE WHEN {open_sql} THEN 1 ELSE 0 END, CASE WHEN {mark_sql} THEN 1 ELSE 0 END, h.ts, "
            "(SELECT MAX(l.ts) FROM pms_hold_log l WHERE l.bid = m.BID AND l.msgid = m.MSGID "
            f"AND l.action IN {log}), h.prev_flag "
            "FROM pms_in_msg m LEFT JOIN pms_in_hk h ON h.MSGID = m.MSGID "
            f"WHERE m.MSGID > %s AND m.flag NOT IN {skip} ORDER BY m.MSGID LIMIT %s;",
            open_data + mark_data + tuple(log_data) + (int(after_msgid or 0),) + tuple(skip_data) + (limit,))
        keys = ('msgid', 'bid', 'typ', 'flag', 'new', 'rx_time', 'time', 'to_call', 'from_call', 'subject',
                'to_bbs', 'from_bbs', 'header')
        out = []
        for row in rows or ():
            item = {k: _text(v) for k, v in zip(keys[1:], row[1:13])}
            item['msgid'] = int(row[0])
            item['new'] = bool(int(row[4] or 0))
            item['q_rows'] = int(row[13] or 0)
            item['open_q'] = bool(row[14])
            item['marked'] = bool(row[15])
            # only a row that fits the flag: X (expired since) or DL (clock of bbs_hk_seen)
            fits = row[16] is not None and ((item['flag'] == HK_FLAG and _text(row[18]) != 'DL')
                                            or (item['flag'] == 'DL' and _text(row[18]) == 'DL'))
            item['hk_ts'] = float(row[16]) if fits else None
            item['trash_ts'] = None if row[17] is None else float(row[17])
            out.append(item)
        return out

    def bbs_hk_expire(self, msgids, now=None) -> list:
        """ 'X' for a portion of mails, the flag before to pms_in_hk, ONE transaction. Skips HK_NEVER_EXPIRE,
            open queue rows and center marks. Returns the MSGIDs changed (ascending); [] when the DB is off. """
        ids = _portion(msgids)
        if not ids or not self._hk_tables():
            return []
        now = time.time() if now is None else float(now)
        open_sql, open_data = self._hk_open_sql('m')
        mark_sql, mark_data = self._hk_mark_sql('m')
        marks, data = self._in_list(ids)
        never, never_data = self._in_list(HK_NEVER_EXPIRE)
        changed = []
        with self.transaction():
            rows = self._run(f"SELECT m.MSGID, m.BID, m.flag FROM pms_in_msg m WHERE m.MSGID IN {marks} "
                             f"AND m.flag NOT IN {never} AND NOT {open_sql} AND NOT {mark_sql} ORDER BY m.MSGID;",
                             tuple(data) + tuple(never_data) + open_data + mark_data)
            for msgid, bid, flag in rows or ():
                self._run("DELETE FROM pms_in_hk WHERE MSGID = %s;", (msgid,), commit=True)
                self._run("INSERT INTO pms_in_hk (MSGID, BID, prev_flag, ts) VALUES (%s, %s, %s, %s);",
                          (msgid, _text(bid), _text(flag), now), commit=True)
                self._run("UPDATE pms_in_msg SET flag = %s WHERE MSGID = %s AND flag = %s;",
                          (HK_FLAG, msgid, flag), commit=True)
                changed.append(int(msgid))
        return changed if self.db is not None else []

    def bbs_hk_seen(self, msgids, now=None) -> list:
        """ Clock start for mails in 'DL' without a trash entry in the hold log: a pms_in_hk row (prev_flag 'DL',
            ts = now) only where none is yet; no flag changes. hk_ts of the candidates gives it back; purge and
            restore of the trash remove it with the mail. Returns the MSGIDs written; [] when the DB is off. """
        ids = _portion(msgids)
        if not ids or not self._hk_tables():
            return []
        now = time.time() if now is None else float(now)
        marks, data = self._in_list(ids)
        written = []
        with self.transaction():
            # clocks of mails no longer in the trash (taken back by an older path): gone, a later trash starts anew
            self._run("DELETE FROM pms_in_hk WHERE prev_flag = 'DL' AND NOT EXISTS (SELECT 1 FROM pms_in_msg m "
                      "WHERE m.MSGID = pms_in_hk.MSGID AND m.flag = 'DL');", commit=True)
            rows = self._run("SELECT m.MSGID, m.BID FROM pms_in_msg m WHERE m.MSGID IN " + marks + " AND m.flag = 'DL' "
                             "AND NOT EXISTS (SELECT 1 FROM pms_in_hk h WHERE h.MSGID = m.MSGID) ORDER BY m.MSGID;",
                             tuple(data))
            for msgid, bid in rows or ():
                self._run("INSERT INTO pms_in_hk (MSGID, BID, prev_flag, ts) VALUES (%s, %s, 'DL', %s);",
                          (msgid, _text(bid), now), commit=True)
                written.append(int(msgid))
        return written if self.db is not None else []

    def bbs_hk_archive_rows(self, msgids) -> list:
        """ Full data of at most HK_ARCHIVE_MAX mails for the archive, read before bbs_hk_purge of the same
            portion: [dict(msgid, bid, typ, flag, to_call, to_bbs, from_call, from_bbs, subject, time, rx_time,
            path, header, msg)]; header and msg as bytes, the others text. Read only. [] when the DB is off. """
        ids = _portion(msgids)
        if len(ids) > HK_ARCHIVE_MAX:
            raise ValueError(f"bbs_hk_archive_rows: more than {HK_ARCHIVE_MAX} mails in one call")
        if not ids or not self._hk_tables():
            return []
        marks, data = self._in_list(ids)
        keys = ('msgid', 'bid', 'typ', 'flag', 'to_call', 'to_bbs', 'from_call', 'from_bbs', 'subject', 'time',
                'rx_time', 'path', 'header', 'msg')
        rows = self._run(f"SELECT MSGID, BID, typ, flag, to_call, to_bbs, from_call, from_bbs, subject, time, rx_time, "
                         f"path, header, msg FROM pms_in_msg WHERE MSGID IN {marks} ORDER BY MSGID;", tuple(data))
        out = []
        for row in rows or ():
            item = {k: _text(v) for k, v in zip(keys[1:12], row[1:12])}
            item['msgid'] = int(row[0])
            for k, v in (('header', row[12]), ('msg', row[13])):
                item[k] = b'' if v is None else (bytes(v) if isinstance(v, (bytes, bytearray, memoryview))
                                                 else str(v).encode('utf-8'))
            out.append(item)
        return out

    def bbs_hk_restore(self, msgids) -> list:
        """ 'X' back to the flag before (pms_in_hk; 'IN' if the row is missing), the row is removed. ONE
            transaction. Returns the MSGIDs changed; [] when the DB is off. """
        ids = _portion(msgids)
        if not ids or not self._hk_tables():
            return []
        marks, data = self._in_list(ids)
        changed = []
        with self.transaction():
            rows = self._run("SELECT m.MSGID, h.prev_flag FROM pms_in_msg m LEFT JOIN pms_in_hk h ON h.MSGID = m.MSGID "
                             f"WHERE m.MSGID IN {marks} AND m.flag = %s ORDER BY m.MSGID;", tuple(data) + (HK_FLAG,))
            for msgid, prev in rows or ():
                prev = _text(prev) or 'IN'
                if prev == HK_FLAG:
                    prev = 'IN'
                self._run("UPDATE pms_in_msg SET flag = %s WHERE MSGID = %s AND flag = %s;",
                          (prev, msgid, HK_FLAG), commit=True)
                self._run("DELETE FROM pms_in_hk WHERE MSGID = %s;", (msgid,), commit=True)
                changed.append(int(msgid))
        return changed if self.db is not None else []

    def bbs_hk_purge(self, msgids) -> list:
        """
        Final stage of a portion, ONE transaction: for every mail in 'X' or 'DL' without an open queue row and
        without a center mark: DELETE of the mail (pms_in_msg), its pms_out_msg copies and pms_fwd_q rows (by BID),
        its marks, its hold and hk rows; bbs_bid.status 'D' (a missing BID row is added, origin 'F'), so the BID
        stays known. Other mails of the list stay. Returns [(msgid, bid), ...] deleted; [] when the DB is off.
        The archive (BBS) comes BEFORE this call.
        """
        ids = _portion(msgids)
        if not ids or not self._hk_tables() or not self._bid_tables():
            return []
        open_sql, open_data = self._hk_open_sql('m')
        mark_sql, mark_data = self._hk_mark_sql('m')
        marks, data = self._in_list(ids)
        flags, flag_data = self._in_list(HK_PURGE_FLAGS)
        done = []
        with self.transaction():
            rows = self._run(f"SELECT m.MSGID, m.BID FROM pms_in_msg m WHERE m.MSGID IN {marks} AND m.flag IN {flags} "
                             f"AND NOT {open_sql} AND NOT {mark_sql} ORDER BY m.MSGID;",
                             tuple(data) + tuple(flag_data) + open_data + mark_data)
            done = [(int(r[0]), _text(r[1])) for r in rows or ()]
            if not done:
                return []
            id_marks, id_data = self._in_list([m for m, _b in done])
            bids = sorted({b for _m, b in done if b})
            for table in ('pms_in_mark', 'pms_in_hold', 'pms_in_hk', 'pms_in_msg'):
                self._run(f"DELETE FROM {table} WHERE MSGID IN {id_marks};", id_data, commit=True)
            if bids:
                # Another copy of the same BID (a second pms_in_msg row) keeps its outgoing rows and queue rows
                left = self._run(f"SELECT DISTINCT BID FROM pms_in_msg WHERE BID IN {self._in_list(bids)[0]};",
                                 tuple(bids))
                gone = [b for b in bids if b not in {_text(r[0]) for r in left or ()}]
                if gone:
                    b_marks, b_data = self._in_list(gone)
                    self._run(f"DELETE FROM pms_fwd_q WHERE BID IN {b_marks};", b_data, commit=True)
                    self._run(f"DELETE FROM pms_out_msg WHERE BID IN {b_marks};", b_data, commit=True)
                for bid in bids:
                    self._hk_bid_deleted(bid)
        return done if self.db is not None else []

    def _hk_bid_deleted(self, bid: str):
        text = bid.strip().upper()
        if not text or len(text) > BID_MAX:
            logger.warning(f"BBS housekeeping: BID {text[:24]!r} not kept in bbs_bid (empty or too long)")
            return
        if self._run("SELECT 1 FROM bbs_bid WHERE bid = %s;", (text,)):
            self._run("UPDATE bbs_bid SET status = 'D' WHERE bid = %s;", (text,), commit=True)
        else:
            self._run("INSERT INTO bbs_bid (bid, origin, first_seen, msg_ref, status) VALUES (%s, 'F', %s, NULL, 'D');",
                      (text, _bid_now()), commit=True)

    def bbs_hk_counts(self) -> dict:
        """ {'X': expired mails, 'DL': mails in the trash} (index idx_pmsin_flag); {} when the DB is off. """
        if not self._hk_tables():
            return {}
        marks, data = self._in_list(HK_PURGE_FLAGS)
        rows = self._run(f"SELECT flag, COUNT(*) FROM pms_in_msg WHERE flag IN {marks} GROUP BY flag;", data)
        if rows is None:
            return {}
        out = {f: 0 for f in HK_PURGE_FLAGS}
        out.update({_text(f): int(n) for f, n in rows})
        return out
