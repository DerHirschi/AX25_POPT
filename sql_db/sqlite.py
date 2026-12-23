import os
import sqlite3
import urllib.parse
from cfg.logger_config import logger
from cfg.constant import CFG_data_path
from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError, SQLIntegrityError, SQLDataError


class SQL_DB:
    def __init__(self, config: dict):
        self.conn = None
        self.database_name = config.get('database', '')
        if not self.database_name:
            logger.error("SQLITE: No Database in Config")
            raise SQLConnectionError("SQLITE: No Database in Config")
        self.path = CFG_data_path + self.database_name     # for connections of its own (checkpoint thread)
        self.conn = None
        try:
            self.conn = sqlite3.connect(
                self.path,
                check_same_thread=False,
                timeout=10.0)
            # the first statements read the file: a damaged file ('file is not a database') or a lock held by
            # another program fails here, not in connect (L1: it must end as SQLConnectionError, CORE>DB-15)
            self.conn.execute("PRAGMA journal_mode=WAL;")
            self.conn.execute("PRAGMA busy_timeout=10000;")
            self.conn.execute("PRAGMA synchronous=NORMAL;")
            # a WAL file a long reader or a big delete let grow shrinks to this size when the WAL starts again
            # (R44 KOORDINATION>DB-33: 594 MB stayed on the card until PoPT ended); same value as the RESTART
            # threshold of sql_db/db_checkpoint (16 MB)
            self.conn.execute("PRAGMA journal_size_limit=16000000;")
            # a file that opens but cannot be written (read-only file or mount) fails here and not at every later
            # write with only a log line: an already migrated DB passed the start and PoPT ran on without saving
            # anything (bug hunt DB 22.12.). A real write is needed: BEGIN IMMEDIATE passes on a read-only file in
            # WAL mode. The value written is the one read (PoPT does not use user_version).
            version = self.conn.execute("PRAGMA user_version;").fetchone()[0]
            self.conn.execute(f"PRAGMA user_version = {int(version)};")
        except sqlite3.Error as e:
            self.close()
            raise SQLConnectionError(f"SQLITE: {self.path}: {e}") from e

    @classmethod
    def reader(cls, path: str):
        """ A second connection to the same file, read only (mode=ro): long reads run on it without the lock of
            the writers (WAL: readers and the writer do not block each other). SQLConnectionError if it fails. """
        obj = cls.__new__(cls)
        obj.database_name = path
        obj.path = path
        try:
            uri = 'file:' + urllib.parse.quote(os.path.abspath(path)) + '?mode=ro'
            obj.conn = sqlite3.connect(uri, uri=True, check_same_thread=False, timeout=10.0)
            obj.conn.execute("PRAGMA busy_timeout=10000;")
        except sqlite3.Error as e:
            raise SQLConnectionError(f"SQLITE reader: {e}")
        return obj

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def _execute(self, query_str: str, data: tuple, insert=False):
        """
        All sqlite3 errors leave as sql_Error classes (the caller in db_base logs them).
        insert=True: returns the new row id, or 0 if no row was inserted (duplicate ignored).
        """
        if not self.conn:
            raise SQLConnectionError("SQLITE: no connection")
        cursor = self.conn.cursor()
        try:
            cursor.execute(query_str, data)
            if insert:
                return cursor.lastrowid if cursor.rowcount > 0 else 0
            return cursor.fetchall()
        except sqlite3.IntegrityError as e:
            raise SQLIntegrityError(e) from e
        except (sqlite3.DataError, sqlite3.InterfaceError) as e:
            raise SQLDataError(e) from e
        except sqlite3.Error as e:
            raise SQLSyntaxError(e) from e
        finally:
            cursor.close()

    def execute_query(self, query_str: str):
        return self._execute(query_str, ())

    @staticmethod
    def _bind(query_str: str, binary_data: tuple):
        query_str = query_str.replace('%s', '?').replace('%d', '?')
        new_data = []
        for el in tuple(binary_data):
            if type(el) is bytes:
                new_data.append(sqlite3.Binary(el))
            else:
                new_data.append(el)
        return query_str, tuple(new_data)

    def execute_query_bin(self, query_str: str, binary_data: tuple):
        return self._execute(*self._bind(query_str, binary_data))

    def execute_insert(self, query_str: str, binary_data: tuple):
        """ INSERT with bound values: new row id, or 0 if nothing was inserted. """
        return self._execute(*self._bind(query_str, binary_data), insert=True)

    def commit_query(self):
        if self.conn:
            try:
                self.conn.commit()
            except sqlite3.Error as e:
                raise SQLSyntaxError(e) from e

    def rollback(self):
        if self.conn:
            try:
                self.conn.rollback()
            except sqlite3.Error as e:
                raise SQLSyntaxError(e) from e

    def get_all_tables(self):
        ret = self.execute_query(f"SELECT name FROM sqlite_master WHERE type='table';")
        if not ret:
            return []
        return [i[0] for i in ret]

    def set_bid(self, bid):
        if bid:
            bid -= 1
        return self.execute_query_bin("UPDATE sqlite_sequence SET  seq = ? WHERE name= 'pms_out_msg';", (int(bid),))

    def get_bid(self):
        return self.execute_query("SELECT SEQ from sqlite_sequence WHERE name='pms_out_msg'")

