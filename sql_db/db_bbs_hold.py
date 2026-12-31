"""
Held incoming mails (R41; DEV-BBS SKIZZE_HELD_MAILS, interface BBS>DB-20, DB>BBS-19/-20; DB part DEV-DB).

A mail the BBS holds arrives with flag 'H' (bbs_insert_msg_fm_fwd). The sysop releases it ('H' -> '$', the BBS
forwards it), discards it ('H' -> 'DL') or restores a discarded one ('DL' -> 'H'). Tables (group 'bbs', new
tables only - migration rule 1, pms_in_msg keeps its columns):

  pms_in_hold   reason of a held mail, one row per MSGID; stays after release/discard (restore shows it again)
  pms_hold_log  one row per change: ts (epoch), bid, msgid, action, reason, by_call, via

Index idx_pmsin_flag (flag, MSGID): the BBS worker counts the held mails every 60 s; list, get and apply read only
the rows with the flag they need. A mail held before the update has no pms_in_hold row (reason '') and no
'hold' log entry.
Errors: [] / None / 0 when the DB is off, never an exception for that; ValueError for an unknown action or via;
sql_Error classes on SQL errors.
"""
import time

HOLD_REASON_MAX = 16
HOLD_CALL_MAX = 12
HOLD_BID_MAX = 20
HOLD_LIST_DEFAULT = 200
HOLD_LOG_LIST_DEFAULT = 100
HOLD_LIST_MAX = 1000
HOLD_LOG_KEEP_DAYS = 90             # default of db_maint_cfg.bbs_hold_log_keep_days (0 = never delete)
HOLD_LOG_KEEP_DAYS_MAX = 3650
HOLD_PRUNE_CHUNK = 1000
# action -> (flag before, flag after)
HOLD_ACTIONS = {
    'release': ('H', '$'),
    'discard': ('H', 'DL'),
    'restore': ('DL', 'H'),
}
HOLD_VIA = ('BOX', 'NODE', 'GUI', 'WEB', 'POP3', 'HOLDTIME', '')     # POP3: DELE at QUIT (BBS-126); HOLDTIME: A7
# R43 (BBS sysop web B3, decision F2): incoming mail to the trash and back, no schema change - the flag before goes
# to pms_hold_log.reason of the 'trash' entry, 'untrash' puts it back. Held mails ('H') go through the hold actions.
HOLD_BY_BID_FROM = ('$', 'S+')     # A7 3.8.3 b: bbs_hold_by_bid holds only a mail not yet sent on
# BBS-295 (b): hold by hand - the open forward rows of the BID go, 'SW' (an offer runs) refuses all of it
HOLD_HAND_OPEN = ('F', 'S=', '$', 'SW')     # = bbs_center_facade.QUEUE_OPEN
HOLD_HAND_RUNNING = 'SW'
HOLD_HAND_REASON = 'by_hand'
TRASH_ACTIONS = ('trash', 'untrash')
TRASH_FLAG = 'DL'
TRASH_SKIP_FLAGS = ('DL', 'H')
_HOLD_TABLES = ('pms_in_hold', 'pms_hold_log')

_COLS = ("m.MSGID, m.BID, m.from_call, m.from_bbs, m.to_call, m.to_bbs, m.typ, m.subject, m.size, "
         "COALESCE(h.reason, ''), m.rx_time")
_FROM = "FROM pms_in_msg m LEFT JOIN pms_in_hold h ON h.MSGID = m.MSGID "


def _limit(value, default) -> int:
    """ 1..HOLD_LIST_MAX; anything unreadable gives the default. """
    if isinstance(value, bool):
        return default
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return max(1, min(value, HOLD_LIST_MAX))


def hold_log_keep_days(value) -> int:
    """ Same rule as db_maint_cfg (cfg/db_cfg.py): unreadable or negative -> default, above the limit -> the limit,
        0 = never delete. """
    if isinstance(value, bool):
        return HOLD_LOG_KEEP_DAYS
    try:
        days = int(value)
    except (TypeError, ValueError):
        return HOLD_LOG_KEEP_DAYS
    if days < 0:
        return HOLD_LOG_KEEP_DAYS
    return min(days, HOLD_LOG_KEEP_DAYS_MAX)


class BbsHoldMixin:
    _hold_ready = False

    def _hold_tables(self) -> bool:
        """ Creates pms_in_hold/pms_hold_log if missing (normally done by check_tables_exists('bbs') at start).
            Outside any transaction: a CREATE TABLE commits on MySQL. False if the DB is off. """
        if self._hold_ready:
            return self.db is not None
        tables = self._call_backend(lambda db: db.get_all_tables())
        if tables is None:
            return False
        have = {str(t).lower() for t in tables}
        if any(t not in have for t in _HOLD_TABLES):
            self.check_tables_exists('bbs')
        self._hold_ready = True
        return self.db is not None

    def _hold_note(self, msgid, bid: str, reason: str, now: float):
        """ Inside the insert transaction: reason row and 'hold' log entry of a newly held mail. """
        self._run("DELETE FROM pms_in_hold WHERE MSGID = %s;", (msgid,), commit=True)
        self._run("INSERT INTO pms_in_hold (MSGID, BID, reason, ts) VALUES (%s, %s, %s, %s);",
                  (msgid, bid, reason, now), commit=True)
        self._hold_log(now, bid, msgid, 'hold', reason, 'system', '')

    def _hold_log(self, now, bid, msgid, action, reason, by_call, via):
        self._run("INSERT INTO pms_hold_log (ts, bid, msgid, action, reason, by_call, via) "
                  "VALUES (%s, %s, %s, %s, %s, %s, %s);",
                  (float(now), bid, msgid, action, reason, by_call, via), commit=True)

    # ------------------------------------------------------------------------------------------- reading
    def bbs_hold_list(self, limit=HOLD_LIST_DEFAULT) -> list:
        """ Held mails, oldest first: [(MSGID, BID, from_call, from_bbs, to_call, to_bbs, typ, subject, size,
            hold_reason, rx_time)]. [] if the DB is off. """
        if not self._hold_tables():
            return []
        rows = self._run(f"SELECT {_COLS} {_FROM}WHERE m.flag = 'H' ORDER BY m.MSGID LIMIT %s;",
                         (_limit(limit, HOLD_LIST_DEFAULT),))
        return [tuple(r) for r in rows or ()]

    def bbs_hold_counts(self):
        """ (count, personal, bulletins, oldest rx_time or None) of the held mails, one query; None if the DB is off.
            Runs every 60 s in the BBS worker (index idx_pmsin_flag). """
        rows = self._run("SELECT COUNT(*), "
                         "SUM(CASE WHEN typ = 'P' THEN 1 ELSE 0 END), "
                         "SUM(CASE WHEN typ = 'B' THEN 1 ELSE 0 END), "
                         "MIN(rx_time) "
                         "FROM pms_in_msg WHERE flag = 'H';")
        if not rows:
            return None
        count, pn, bl, oldest = rows[0]
        return int(count or 0), int(pn or 0), int(bl or 0), oldest

    def bbs_hold_get(self, bid: str):
        """ One held or discarded mail: (MSGID, BID, from_call, from_bbs, to_call, to_bbs, typ, subject, size,
            hold_reason, rx_time, header, msg, path, flag), or None (other flag, unknown BID, DB off). """
        if not bid or not self._hold_tables():
            return None
        rows = self._run(f"SELECT {_COLS}, m.header, m.msg, m.path, m.flag {_FROM}"
                         "WHERE m.flag IN ('H', 'DL') AND m.BID = %s ORDER BY m.MSGID DESC LIMIT 1;",
                         (str(bid)[:HOLD_BID_MAX],))
        return tuple(rows[0]) if rows else None

    def bbs_hold_log_list(self, limit=HOLD_LOG_LIST_DEFAULT) -> list:
        """ [(ts, bid, msgid, action, reason, by_call, via)], newest first; [] if the DB is off. """
        if not self._hold_tables():
            return []
        rows = self._run("SELECT ts, bid, msgid, action, reason, by_call, via FROM pms_hold_log "
                         "ORDER BY id DESC LIMIT %s;", (_limit(limit, HOLD_LOG_LIST_DEFAULT),))
        return [tuple(r) for r in rows or ()]

    # ------------------------------------------------------------------------------------------- writing
    def bbs_hold_apply(self, bids, action: str, by_call: str = '', via: str = '', now=None) -> list:
        """
        release ('H' -> '$'), discard ('H' -> 'DL') or restore ('DL' -> 'H', only if the last log entry of the BID
        is 'discard': only mails that were held). One transaction; a BID changes only while it still has the flag
        before (GUI and CLI at the same time: the second caller gets []). One log entry per changed mail, reason =
        its hold reason. Returns the BIDs really changed, in the given order; [] if the DB is off.
        ValueError for an unknown action or via.
        """
        if action not in HOLD_ACTIONS:
            raise ValueError(f"bbs_hold_apply: unknown action {action!r}")
        via = str(via or '').upper()
        if via not in HOLD_VIA:
            raise ValueError(f"bbs_hold_apply: unknown via {via!r}")
        by_call = str(by_call or '').strip().upper()[:HOLD_CALL_MAX]
        wanted = []
        for bid in bids or ():
            bid = str(bid or '').strip()[:HOLD_BID_MAX]
            if bid and bid not in wanted:
                wanted.append(bid)
        if not wanted or not self._hold_tables():
            return []
        flag_from, flag_to = HOLD_ACTIONS[action]
        now = time.time() if now is None else float(now)
        changed = []
        with self.transaction():
            for bid in wanted:
                rows = self._run("SELECT m.MSGID, COALESCE(h.reason, '') " + _FROM +
                                 "WHERE m.flag = %s AND m.BID = %s ORDER BY m.MSGID;", (flag_from, bid))
                if not rows:
                    continue
                if action == 'restore':
                    last = self._run("SELECT action FROM pms_hold_log WHERE bid = %s ORDER BY id DESC LIMIT 1;",
                                     (bid,))
                    if not last or last[0][0] != 'discard':
                        continue
                # the lock of the transaction keeps a second caller out between the SELECT and this UPDATE
                self._run("UPDATE pms_in_msg SET flag = %s WHERE flag = %s AND BID = %s;",
                          (flag_to, flag_from, bid), commit=True)
                for msgid, reason in rows:
                    self._hold_log(now, bid, msgid, action, reason, by_call, via)
                changed.append(bid)
        return changed if self.db is not None else []

    def bbs_hold_by_bid(self, bid: str, reason: str = '', by_call: str = '', now=None):
        """ A7 3.8.3 b (no route): holds a mail already stored, flag '$' or 'S+' -> 'H', with its reason row and a
        'hold' log entry in one transaction (an error rolls all of it back and is raised). Returns 'ok' (held now),
        the flag the mail has instead (e.g. 'H' at a second call, 'F' once forwarded) or None (unknown BID, DB off). """
        bid = str(bid or '').strip()[:HOLD_BID_MAX]
        if not bid or not self._hold_tables():
            return None
        reason = str(reason or '').strip()[:HOLD_REASON_MAX]
        by_call = str(by_call or '').strip().upper()[:HOLD_CALL_MAX]
        now = time.time() if now is None else float(now)
        with self.transaction():
            rows = self._run("SELECT MSGID, flag FROM pms_in_msg WHERE BID = %s ORDER BY MSGID;", (bid,))
            if not rows:
                return None
            open_ids = [r[0] for r in rows if r[1] in HOLD_BY_BID_FROM]
            if not open_ids:
                return rows[-1][1]
            # the lock of the transaction keeps a second caller out between the SELECT and this UPDATE
            id_str, id_data = self._in_list(open_ids)
            self._run(f"UPDATE pms_in_msg SET flag = 'H' WHERE MSGID IN {id_str};", id_data, commit=True)
            for msgid in open_ids:
                self._run("DELETE FROM pms_in_hold WHERE MSGID = %s;", (msgid,), commit=True)
                self._run("INSERT INTO pms_in_hold (MSGID, BID, reason, ts) VALUES (%s, %s, %s, %s);",
                          (msgid, bid, reason, now), commit=True)
                self._hold_log(now, bid, msgid, 'hold', reason, by_call, '')
        return 'ok' if self.db is not None else None

    def bbs_hold_by_hand(self, bid: str, by_call: str = '', via: str = '', now=None) -> tuple:
        """ BBS-295 (b, KOORDINATION>BBS-HOLD-FREIGABE): the sysop holds a mail by hand while a forward of it is
            still open. ONE transaction - the check for a running offer and the delete see the same rows, a forward
            run that starts in between finds no open row any more (or this call finds its 'SW' and changes nothing):
            - its pms_fwd_q rows with an open flag (HOLD_HAND_OPEN): none -> ('no_open', []); one of them 'SW' (an
              offer runs) -> ('running', []), nothing changed
            - the incoming copy (pms_in_msg '$' / 'S+', as bbs_hold_by_bid): none -> ('not_in_box', []); held
              already or another state -> (that flag, [])
            - else the open rows are DELETED (with 'DL' the FWDID would stay and the routing after a release would
              never queue it again for that partner - bbs_insert_msg_to_fwd); sent rows stay, so a partner that has
              the mail does not get it twice. The mail -> 'H', reason 'by_hand', a 'hold' log entry per copy and an
              'unqueue' entry per deleted row (reason '<partner>:<flag>').
            Returns ('ok', [(partner, flag), ...]); (None, []) for an empty BID or a DB without the hold tables.
            ValueError for an unknown via. """
        bid = str(bid or '').strip()[:HOLD_BID_MAX]
        via = str(via or '').upper()
        if via not in HOLD_VIA:
            raise ValueError(f"bbs_hold_by_hand: unknown via {via!r}")
        if not bid or not self._hold_tables():
            return None, []
        by_call = str(by_call or '').strip().upper()[:HOLD_CALL_MAX]
        now = time.time() if now is None else float(now)
        open_str, open_data = self._in_list(list(HOLD_HAND_OPEN))
        with self.transaction():
            rows = self._run(f"SELECT FWDID, fwd_bbs_call, flag FROM pms_fwd_q WHERE BID = %s AND flag IN {open_str} "
                             "ORDER BY FWDID;", (bid,) + tuple(open_data)) or []
            if not rows:
                return 'no_open', []
            if any(str(r[2]) == HOLD_HAND_RUNNING for r in rows):
                return 'running', []
            mails = self._run("SELECT MSGID, flag FROM pms_in_msg WHERE BID = %s ORDER BY MSGID;", (bid,)) or []
            if not mails:
                return 'not_in_box', []
            open_ids = [m[0] for m in mails if m[1] in HOLD_BY_BID_FROM]
            if not open_ids:
                return str(mails[-1][1] or ''), []
            gone = [(str(r[1] or ''), str(r[2] or '')) for r in rows]
            id_str, id_data = self._in_list([r[0] for r in rows])
            del_str, del_data = self._in_list([f for f in HOLD_HAND_OPEN if f != HOLD_HAND_RUNNING])
            self._run(f"DELETE FROM pms_fwd_q WHERE FWDID IN {id_str} AND flag IN {del_str};",
                      tuple(id_data) + tuple(del_data), commit=True)
            id_str, id_data = self._in_list(open_ids)
            self._run(f"UPDATE pms_in_msg SET flag = 'H' WHERE MSGID IN {id_str};", id_data, commit=True)
            for msgid in open_ids:
                self._run("DELETE FROM pms_in_hold WHERE MSGID = %s;", (msgid,), commit=True)
                self._run("INSERT INTO pms_in_hold (MSGID, BID, reason, ts) VALUES (%s, %s, %s, %s);",
                          (msgid, bid, HOLD_HAND_REASON, now), commit=True)
                self._hold_log(now, bid, msgid, 'hold', HOLD_HAND_REASON, by_call, via)
            for partner, flag in gone:
                self._hold_log(now, bid, open_ids[0], 'unqueue', f'{partner}:{flag}'[:HOLD_REASON_MAX], by_call, via)
        return ('ok', gone) if self.db is not None else (None, [])

    def bbs_trash_apply(self, bids, action: str, by_call: str = '', via: str = '', now=None) -> list:
        """
        R43: trash (any flag but 'DL'/'H' -> 'DL', the flag before is the log reason) or untrash ('DL' -> that flag,
        only if the last log entry of the BID is 'trash'). Never deletes a row. One transaction, one log entry per
        changed mail, like bbs_hold_apply. Returns the BIDs really changed, in the given order; [] if the DB is off.
        ValueError for an unknown action or via.
        """
        if action not in TRASH_ACTIONS:
            raise ValueError(f"bbs_trash_apply: unknown action {action!r}")
        via = str(via or '').upper()
        if via not in HOLD_VIA:
            raise ValueError(f"bbs_trash_apply: unknown via {via!r}")
        by_call = str(by_call or '').strip().upper()[:HOLD_CALL_MAX]
        wanted = []
        for bid in bids or ():
            bid = str(bid or '').strip()[:HOLD_BID_MAX]
            if bid and bid not in wanted:
                wanted.append(bid)
        if not wanted or not self._hold_tables():
            return []
        now = time.time() if now is None else float(now)
        skip_marks, skip_data = self._in_list(list(TRASH_SKIP_FLAGS))
        changed = []
        with self.transaction():
            for bid in wanted:
                if action == 'trash':
                    rows = self._run(f"SELECT MSGID, flag FROM pms_in_msg WHERE BID = %s AND flag NOT IN {skip_marks} "
                                     "ORDER BY MSGID;", (bid,) + tuple(skip_data))
                    todo = [(msgid, str(flag or '')[:HOLD_REASON_MAX], TRASH_FLAG, str(flag or ''))
                            for msgid, flag in rows or ()]
                else:
                    last = self._run("SELECT action FROM pms_hold_log WHERE bid = %s ORDER BY id DESC LIMIT 1;",
                                     (bid,))
                    if not last or last[0][0] != 'trash':
                        continue
                    rows = self._run("SELECT m.MSGID, (SELECT l.reason FROM pms_hold_log l WHERE l.bid = m.BID AND "
                                     "l.msgid = m.MSGID AND l.action = 'trash' ORDER BY l.id DESC LIMIT 1) "
                                     "FROM pms_in_msg m WHERE m.BID = %s AND m.flag = %s ORDER BY m.MSGID;",
                                     (bid, TRASH_FLAG))
                    todo = [(msgid, str(flag), str(flag), TRASH_FLAG) for msgid, flag in rows or () if flag]
                if not todo:
                    continue
                for msgid, reason, flag_to, flag_from in todo:
                    # the lock of the transaction keeps a second caller out between the SELECT and this UPDATE
                    self._run("UPDATE pms_in_msg SET flag = %s WHERE MSGID = %s AND flag = %s;",
                              (flag_to, msgid, flag_from), commit=True)
                    self._hold_log(now, bid, msgid, action, reason, by_call, via)
                changed.append(bid)
        return changed if self.db is not None else []

    def bbs_hold_log_prune(self, days=HOLD_LOG_KEEP_DAYS, now=None, should_stop=None):
        """
        Deletes log entries older than `days` (0 = nothing) in portions of HOLD_PRUNE_CHUNK, and the reason rows of
        mails that no longer exist. Called by the night job (db_maint_cfg.bbs_hold_log_keep_days). Returns the number
        of log rows deleted, None if the DB is off. should_stop() is checked between the portions.
        """
        days = hold_log_keep_days(days)
        if not self._hold_tables():
            return None
        if not days:
            return 0
        cutoff = (time.time() if now is None else float(now)) - days * 86400
        deleted = 0
        while not (should_stop and should_stop()):
            rows = self._run("SELECT id FROM pms_hold_log WHERE ts < %s ORDER BY ts, id LIMIT %s;",
                             (cutoff, HOLD_PRUNE_CHUNK))
            if not rows:
                break
            ids = [r[0] for r in rows]
            marks, data = self._in_list(ids)
            self._run(f"DELETE FROM pms_hold_log WHERE id IN {marks};", data, commit=True)
            deleted += len(ids)
            if len(ids) < HOLD_PRUNE_CHUNK:
                break
            self._pace(should_stop)         # R44: the WAL is copied back before the next portion
        self._run("DELETE FROM pms_in_hold WHERE MSGID NOT IN (SELECT MSGID FROM pms_in_msg);", commit=True)
        return deleted if self.db is not None else None
