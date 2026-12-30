"""
Close an SQL_Database of a test completely (TW 30.12., Win-VM W-T2): the main connection is not the only one - the
checkpoint thread, an index build and the reader hold their own SQLite connections. Linux deletes the temporary
data/ folder anyway; Windows keeps data/popt_db locked while any connection is open (rmtree: WinError 32), and the
next tests fail. Like SQL_Database.close_db() without its commit/cleanup writes (a test database may lack tables).
"""


def close_sql(sql) -> None:
    if sql is None:
        return
    for stop in ('stop_checkpointer', 'stop_index_build'):
        fn = getattr(sql, stop, None)
        if callable(fn):
            fn()
    close_reader = getattr(sql, '_close_reader', None)
    if callable(close_reader):
        close_reader()
    if getattr(sql, 'db', None):
        sql.db.close()
        sql.db = None
