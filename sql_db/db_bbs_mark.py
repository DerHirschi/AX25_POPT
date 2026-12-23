"""
User marks of the message center (PRIO 86, BBS>DB-25): table pms_mark (BID, mark, ts), one row per mail and mark.

Marks are single letters chosen by the caller (DEV-BBS: I = important, A = archived, R = answered); their meaning
stays there. The table is created with the bbs group; older PoPT versions do not know it and leave it alone.
Pages and counts filter on it via bbs_web_in_page/_count(marked=, unmarked=); a hard delete of an incoming mail
(bbs_trash_in_msg_by_MID) removes its marks. Bound values only (B-0047).
"""
from datetime import datetime

from cfg.constant import SQL_TIME_FORMAT

MARK_GET_MAX = 100              # BIDs per bbs_mark_get call


def _str(value) -> str:
    if isinstance(value, (bytes, bytearray)):
        return bytes(value).decode('utf-8', 'replace')
    return str(value)


class BbsMarkDBMixin:
    """ Mixed into SQL_Database (DBBase: _run, _in_list, _insert_ignore). """

    def bbs_mark_set(self, bid, mark, on=True) -> bool:
        """ Set (on) or remove one mark of a mail; setting twice keeps one row. False for an empty BID, a mark
            that is not one character, or when the DB is off. """
        bid, mark = _str(bid or ''), _str(mark or '')
        if not bid or len(mark) != 1:
            return False
        if on:
            ret = self._run(f"{self._insert_ignore()} pms_mark (BID, mark, ts) VALUES (%s, %s, %s);",
                            (bid, mark, datetime.now().strftime(SQL_TIME_FORMAT)), commit=True)
        else:
            ret = self._run("DELETE FROM pms_mark WHERE BID = %s AND mark = %s;", (bid, mark), commit=True)
        return ret is not None

    def bbs_mark_get(self, bids) -> dict:
        """ {bid: 'AI'} for the given BIDs (marks sorted, '' for a BID without marks); at most MARK_GET_MAX BIDs,
            more raise ValueError. {} if the DB is off. """
        bids = list(dict.fromkeys(_str(b) for b in (bids or ()) if b))
        if len(bids) > MARK_GET_MAX:
            raise ValueError(f"bbs_mark_get: at most {MARK_GET_MAX} BIDs per call")
        if not bids:
            return {}
        placeholders, data = self._in_list(bids)
        ret = self._run(f"SELECT BID, mark FROM pms_mark WHERE BID IN {placeholders} ORDER BY BID, mark;", data)
        if ret is None:
            return {}
        out = {b: '' for b in bids}
        for bid, mark in ret:
            bid = _str(bid)
            if bid in out:
                out[bid] += _str(mark)
        return out

    def bbs_set_in_msg_new(self, bid, new) -> bool:
        """ Mark an incoming mail as unread (new true) or read (new false). False if the DB is off. """
        if not bid:
            return False
        ret = self._run("UPDATE pms_in_msg SET new = %s WHERE BID = %s;", (1 if new else 0, _str(bid)), commit=True)
        return ret is not None
