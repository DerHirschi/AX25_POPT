"""
Read-only BBS queries for callers outside the BBS core (MAIL beacon, BBS-Web facade).

Short queries with bound values only (B-0047); the meaning of flags, types and calls stays with the
callers (DEV-BBS, DEV-Web): they pass the values. Lists of values go through _in_list(); an empty
exclude list excludes nothing.
"""
from datetime import datetime, timedelta

from cfg.constant import SQL_TIME_FORMAT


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
