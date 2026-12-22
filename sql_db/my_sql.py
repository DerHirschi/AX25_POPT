"""
pip uninstall mysql-connector-python
pip uninstall mysql-connector
pip install mysql-connector-python

##################
sudo mysql
CREATE DATABASE IF NOT EXISTS popt_db;
CREATE USER 'popt'@'localhost' IDENTIFIED BY '<password>';
GRANT ALL PRIVILEGES ON popt_db.* TO 'popt'@'localhost';
FLUSH PRIVILEGES;
"""
import logging
import re
import time

from cfg.logger_config import logger
from cfg.log_helpers import log_throttled
import mysql.connector

from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError, SQLIntegrityError, SQLDataError

MYSQL_CONN_ATTEMPTS = 3
RECONNECT_MIN_S = 10            # lost connection: at most one new connect attempt per 10 s (runs under the DB lock)
RECONNECT_TIMEOUT_S = 5         # ... and it waits at most 5 s for the server
DUPLICATE_ENTRY = 1062          # warning of a duplicate skipped by INSERT IGNORE: expected, not logged
# quoted parts of a warning text are data (calls, subjects), except names after column/key/table/index
_QUOTED = re.compile(r"(\b(?:column|key|table|index) )?'[^']*'")


def warning_text(text) -> str:
    """ Server warning text without data: quoted values become '...', names of columns/keys stay. """
    return _QUOTED.sub(lambda m: m.group(0) if m.group(1) else "'...'", str(text or ''))[:200]


class SQL_DB:
    def __init__(self, config: dict):
        attempt = 1
        self.conn = None
        self._config = dict(config)         # for a reconnect; holds the password: never log it
        self._reconnect_at = 0.0
        # Implement a reconnection routine
        while attempt < MYSQL_CONN_ATTEMPTS + 1:
            try:
                logger.debug(f"MySQL: connect attempt {attempt}/{MYSQL_CONN_ATTEMPTS}")
                self.conn = mysql.connector.connect(**config)
                break
            except (mysql.connector.Error, IOError) as err:
                if attempt >= MYSQL_CONN_ATTEMPTS:
                    logger.error(f"MySQL: Failed to connect, exiting without a connection: {err}")
                    # the cause goes with it (L1: shown at start); mysql.connector messages hold no password
                    raise SQLConnectionError(f"MySQL: failed to connect: {err}") from err
                logger.warning(f"MySQL: Connection failed: {err}. Retrying ({attempt}/{MYSQL_CONN_ATTEMPTS - 1})...")
                # progressive reconnect delay
                time.sleep(2 ** attempt)
                attempt += 1

    def close(self):
        if self.conn:
            self.conn.close()
            self.conn = None

    def _connected(self) -> bool:
        try:
            return bool(self.conn) and self.conn.is_connected()
        except Exception:
            return False

    def _map_error(self, error: Exception):
        """ mysql.connector error -> sql_Error class (the caller in db_base logs it). """
        if isinstance(error, mysql.connector.errors.IntegrityError):
            return SQLIntegrityError(error)
        if isinstance(error, mysql.connector.errors.DataError):
            return SQLDataError(error)
        if not self._connected():
            self.conn = None
            return SQLConnectionError(f"MySQL: {error}")
        return SQLSyntaxError(error)

    def _reconnect(self) -> bool:
        """
        One new connect attempt after the connection was lost (server restart, idle timeout, KILL), at most one
        per RECONNECT_MIN_S. The statement that hit the lost connection is not repeated: inside a transaction
        the earlier statements are gone with the connection, so the caller gets the error and rolls back.
        """
        now = time.monotonic()
        if now < self._reconnect_at:
            return False
        self._reconnect_at = now + RECONNECT_MIN_S
        config = dict(self._config)
        config.setdefault('connection_timeout', RECONNECT_TIMEOUT_S)
        try:
            self.conn = mysql.connector.connect(**config)
        except (mysql.connector.Error, IOError) as err:
            self.conn = None
            logger.debug(f"MySQL: reconnect failed: {type(err).__name__}")   # the caller (db_base) logs once
            return False
        logger.info("MySQL: connection re-established")
        return True

    @staticmethod
    def _log_warnings(cursor, query: str):
        """
        Server warnings of the last statement (the connection runs with get_warnings, not raise_on_warnings):
        logged as WARNING with code and text without data, at most once a minute per code. The duplicate
        skipped by INSERT IGNORE is expected and not logged.
        """
        try:
            warnings = cursor.fetchwarnings()
        except Exception:   # diagnosis only: a failing warning fetch must never break the statement itself
            return
        ignore = query.lstrip()[:13].upper() == 'INSERT IGNORE'
        for warning in warnings or ():
            try:
                code, text = int(warning[1]), warning[2]
            except (IndexError, TypeError, ValueError):
                continue
            if ignore and code == DUPLICATE_ENTRY:
                continue
            log_throttled(logger, logging.WARNING, ('mysql_warning', code),
                          f"MySQL: warning {code}: {warning_text(text)}")

    def _execute(self, query: str, data=None, retry=True, insert=False):
        if not self._connected():
            self.conn = None
            if not self._reconnect():
                logger.debug("MySQL: no connection")     # the caller (db_base) logs it once
                raise SQLConnectionError("MYSQL (execute_query): Could not connect")
        try:
            cursor = self.conn.cursor()
        except mysql.connector.Error as e:
            raise self._map_error(e) from e
        try:
            if data is None:
                cursor.execute(query)
            else:
                cursor.execute(query, data)
            self._log_warnings(cursor, query)
            if insert:
                return cursor.lastrowid if cursor.rowcount > 0 else 0
            # no result set after INSERT/UPDATE/DDL: fetchall() would raise
            return cursor.fetchall() if cursor.with_rows else []
        except AttributeError:
            logger.error("MySQL: connector version error, reinstall it: pip uninstall mysql-connector-python "
                         "mysql-connector; pip install mysql-connector-python")
            self.conn.close()
            self.conn = None
            raise SQLConnectionError("MySQL: Version error !")
        except ReferenceError:
            if not retry:
                raise SQLConnectionError("MySQL: ReferenceError")
            logger.warning("MySQL: ReferenceError, retrying once")
            time.sleep(0.3)
            return self._execute(query, data, retry=False, insert=insert)
        except mysql.connector.Error as e:
            raise self._map_error(e) from e
        finally:
            try:
                cursor.close()
            except Exception:
                pass


    def execute_query(self, query: str):
        return self._execute(query)

    def execute_query_bin(self, query_str: str, query_data: tuple):
        return self._execute(query_str, query_data)

    def execute_insert(self, query_str: str, query_data: tuple):
        """ INSERT with bound values: new row id, or 0 if nothing was inserted (INSERT IGNORE duplicate). """
        return self._execute(query_str, query_data, insert=True)

    def commit_query(self):
        if self.conn:
            try:
                self.conn.commit()
            except mysql.connector.Error as e:
                raise self._map_error(e) from e

    def rollback(self):
        if self.conn:
            try:
                self.conn.rollback()
            except mysql.connector.Error as e:
                raise self._map_error(e) from e

    def get_all_tables(self):
        """ Tables of the configured database (not a fixed name: the database name is a setting). """
        ret = self.execute_query("SHOW TABLES;")
        return [i[0] for i in ret or ()]

    def set_bid(self, bid):
        return self.execute_query(f"ALTER TABLE pms_out_msg AUTO_INCREMENT={int(bid)};")   # no placeholder in DDL

    def get_bid(self):
        return self.execute_query((
            "SELECT `AUTO_INCREMENT` "
            "FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA=DATABASE() "
            "AND TABLE_NAME='pms_out_msg';"))
