"""
Size of the mail database for the sysop STATUS of the BBS (CLI>DB-3/-4, DB>CLI-3; release Koordination R40).

bbs_db_size() -> {'mail': bytes or None, 'total': bytes, 'mails': count, 'exact': bool}
  mail   tables of BBS_MAIL_TABLES with their indexes
  total  the whole database (SQLite: page_count x page_size, the WAL pages included - the WAL file is not
         added again; MySQL: all tables of the schema)
  mails  rows of pms_in_msg + pms_out_msg
  exact  False for MySQL (InnoDB statistics are estimates) and when mail is None
Cheap and cached (BBS_SIZE_MAX_AGE): MySQL reads information_schema.TABLES; SQLite counts pages per table with
the dbstat virtual table, one table at a time (it reads the pages of that table: ~0.9 s for 120 MB of mail on
a loaded host, once per max_age). Builds without dbstat (e.g. some Windows builds) give mail None. Callers run it in a helper thread, never in the RX path. None if the DB is off.
"""
import sqlite3
import time

BBS_MAIL_TABLES = ('pms_in_msg', 'pms_out_msg', 'pms_fwd_q', 'pms_in_mark', 'pms_in_hold', 'pms_hold_log', 'pms_fwd_reroute',
                   'pms_in_hk', 'bbs_bid')
BBS_SIZE_MAX_AGE = 3600         # seconds a result is reused


def _dbstat_pages(conn, names):
    """ bytes of the pages of these tables/indexes; None if the build has no dbstat (no ERROR in the log) """
    try:
        marks = ','.join('?' * len(names))
        row = conn.execute(f"SELECT COALESCE(SUM(pgsize), 0) FROM dbstat WHERE name IN ({marks});",
                           tuple(names)).fetchone()
    except sqlite3.OperationalError:
        return None
    return int(row[0] or 0) if row else 0


class DbSizeMixin:
    """ Methods of SQL_Database (uses _run of DBBase). """

    _size_cache = None          # (monotonic time, result)

    def bbs_db_size(self, max_age=BBS_SIZE_MAX_AGE):
        now = time.monotonic()
        cache = self._size_cache
        if cache is not None and now - cache[0] < max_age:
            return dict(cache[1])
        if self.db is None:
            return None
        res = self._size_mysql() if self.MYSQL else self._size_sqlite()
        if res is None or self.db is None:
            return None
        res['mails'] = self._size_mails()
        self._size_cache = (now, res)
        return dict(res)

    def _size_tables(self) -> list:
        """ the mail tables that exist (bbs_bid is created on first use) """
        ret = self._call_backend(lambda db: db.get_all_tables()) or []
        have = {str(r[0] if isinstance(r, (tuple, list)) else r).lower() for r in ret}
        return [t for t in BBS_MAIL_TABLES if t.lower() in have]

    def _size_mails(self) -> int:
        total = 0
        for table in ('pms_in_msg', 'pms_out_msg'):
            ret = self._run(f"SELECT COUNT(*) FROM {table};")
            total += int(ret[0][0] or 0) if ret else 0
        return total

    def _size_mysql(self):
        ret = self._run("SELECT table_name, COALESCE(data_length, 0) + COALESCE(index_length, 0) "
                        "FROM information_schema.TABLES WHERE table_schema = DATABASE();")
        if ret is None:
            return None
        sizes = {str(name).lower(): int(n or 0) for name, n in ret}
        mail = sum(sizes.get(t.lower(), 0) for t in BBS_MAIL_TABLES)
        return {'mail': mail, 'total': sum(sizes.values()), 'exact': False}

    def _size_sqlite(self):
        pages = self._run("PRAGMA page_count;")
        page_size = self._run("PRAGMA page_size;")
        if not pages or not page_size:
            return None
        total = int(pages[0][0]) * int(page_size[0][0])
        mail = 0
        for table in self._size_tables():
            names = [table] + [r[0] for r in self._run(
                "SELECT name FROM sqlite_master WHERE type = 'index' AND tbl_name = %s;", (table,)) or ()]
            part = self._call_backend(lambda db, n=names: _dbstat_pages(db.conn, n))
            if part is None:        # no dbstat in this SQLite build: size of the mail part unknown
                return {'mail': None, 'total': total, 'exact': False}
            mail += part
        return {'mail': mail, 'total': total, 'exact': True}
