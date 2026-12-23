"""
Message center marks (PRIO 86, BBS>DB-27) on the existing table pms_in_mark (R37: MSGID, BID, mark, ts,
PK (MSGID, mark)): no schema change. DEV-BBS stores its center marks with a prefix ('MC:I' important, 'MC:A'
archived, later 'MC:R' answered) next to the PF_HEARD: marks; the meaning stays there.

bbs_add_in_marks / bbs_get_in_marks (db_main) set and read the marks of one mail; this adds removing one mark,
reading the marks of a page of BIDs, read/unread and the template flag of an own mail. Pages, counts and the
search filter on a mark via marked= / unmarked= (EXISTS on the primary key). A hard delete
(bbs_trash_in_msg_by_MID) already removes the marks. Bound values only (B-0047).
"""
MARKS_FOR_MAX = 100             # BIDs per bbs_get_in_marks_for call
OUT_FLAGS_SETTABLE = ('E', 'VL')    # draft / template (BBS>DB-27)


def _str(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('utf-8', 'replace')
    return str(value)


def mark_exists_sql(neg: bool) -> str:
    """ (NOT) EXISTS on pms_in_mark for the current pms_in_msg row, one placeholder (the mark). """
    return (("NOT " if neg else "")
            + "EXISTS (SELECT 1 FROM pms_in_mark k WHERE k.MSGID = pms_in_msg.MSGID AND k.mark = %s)")


class BbsMarkDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list). """

    def bbs_del_in_mark(self, bid, mark) -> bool:
        """ Remove one mark of an incoming mail by its BID (counterpart of bbs_add_in_marks). Removing a mark that
            is not there is no error. False for an empty BID or mark, or when the DB is off. """
        bid, mark = _str(bid or ''), _str(mark or '')
        if not bid or not mark:
            return False
        ret = self._run("DELETE FROM pms_in_mark WHERE BID = %s AND mark = %s;", (bid, mark[:30]), commit=True)
        return ret is not None

    def bbs_get_in_marks_for(self, bids) -> dict:
        """ {bid: [marks, sorted]} for the given BIDs ([] for a BID without marks); at most MARKS_FOR_MAX BIDs,
            more raise ValueError. {} if the DB is off. """
        bids = list(dict.fromkeys(_str(b) for b in (bids or ()) if b))
        if len(bids) > MARKS_FOR_MAX:
            raise ValueError(f"bbs_get_in_marks_for: at most {MARKS_FOR_MAX} BIDs per call")
        if not bids:
            return {}
        placeholders, data = self._in_list(bids)
        ret = self._run(f"SELECT BID, mark FROM pms_in_mark WHERE BID IN {placeholders} ORDER BY BID, mark;", data)
        if ret is None:
            return {}
        out = {b: [] for b in bids}
        for bid, mark in ret:
            bid = _str(bid)
            if bid in out:
                out[bid].append(_str(mark))
        return out

    def bbs_set_in_msg_new(self, bid, new) -> bool:
        """ Mark an incoming mail as unread (new true) or read (new false). False if the DB is off. """
        if not bid:
            return False
        ret = self._run("UPDATE pms_in_msg SET new = %s WHERE BID = %s;", (1 if new else 0, _str(bid)), commit=True)
        return ret is not None

    def bbs_set_out_flag_by_MID(self, mid, flag) -> bool:
        """ Flag of an own mail (pms_out_msg): only between draft 'E' and template 'VL', so a mail in the forward
            is never touched. False for another flag, a mail with another flag, or when the DB is off. """
        flag = _str(flag or '')
        if flag not in OUT_FLAGS_SETTABLE:
            return False
        marks, data = self._in_list(OUT_FLAGS_SETTABLE)
        ret = self._run(f"UPDATE pms_out_msg SET flag = %s WHERE MID = %s AND flag IN {marks};",
                        (flag, int(mid)) + data, commit=True)
        if ret is None:
            return False
        check = self._run("SELECT flag FROM pms_out_msg WHERE MID = %s;", (int(mid),))
        return bool(check) and _str(check[0][0]) == flag
