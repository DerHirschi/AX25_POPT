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
import time

from cfg.logger_config import logger
import mysql.connector

from sql_db.sql_Error import SQLConnectionError, SQLSyntaxError, SQLIntegrityError, SQLDataError

MYSQL_CONN_ATTEMPTS = 3


class SQL_DB:
    def __init__(self, config: dict):
        attempt = 1
        self.conn = None
        # Implement a reconnection routine
        while attempt < MYSQL_CONN_ATTEMPTS + 1:
            try:
                logger.debug(f"MySQL: connect attempt {attempt}/{MYSQL_CONN_ATTEMPTS}")
                self.conn = mysql.connector.connect(**config)
                break
            except (mysql.connector.Error, IOError) as err:
                if MYSQL_CONN_ATTEMPTS is attempt:
                    # Attempts to reconnect failed; returning None
                    logger.error(f"MySQL: Failed to connect, exiting without a connection: {err}")
                    raise SQLConnectionError("Failed to connect")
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

    def _execute(self, query: str, data=None, retry=True, insert=False):
        if not self._connected():
            self.conn = None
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
            if insert:
                return cursor.lastrowid if cursor.rowcount > 0 else None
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
        """ INSERT with bound values: new row id, or None if nothing was inserted (INSERT IGNORE duplicate). """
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
        """
        SHOW TABLE STATUS FROM popt_db;
        """
        ret = self.execute_query("SHOW TABLE STATUS FROM popt_db;")
        return [i[0] for i in ret]

    def set_bid(self, bid):
        return self.execute_query(f"ALTER TABLE pms_out_msg AUTO_INCREMENT={int(bid)};")   # no placeholder in DDL

    def get_bid(self):
        return self.execute_query((
            "SELECT `AUTO_INCREMENT` "
            "FROM INFORMATION_SCHEMA.TABLES "
            "WHERE TABLE_SCHEMA='popt_db' "
            "AND TABLE_NAME='pms_out_msg';"))
