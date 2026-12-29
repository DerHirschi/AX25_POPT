"""
NNTP news feed of the BBS (KOORDINATION>BBS-141, doc/protokolle/bbs_nntp.md 3.3-3.6). Mixed into SQL_Database.

Bulletins only: every query has typ = 'B' in its WHERE clause, so a PN is never selected, also not by its BID
(spec 6.3). A group is a rubric (to_call), the article number is the MSGID. Read only: nothing here writes.
Short queries with bound values only (B-0047); they use the index idx_pmsin_typ_to (typ, to_call, MSGID, flag).

A theme group (PRIO 163, bbs_nntp.md 3.3) is several rubrics: rubric may be a tuple, 'to_call IN (...)' with at most
NNTP_GROUPS_MAX bound values (the rubrics the group list found, never LIKE); an empty tuple selects nothing.

Return values tell 'database off' (None) from 'nothing there' ([] / ()).
"""
NNTP_COLS = "MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject, header, msg, time, rx_time"
# overview: no msg, no header - the size column and the number of CR in the text, counted by the DB in bytes
# (spec 3.6, SECURITY-280 N2); SQLite's REPLACE gives text, so it is cast back to a blob there
_OVER_BASE = "MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject, time, rx_time, size, "
_CR_MYSQL = "LENGTH(msg) - LENGTH(REPLACE(msg, X'0D', ''))"
_CR_SQLITE = "LENGTH(msg) - LENGTH(CAST(REPLACE(msg, X'0D', '') AS BLOB))"
NNTP_GROUPS_MAX = 500
NNTP_ROWS_MAX = 10000
BID_MAX = 40


class BbsNntpDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list). """

    def _nntp_over_cols(self) -> str:
        return _OVER_BASE + (_CR_MYSQL if self.MYSQL else _CR_SQLITE)

    def _nntp_where(self, rubric, exclude_flags) -> tuple:
        where, args = ["typ = %s"], ['B']
        if isinstance(rubric, (tuple, list, frozenset, set)):
            names = sorted({str(r) for r in rubric})[:NNTP_GROUPS_MAX]
            if not names:
                where.append("1 = 0")           # an empty theme group: nothing
            else:
                marks, data = self._in_list(tuple(names))
                where.append(f"to_call IN {marks}")
                args += list(data)
        elif rubric is not None:
            where.append("to_call = %s")
            args.append(str(rubric))
        flags = tuple(exclude_flags or ())
        if flags:
            marks, data = self._in_list(flags)
            where.append(f"flag NOT IN {marks}")
            args += list(data)
        return where, args

    def bbs_nntp_groups(self, exclude_flags=('DL', 'H'), limit=NNTP_GROUPS_MAX):
        """ -> [(rubric, count, low, high, first_rx_time), ...] sorted by rubric, at most limit, or None (DB off) """
        where, args = self._nntp_where(None, exclude_flags)
        limit = max(1, min(NNTP_GROUPS_MAX, int(limit)))
        rows = self._run(f"SELECT to_call, COUNT(*), MIN(MSGID), MAX(MSGID), MIN(rx_time) FROM pms_in_msg "
                         f"WHERE {' AND '.join(where)} GROUP BY to_call ORDER BY to_call LIMIT %s;",
                         tuple(args) + (limit,))
        if rows is None:
            return None
        return [(str(r[0] or ''), int(r[1]), int(r[2]), int(r[3]), r[4]) for r in rows]

    def bbs_nntp_stat(self, rubric, exclude_flags=('DL', 'H')):
        """ (count, low, high) of the visible articles of a group now (GROUP, RFC 3977 6.1.1); (0, 0, 0) if none,
        None if the DB is off """
        where, args = self._nntp_where(rubric, exclude_flags)
        rows = self._run(f"SELECT COUNT(*), MIN(MSGID), MAX(MSGID) FROM pms_in_msg WHERE {' AND '.join(where)};",
                         tuple(args))
        if rows is None:
            return None
        count, low, high = rows[0] if rows else (0, 0, 0)
        return int(count or 0), int(low or 0), int(high or 0)

    def bbs_nntp_step(self, rubric, number, forward=True, exclude_flags=('DL', 'H')):
        """ NEXT / LAST: the next higher (lower) article number of the group, 0 if there is none, None (DB off) """
        where, args = self._nntp_where(rubric, exclude_flags)
        where.append("MSGID > %s" if forward else "MSGID < %s")
        args.append(int(number))
        rows = self._run(f"SELECT {'MIN' if forward else 'MAX'}(MSGID) FROM pms_in_msg WHERE {' AND '.join(where)};",
                         tuple(args))
        if rows is None:
            return None
        return int(rows[0][0] or 0) if rows else 0

    def bbs_nntp_numbers(self, rubric, low=0, high=None, exclude_flags=('DL', 'H'), limit=NNTP_ROWS_MAX):
        """ article numbers (MSGID) of a group in low..high, ascending; of a larger range the highest limit ones
        (the newest kept, spec 3.6). None if the DB is off """
        where, args = self._nntp_where(rubric, exclude_flags)
        where.append("MSGID >= %s")
        args.append(max(0, int(low)))
        if high is not None:
            where.append("MSGID <= %s")
            args.append(int(high))
        limit = max(1, min(NNTP_ROWS_MAX, int(limit)))
        rows = self._run(f"SELECT MSGID FROM pms_in_msg WHERE {' AND '.join(where)} ORDER BY MSGID DESC LIMIT %s;",
                         tuple(args) + (limit,))
        if rows is None:
            return None
        return sorted(int(r[0]) for r in rows)

    def bbs_nntp_over(self, rubric, low=0, high=None, exclude_flags=('DL', 'H'), limit=1000):
        """ overview rows (NNTP_OVER_COLS) of a group in low..high, ascending, the newest limit ones; or None """
        where, args = self._nntp_where(rubric, exclude_flags)
        where.append("MSGID >= %s")
        args.append(max(0, int(low)))
        if high is not None:
            where.append("MSGID <= %s")
            args.append(int(high))
        limit = max(1, min(NNTP_ROWS_MAX, int(limit)))
        rows = self._run(f"SELECT {self._nntp_over_cols()} FROM pms_in_msg WHERE {' AND '.join(where)} "
                         f"ORDER BY MSGID DESC LIMIT %s;", tuple(args) + (limit,))
        if rows is None:
            return None
        return sorted((tuple(r) for r in rows), key=lambda r: int(r[0]))

    def bbs_nntp_over_bid(self, bid, exclude_flags=('DL', 'H')):
        """ the overview row of the bulletin with this BID: a tuple, () if there is none, None if the DB is off """
        bid = str(bid or '')
        if not bid or len(bid) > BID_MAX:
            return ()
        where, args = self._nntp_where(None, exclude_flags)
        where.insert(0, "BID = %s")
        args.insert(0, bid)
        rows = self._run(f"SELECT {self._nntp_over_cols()} FROM pms_in_msg WHERE {' AND '.join(where)} "
                         f"ORDER BY MSGID LIMIT 1;", tuple(args))
        if rows is None:
            return None
        return tuple(rows[0]) if rows else ()

    def bbs_nntp_get(self, msg_id, rubric=None, exclude_flags=('DL', 'H')):
        """ one bulletin (NNTP_COLS) by its number; rubric: only in this group. () if there is none, None (DB off) """
        where, args = self._nntp_where(rubric, exclude_flags)
        where.insert(0, "MSGID = %s")
        args.insert(0, int(msg_id))
        rows = self._run(f"SELECT {NNTP_COLS} FROM pms_in_msg WHERE {' AND '.join(where)};", tuple(args))
        if rows is None:
            return None
        return tuple(rows[0]) if rows else ()

    def bbs_nntp_by_bid(self, bid, exclude_flags=('DL', 'H')):
        """ one bulletin (NNTP_COLS) by its BID, a bound parameter (never LIKE); () if none, None if the DB is off """
        bid = str(bid or '')
        if not bid or len(bid) > BID_MAX:
            return ()
        where, args = self._nntp_where(None, exclude_flags)
        where.insert(0, "BID = %s")
        args.insert(0, bid)
        rows = self._run(f"SELECT {NNTP_COLS} FROM pms_in_msg WHERE {' AND '.join(where)} ORDER BY MSGID LIMIT 1;",
                         tuple(args))
        if rows is None:
            return None
        return tuple(rows[0]) if rows else ()
