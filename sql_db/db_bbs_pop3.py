"""
POP3 maildrop of the BBS (KOORDINATION>BBS-126, doc/protokolle/bbs_pop3.md 3.3-3.5). Mixed into SQL_Database.

The maildrop of a call: pms_in_msg rows typ 'P' to the base call or one of its SSIDs, flag not in exclude_flags,
optional without a mark (dele_mode 'read': the POP3-own mark). Oldest first by MSGID.

Return values tell 'database off' (None) from 'nothing there' ([] / ()): POP3 answers -ERR [SYS/TEMP] for the
first, the normal answer for the second.
"""
import time
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT
from sql_db.db_bbs_mark import mark_exists_sql

POP3_MARK = 'pop3_done'
POP3_LIST_MAX = 5000
POP3_COLS = "MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject, header, msg, time, rx_time"


class DBOff(Exception):
    """ the database went away inside an UPDATE: rolled back """


class BbsPop3DBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list, transaction). """

    def _pop3_where(self, call, exclude_flags, without_mark) -> tuple:
        base = str(call or '').strip().upper().split('-')[0]
        where = ["typ = %s", "(to_call = %s OR (to_call >= %s AND to_call < %s))"]
        args = ['P', base, base + '-', base + '.']
        flags = tuple(exclude_flags or ())
        if flags:
            marks, data = self._in_list(flags)
            where.append(f"flag NOT IN {marks}")
            args += list(data)
        if without_mark:
            where.append(mark_exists_sql(True))
            args.append(str(without_mark))
        return where, args

    def bbs_pop3_list(self, call, exclude_flags=('DL', 'H'), without_mark=None, limit=500):
        """ -> (total, [(MSGID, BID), ...] oldest first, at most limit) or None if the DB is off """
        if not str(call or '').strip():
            return 0, []
        limit = max(1, min(POP3_LIST_MAX, int(limit)))
        where, args = self._pop3_where(call, exclude_flags, without_mark)
        cond = ' AND '.join(where)
        total = self._run(f"SELECT COUNT(*) FROM pms_in_msg WHERE {cond};", tuple(args))
        rows = self._run(f"SELECT MSGID, BID FROM pms_in_msg WHERE {cond} ORDER BY MSGID LIMIT %s;",
                         tuple(args) + (limit,))
        if total is None or rows is None:
            return None
        return int(total[0][0]) if total else 0, [(int(r[0]), str(r[1] or '')) for r in rows]

    def bbs_pop3_get(self, msg_id, call, exclude_flags=('DL', 'H')):
        """ one mail of the maildrop: the POP3_COLS tuple, () if it is no longer there, None if the DB is off """
        where, args = self._pop3_where(call, exclude_flags, None)
        where.insert(0, "MSGID = %s")
        args.insert(0, int(msg_id))
        rows = self._run(f"SELECT {POP3_COLS} FROM pms_in_msg WHERE {' AND '.join(where)};", tuple(args))
        if rows is None:
            return None
        return tuple(rows[0]) if rows else ()

    def bbs_pop3_set_read(self, msg_id) -> bool:
        """ RETR: new = 0 at once (like reading at the BOX). False if the DB is off. """
        return self._run("UPDATE pms_in_msg SET new = 0 WHERE MSGID = %s;", (int(msg_id),), commit=True) is not None

    def bbs_pop3_update(self, rows, call: str, mode: str = 'trash', now=None, trash_apply=None) -> list:
        """
        UPDATE state (QUIT): rows [(MSGID, BID), ...] marked with DELE. 'trash': flag DL through bbs_trash_apply
        (via 'POP3', trash log), 'read': the mark POP3_MARK; both set read. One transaction: everything or
        nothing. -> the BIDs really changed. Raises DBOff (rolled back) if the DB went away, ValueError for a
        wrong mode. trash_apply: the bbs_trash_apply to use (default: this object's; the maildrop gives the one
        of the DB object it holds).
        """
        if mode not in ('trash', 'read'):
            raise ValueError(f'bbs_pop3_update: unknown mode {mode!r}')
        rows = [(int(m), str(b or '')) for m, b in rows or () if b]
        if not rows:
            return []
        call = str(call or '').strip().upper()
        if mode == 'trash' and not self._hold_tables():     # outside the transaction (CREATE TABLE commits)
            raise DBOff('trash tables missing')
        with self.transaction():
            if mode == 'trash':
                changed = (trash_apply or self.bbs_trash_apply)([b for _m, b in rows], 'trash', by_call=call,
                                                                via='POP3', now=time.time() if now is None else now)
            else:
                ts = datetime.now().strftime(SQL_TIME_FORMAT)
                changed = []
                for msg_id, bid in rows:
                    if self._run(f"{self._insert_ignore()} pms_in_mark (MSGID, BID, mark, ts) VALUES (%s, %s, %s, %s);",
                                 (msg_id, bid, POP3_MARK, ts), commit=True) is None:
                        raise DBOff('mark')
                    changed.append(bid)
            for msg_id, _bid in rows:
                if self._run("UPDATE pms_in_msg SET new = 0 WHERE MSGID = %s;", (msg_id,), commit=True) is None:
                    raise DBOff('read')
        return changed
