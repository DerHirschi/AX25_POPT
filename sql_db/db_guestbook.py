"""
Guestbook of the node CLI (DEV-CLI, SKIZZE_SHOUTBOX; DB part DEV-DB, CLI>DB-1).

Table cli_guestbook (id, ts, call, text). ts is fixed text 'YYYY-MM-DD HH:MM:SS' on SQLite and MySQL (like
ConnHistory: sorts as text, the same value comes back on both backends). call is stored upper case, text is
cut to GB_TEXT_MAX characters. The table is created at the first use (check_tables_exists('guestbook')), so
PoPT's start needs no change.

Pinned entries (R82, KOORDINATION>DB-52, user wish: keep an entry for good): column pinned (0/1, DEFAULT 0, last
column), added to an older table by gb_migrate_columns (with the A10 migration backup first). The trim after gb_add
never deletes a pinned entry and keep counts only the entries not pinned: else pinned entries would eat the places
of the running ones (50 pinned with keep 50 would delete every new entry at once). In their place at most
GB_PIN_MAX entries are pinned, so the table stays at most keep + GB_PIN_MAX rows. gb_delete deletes a pinned entry
too (an explicit delete by the sysop). No migration possible (no backup): the guestbook works on without pins.
Way back: 2.127.99 reads and writes a table with the column (named columns, the DEFAULT fills it), but its trim
counts and deletes pinned entries like any other.

Errors: None/False when the DB is off, sql_Error classes on SQL errors; the CLI answers ' # Not available'.
"""
from datetime import datetime

GB_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
GB_CALL_MAX = 10
GB_TEXT_MAX = 140
GB_KEEP = 50                # factory: entries kept after gb_add
GB_PIN_MAX = 50             # R82: at most this many pinned entries (not counted in keep)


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
    _gb_pin_have = None         # R82: cli_guestbook has the column pinned (None: not checked yet)

    def _gb_table(self) -> bool:
        """ Creates the table at the first use. False if the DB is off. """
        if not self._gb_ready:
            if self.db is None:
                return False
            self.check_tables_exists('guestbook')
            self._gb_ready = True
        return True

    def _gb_columns(self) -> set:
        if self.MYSQL:
            ret = self._run("SELECT column_name FROM information_schema.columns WHERE table_schema = DATABASE() "
                            "AND table_name = %s;", ('cli_guestbook',))
            return {str(r[0]) for r in ret or ()}
        return {str(r[1]) for r in self._run("PRAGMA table_info(cli_guestbook);") or ()}

    def gb_migrate_columns(self) -> list:
        """ R82: adds pinned to an older cli_guestbook (ALTER TABLE ADD COLUMN, DEFAULT 0, at the end) after the
            migration backup. Returns the columns added; a second call adds nothing. Called by
            check_tables_exists('guestbook'). """
        self._gb_pin_have = None
        have = self._gb_columns()
        if not have or 'pinned' in have:
            return []                       # DB off, or created / migrated with the column
        if not self._before_migration('cli_guestbook.pinned'):
            return []                       # no backup: nothing changed, tried again at the next start
        self._run("ALTER TABLE cli_guestbook ADD COLUMN `pinned` "
                  f"{'TINYINT' if self.MYSQL else 'INTEGER'} NOT NULL DEFAULT 0;", commit=True)
        self._gb_pin_have = None
        return ['cli_guestbook.pinned']

    def _gb_pins(self) -> bool:
        """ The table has the column pinned (cached). False only if its migration was skipped (no backup). """
        if self._gb_pin_have is None:
            self._gb_pin_have = 'pinned' in self._gb_columns()
        return self._gb_pin_have

    def _gb_pinned_count(self) -> int:
        ret = self._send_query("SELECT COUNT(*) FROM cli_guestbook WHERE pinned = 1;")
        return int(ret[0][0]) if ret else 0

    def gb_add(self, call, text, ts, keep=GB_KEEP, pinned=False):
        """
        One entry; afterwards only the newest keep entries not pinned stay (by ts, then id); pinned entries always
        stay. Returns the new id; None if the DB is off. keep < 1: nothing is deleted.
        pinned (R82, the sysop's own entry kept for good; the caller sets call, e.g. the sysop's call): the entry
        is pinned at once; ValueError when GB_PIN_MAX entries are pinned already or the table has no pins (then
        nothing is written).
        """
        if not self._gb_table():
            return None
        row = (_gb_time(ts), _gb_call(call), str(text or '')[:GB_TEXT_MAX])
        with self.transaction():
            pins = self._gb_pins()
            if pinned:
                if not pins:
                    raise ValueError("Guestbook: no pins (cli_guestbook.pinned missing)")
                if self._gb_pinned_count() >= GB_PIN_MAX:
                    raise ValueError(f"Guestbook: already {GB_PIN_MAX} pinned entries")
                new_id = self._insert("INSERT INTO cli_guestbook (ts, `call`, text, pinned) "
                                      "VALUES (%s, %s, %s, 1);", row)
            else:
                new_id = self._insert("INSERT INTO cli_guestbook (ts, `call`, text) VALUES (%s, %s, %s);", row)
            keep = int(keep or 0)
            if new_id and keep > 0:
                # the oldest entry that stays; everything older goes (portable: no LIMIT inside IN)
                only = "WHERE pinned = 0 " if pins else ""
                last = self._send_query_bin(f"SELECT ts, id FROM cli_guestbook {only}ORDER BY ts DESC, id DESC "
                                            "LIMIT 1 OFFSET %s;", (keep - 1,))
                if last:
                    cond = "pinned = 0 AND " if pins else ""
                    self._commit_query_bin(f"DELETE FROM cli_guestbook WHERE {cond}(ts < %s OR (ts = %s AND id < %s));",
                                           (last[0][0], last[0][0], last[0][1]))
        return new_id

    def gb_pin(self, entry_id, on=True) -> bool:
        """ R82: pins (on) or unpins an entry. True if the entry is there and has the state now (also when it had
            it already); False if not there, GB_PIN_MAX others are pinned, the table has no pins or the DB is off.
            An unpinned entry is trimmed again at the next gb_add when it is older than the newest keep. """
        if not self._gb_table():
            return False
        entry_id = int(entry_id)
        want = 1 if on else 0
        with self.transaction():
            if not self._gb_pins():
                return False
            found = self._send_query_bin("SELECT pinned FROM cli_guestbook WHERE id = %s;", (entry_id,))
            if not found:
                return False
            if int(found[0][0] or 0) == want:
                return self.db is not None
            if want and self._gb_pinned_count() >= GB_PIN_MAX:
                return False
            self._commit_query_bin("UPDATE cli_guestbook SET pinned = %s WHERE id = %s;", (want, entry_id))
        return self.db is not None

    def gb_list_ex(self, limit=10) -> list:
        """ R82: [(id, ts, call, text, pinned)], newest first, pinned as bool; [] if the DB is off. gb_list keeps
            its 4-tuple (the CLI unpacks it). """
        if not self._gb_table():
            return []
        col = "pinned" if self._gb_pins() else "0"
        rows = self._send_query_bin(f"SELECT id, ts, `call`, text, {col} FROM cli_guestbook "
                                    "ORDER BY ts DESC, id DESC LIMIT %s;", (max(0, int(limit)),))
        return [(int(r[0]), str(r[1]), str(r[2]), str(r[3]), bool(int(r[4] or 0))) for r in rows or ()]

    def gb_pinned_total(self):
        """ R82: number of pinned entries (for the GUI: room left up to GB_PIN_MAX); None if the DB is off. """
        if not self._gb_table():
            return None
        return self._gb_pinned_count() if self._gb_pins() else 0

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
