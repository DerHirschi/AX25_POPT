# Frozen copy of sql_db/db_guestbook.py and the SQLite DDL of cli_guestbook of PoPT 2.127.99 (ed934cb3e, VER
# 2.127.99 R80), for tests/test_db_guestbook_pin.py (way back, KOORDINATION>DB-52). Never change it.
"""
Guestbook of the node CLI (DEV-CLI, SKIZZE_SHOUTBOX; DB part DEV-DB, CLI>DB-1).

Table cli_guestbook (id, ts, call, text). ts is fixed text 'YYYY-MM-DD HH:MM:SS' on SQLite and MySQL (like
ConnHistory: sorts as text, the same value comes back on both backends). call is stored upper case, text is
cut to GB_TEXT_MAX characters. The table is created at the first use (check_tables_exists('guestbook')), so
PoPT's start needs no change.

Errors: None/False when the DB is off, sql_Error classes on SQL errors; the CLI answers ' # Not available'.
"""
from datetime import datetime

GB_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
GB_CALL_MAX = 10
GB_TEXT_MAX = 140
GB_KEEP = 50                # factory: entries kept after gb_add


def _gb_time(value) -> str:
    """ datetime or time text -> stored text; ValueError if it cannot be read. """
    if isinstance(value, datetime):
        return value.strftime(GB_TIME_FORMAT)
    text = str(value or '').strip()
    try:
        return datetime.strptime(text[:19], GB_TIME_FORMAT).strftime(GB_TIME_FORMAT)
    except ValueError:
        raise ValueError(f"Guestbook: unreadable time {value!r}") from None


def _gb_call(call) -> str:
    return str(call or '').strip().upper()[:GB_CALL_MAX]


class GuestbookDBMixin:
    """ Methods of SQL_Database for the table cli_guestbook (uses _run/_insert/transaction of DBBase). """

    _gb_ready = False

    def _gb_table(self) -> bool:
        """ Creates the table at the first use. False if the DB is off. """
        if not self._gb_ready:
            if self.db is None:
                return False
            self.check_tables_exists('guestbook')
            self._gb_ready = True
        return True

    def gb_add(self, call, text, ts, keep=GB_KEEP):
        """
        One entry; afterwards only the newest keep entries stay (by ts, then id). Returns the new id;
        None if the DB is off. keep < 1: nothing is deleted.
        """
        if not self._gb_table():
            return None
        row = (_gb_time(ts), _gb_call(call), str(text or '')[:GB_TEXT_MAX])
        with self.transaction():
            new_id = self._insert("INSERT INTO cli_guestbook (ts, `call`, text) VALUES (%s, %s, %s);", row)
            keep = int(keep or 0)
            if new_id and keep > 0:
                # the oldest entry that stays; everything older goes (portable: no LIMIT inside IN)
                last = self._send_query_bin("SELECT ts, id FROM cli_guestbook ORDER BY ts DESC, id DESC "
                                            "LIMIT 1 OFFSET %s;", (keep - 1,))
                if last:
                    self._commit_query_bin("DELETE FROM cli_guestbook WHERE ts < %s OR (ts = %s AND id < %s);",
                                           (last[0][0], last[0][0], last[0][1]))
        return new_id

    def gb_list(self, limit=10) -> list:
        """ [(id, ts, call, text)], newest first; [] if the DB is off. """
        if not self._gb_table():
            return []
        rows = self._send_query_bin("SELECT id, ts, `call`, text FROM cli_guestbook ORDER BY ts DESC, id DESC "
                                    "LIMIT %s;", (max(0, int(limit)),))
        return [(int(r[0]), str(r[1]), str(r[2]), str(r[3])) for r in rows or ()]

    def gb_total(self):
        """ Number of entries; None if the DB is off. """
        if not self._gb_table():
            return None
        ret = self._send_query("SELECT COUNT(*) FROM cli_guestbook;")
        return int(ret[0][0]) if ret else None

    def gb_count(self, call, since):
        """ Entries of call with ts >= since (flood limit); None if the DB is off. """
        if not self._gb_table():
            return None
        ret = self._send_query_bin("SELECT COUNT(*) FROM cli_guestbook WHERE `call` = %s AND ts >= %s;",
                                   (_gb_call(call), _gb_time(since)))
        return int(ret[0][0]) if ret else None

    def gb_delete(self, entry_id) -> bool:
        """ True if the entry was there and is deleted; False if not there or the DB is off. """
        if not self._gb_table():
            return False
        entry_id = int(entry_id)
        with self.transaction():
            found = self._send_query_bin("SELECT COUNT(*) FROM cli_guestbook WHERE id = %s;", (entry_id,))
            if not found or not int(found[0][0]):
                return False
            self._commit_query_bin("DELETE FROM cli_guestbook WHERE id = %s;", (entry_id,))
        return self.db is not None


# sql_db/sql_str.py of 2.127.99
SQLITE_CREATE_GUESTBOOK_TAB = ("CREATE TABLE IF NOT EXISTS cli_guestbook (\n"
                    "	`id` INTEGER PRIMARY KEY AUTOINCREMENT,\n"
                    "	`ts` varchar(19) NOT NULL,\n"
                    "	`call` varchar(10) NOT NULL,\n"
                    "	`text` varchar(140) NOT NULL\n"
                    ");")
