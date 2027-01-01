"""
Read-only BBS queries for callers outside the BBS core (MAIL beacon, BBS-Web facade).

Short queries with bound values only (B-0047); the meaning of flags, types and calls stays with the
callers (DEV-BBS, DEV-Web): they pass the values. Lists of values go through _in_list(); an empty
exclude list excludes nothing.
"""
from datetime import datetime, timedelta

from cfg.constant import SQL_TIME_FORMAT
from sql_db.db_bbs_mark import mark_exists_sql

WEB_DEFAULT_LIMIT = 50
WEB_MAX_LIMIT = 100             # pages stay short: the DB lock is shared with the forward
WEB_MAX_RUBRICS = 500
_WEB_IN_COLS = "MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject, size, time, rx_time, new"


class BbsReadDBMixin:
    """ Mixed into SQL_Database (DBBase: _send_query_bin, _in_list). """

    def _not_in(self, column: str, values) -> tuple:
        """ ("column NOT IN (...)", values), or ('', ()) for an empty list (NOT IN (NULL) would match nothing). """
        values = tuple(values or ())
        if not values:
            return '', ()
        placeholders, data = self._in_list(values)
        return f"{column} NOT IN {placeholders}", data

    # --- MAIL beacon (BBS>DB-8) ---------------------------------------------------------------------

    def bbs_get_new_pn_calls(self, max_age_days: int = 7, own_bbs=None, exclude_flags=('DL', 'H'),
                             exclude_calls=('WP',), now=None) -> list:
        """
        Sorted to_calls with an unread PN (typ 'P', new=1) received within max_age_days, flag not in
        exclude_flags, to_call not in exclude_calls. own_bbs: only mails for this BBS or without to_bbs
        (None: every to_bbs). Calls only, no text. [] if the DB is off.
        """
        since = ((now or datetime.now()) - timedelta(days=max(0, int(max_age_days)))).strftime(SQL_TIME_FORMAT)
        where, args = ["typ = %s", "new = 1", "rx_time >= %s"], ['P', since]
        for column, values in (('flag', exclude_flags), ('to_call', exclude_calls)):
            clause, data = self._not_in(column, values)
            if clause:
                where.append(clause)
                args += list(data)
        if own_bbs is not None:
            where.append("(to_bbs = %s OR to_bbs = '' OR to_bbs IS NULL)")
            args.append(str(own_bbs))
        ret = self._send_query_bin(f"SELECT DISTINCT to_call FROM pms_in_msg WHERE {' AND '.join(where)} "
                                   f"ORDER BY to_call;", tuple(args))
        return [row[0] for row in ret or []]

    def bbs_count_active(self, exclude_flags=('DL',)) -> int:
        """ Number of mails in pms_in_msg whose flag is not in exclude_flags ($N of the beacon). 0 if the DB is off. """
        clause, data = self._not_in('flag', exclude_flags)
        query = "SELECT COUNT(*) FROM pms_in_msg" + (f" WHERE {clause};" if clause else ";")
        ret = self._send_query_bin(query, data)
        return int(ret[0][0]) if ret else 0

    # --- BBS-Web pages (WEB>DB-1/-2/-3, keyset over the ID, newest first) ----------------------------

    def _web_limit(self, limit, maximum=WEB_MAX_LIMIT) -> int:
        try:
            return max(1, min(maximum, int(limit)))
        except (TypeError, ValueError):
            return WEB_DEFAULT_LIMIT

    def _subject_text(self) -> str:
        """ subject is stored as bytes (B0.11): compare it as text. """
        return "CAST(subject AS CHAR)" if self.MYSQL else "CAST(subject AS TEXT)"

    def _web_in_where(self, typ, to_call, subject_like, exclude_flags, new_only=False, marked=None,
                      unmarked=None) -> tuple:
        where, args = ["typ = %s"], [str(typ)]
        if to_call is not None:
            where.append("to_call = %s")
            args.append(str(to_call))
        if subject_like:
            text = str(subject_like)
            where.append(f"{self._subject_text()} LIKE %s ESCAPE '!'")
            args.append('%' + text.replace('!', '!!').replace('%', '!%').replace('_', '!_') + '%')
        clause, data = self._not_in('flag', exclude_flags)
        if clause:
            where.append(clause)
            args += list(data)
        if new_only:
            where.append("new = 1")
        # message center marks (PRIO 86, pms_in_mark): only mails with / without this mark
        for mark, neg in ((marked, False), (unmarked, True)):
            if mark is not None:
                where.append(mark_exists_sql(neg))
                args.append(str(mark))
        return where, args

    def bbs_web_in_page(self, typ, to_call=None, subject_like=None, exclude_flags=(), before_id=None,
                        limit=WEB_DEFAULT_LIMIT, marked=None, unmarked=None) -> list:
        """
        Mails of pms_in_msg, newest first by MSGID: [(MSGID, BID, from_call, from_bbs, to_call, to_bbs, subject,
        size, time, rx_time, new), ...]. to_call: exact (PN: the base call; BL: the rubric), None = all.
        subject_like: part of the subject, plain text (wildcards are escaped). before_id: MSGID of the last row
        of the previous page. limit 1..100. marked / unmarked: only mails with / without this mark of
        pms_in_mark (e.g. 'MC:I'), None = no filter. [] if the DB is off.
        """
        where, args = self._web_in_where(typ, to_call, subject_like, exclude_flags, marked=marked, unmarked=unmarked)
        if before_id is not None:
            where.append("MSGID < %s")
            args.append(int(before_id))
        args.append(self._web_limit(limit))
        ret = self._send_query_bin(f"SELECT {_WEB_IN_COLS} FROM pms_in_msg WHERE {' AND '.join(where)} "
                                   f"ORDER BY MSGID DESC LIMIT %s;", tuple(args))
        return [tuple(row) for row in ret or []]

    def bbs_web_in_count(self, typ, to_call=None, subject_like=None, exclude_flags=(), new_only=False, marked=None,
                         unmarked=None) -> int:
        """ Number of mails for the same filter as bbs_web_in_page (new_only: new = 1). 0 if the DB is off. """
        where, args = self._web_in_where(typ, to_call, subject_like, exclude_flags, new_only, marked, unmarked)
        ret = self._send_query_bin(f"SELECT COUNT(*) FROM pms_in_msg WHERE {' AND '.join(where)};", tuple(args))
        return int(ret[0][0]) if ret else 0

    def bbs_web_in_set_read(self, typ, to_call=None, exclude_flags=(), marked=None, unmarked=None):
        """ 'Mark all as read' (GUI-179): new = 0 for the unread mails of the same filter as bbs_web_in_count.
            -> number of mails that were unread, None if the DB is off or the update failed. """
        where, args = self._web_in_where(typ, to_call, None, exclude_flags, True, marked, unmarked)
        count = self._send_query_bin(f"SELECT COUNT(*) FROM pms_in_msg WHERE {' AND '.join(where)};", tuple(args))
        if not count:
            return None
        count = int(count[0][0])
        if not count:
            return 0
        ret = self._run(f"UPDATE pms_in_msg SET new = 0 WHERE {' AND '.join(where)};", tuple(args), commit=True)
        return None if ret is None else count

    def bbs_web_in_get(self, msg_id, typ, to_call=None, exclude_flags=()):
        """ One mail: the columns of bbs_web_in_page plus header, msg; None if not there, filtered out or DB off. """
        where, args = self._web_in_where(typ, to_call, None, exclude_flags)
        where.insert(0, "MSGID = %s")
        args.insert(0, int(msg_id))
        ret = self._send_query_bin(f"SELECT {_WEB_IN_COLS}, header, msg FROM pms_in_msg "
                                   f"WHERE {' AND '.join(where)};", tuple(args))
        return tuple(ret[0]) if ret else None

    def bbs_web_out_page(self, from_call, exclude_flags=(), before_id=None, limit=WEB_DEFAULT_LIMIT,
                         wide=False) -> list:
        """
        Outbox of a base call (from_call with every SSID), newest first by MID:
        [(MID, BID, from_call, to_call, to_bbs, subject, time, flag), ...]; wide adds size and from_bbs as the
        9th and 10th field (BBS-295: the message center's column 'Size' and the full sender address in Drafts /
        Outbox / Sent / Templates). [] if the DB is off.
        """
        base = str(from_call).split('-')[0]
        where = ["(from_call = %s OR (from_call >= %s AND from_call < %s))"]
        args = [base, base + '-', base + '.']
        clause, data = self._not_in('flag', exclude_flags)
        if clause:
            where.append(clause)
            args += list(data)
        if before_id is not None:
            where.append("MID < %s")
            args.append(int(before_id))
        args.append(self._web_limit(limit))
        more = ', size, from_bbs' if wide else ''
        ret = self._send_query_bin(f"SELECT MID, BID, from_call, to_call, to_bbs, subject, time, flag{more} "
                                   f"FROM pms_out_msg WHERE {' AND '.join(where)} ORDER BY MID DESC LIMIT %s;", tuple(args))
        return [tuple(row) for row in ret or []]

    def bbs_web_rubrics(self, typ='B', exclude_flags=(), limit=WEB_MAX_RUBRICS) -> list:
        """ [(to_call, count), ...] sorted by to_call, at most limit (1..1000). [] if the DB is off. """
        where, args = self._web_in_where(typ, None, None, exclude_flags)
        args.append(self._web_limit(limit, 1000))
        ret = self._send_query_bin(f"SELECT to_call, COUNT(*) FROM pms_in_msg WHERE {' AND '.join(where)} "
                                   f"GROUP BY to_call ORDER BY to_call LIMIT %s;", tuple(args))
        return [(row[0], int(row[1])) for row in ret or []]
