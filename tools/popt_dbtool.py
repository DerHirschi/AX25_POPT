#!/usr/bin/env python3
"""
popt_dbtool - maintenance of the PoPT SQLite database from the command line (data plan S3).

    python3 -I tools/popt_dbtool.py info                     # sizes, rows per table, free share
    python3 -I tools/popt_dbtool.py check [--full]           # quick_check / integrity_check
    python3 -I tools/popt_dbtool.py backup [--apply]         # consistent copy + rotation
    python3 -I tools/popt_dbtool.py restore FILE [--apply]   # PoPT stopped only; current state kept first
    python3 -I tools/popt_dbtool.py vacuum [--force] [--apply]   # PoPT stopped only
    python3 -I tools/popt_dbtool.py export [--apply]         # neutral export (data plan S7), also for MySQL
    python3 -I tools/popt_dbtool.py verify DIR               # an export against its manifest
    python3 -I tools/popt_dbtool.py import DIR [--mode existing] [--apply]   # into an EMPTY database
    python3 -I tools/popt_dbtool.py check-mysql              # CHECK TABLE ... QUICK (MySQL/MariaDB)

Options before the command: --db PATH (default: data/popt_db of this PoPT), --backup-dir DIR
(default: data/backup/db/ next to the database).
MySQL/MariaDB instead of the SQLite file: --mysql-db NAME [--mysql-host H] [--mysql-port P] [--mysql-user U]
[--mysql-password-file FILE] (without the file the password is asked for; never on the command line).
PoPT's own settings are not read and PoPT is never started; `import` in mode create reads PoPT's table definitions
(sql_db) and creates only those tables.

Way back for MySQL: create an empty database (e.g. popt_db_restore, GRANT for the PoPT user), stop PoPT,
`import DIR --mysql-db popt_db_restore --apply`, then set this name under Settings > Database.
Move SQLite <-> MySQL: export on one side, let PoPT create its tables on the other side once (start, stop),
then `import DIR --mode existing --apply` there.

* Commands that change files (backup, restore, vacuum) only show what they would do; --apply does it.
* info, check and backup also work while PoPT runs (own read connection, PoPT keeps writing).
  restore and vacuum are refused while any program has the database open.
* Output: sizes, counts, file names - never content of the tables.
* Exit code: 0 ok, 1 failed, 2 refused (database in use, not found, usage).

info, check, backup, restore and vacuum are SQLite only. The work itself is done by sql_db/db_maint.py and
sql_db/db_export.py.
"""
import argparse
import getpass
import os
import sqlite3
import sys
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from sql_db import db_export, db_maint          # noqa: E402  (path set above)

EXIT_OK, EXIT_FAILED, EXIT_REFUSED = 0, 1, 2


def _default_db() -> str:
    path = db_maint.default_db_path()
    return path if os.path.isabs(path) else os.path.join(_ROOT, path)


def _out(text=''):
    print(text, flush=True)


def _result(result) -> int:
    _out(result.line())
    for msg in result.details.get('messages', [])[:db_maint.CHECK_MAX_MESSAGES]:
        _out(f"  {msg}")
    if result.ok:
        return EXIT_OK
    return EXIT_REFUSED if result.reason in ('in_use', 'not_found') else EXIT_FAILED


def cmd_info(args) -> int:
    info = db_maint.storage_info(args.db, count_rows=not args.no_rows)
    _out(f"database      {args.db}")
    _out(f"in use        {'yes (PoPT or another program has it open)' if db_maint.db_in_use(args.db) else 'no'}")
    _out(f"file / WAL    {info['file_mb']:.1f} MB / {info['wal_mb']:.1f} MB")
    _out(f"free pages    {info['free_pages']} of {info['page_count']} ({info['free_ratio'] * 100:.1f} %)")
    _out(f"page size     {info['page_size']} B, journal {info['journal_mode']}, user_version {info['user_version']}")
    sizes = info['table_mb'] or {}
    _out(f"{'table':<22}{'rows':>12}{'MB':>10}")
    for table, n_rows in info['tables'].items():
        rows_txt = '-' if n_rows is None else str(n_rows)
        mb_txt = f"{sizes[table]:.1f}" if table in sizes else '-'
        _out(f"{table:<22}{rows_txt:>12}{mb_txt:>10}")
    backups = db_maint.list_backups(args.backup_dir)
    _out(f"backups       {len(backups)} in {args.backup_dir}"
         + (f", newest {os.path.basename(backups[0][1])}" if backups else ''))
    return EXIT_OK


def cmd_check(args) -> int:
    return _result(db_maint.check(args.db, full=args.full))


def cmd_backup(args) -> int:
    if not args.apply:
        need = db_maint.db_size(args.db) * db_maint.SPACE_MARGIN / 1e6
        _out(f"dry run: backup of {args.db} ({need:.1f} MB needed) to {args.backup_dir}")
        victims = db_maint.rotate_backups(args.backup_dir, args.keep_daily, args.keep_weekly, dry_run=True)
        _out(f"rotation (3 daily / 2 weekly by default) would remove {len(victims)} backup(s) before the new one")
        for path in victims:
            _out(f"  {os.path.basename(path)}")
        _out("--apply to do it")
        return EXIT_OK
    return _result(db_maint.backup_online(args.db, args.backup_dir, step_pages=args.step_pages, pause=args.pause,
                                          keep_daily=args.keep_daily, keep_weekly=args.keep_weekly))


def _offline_refused(args) -> bool:
    if db_maint.db_in_use(args.db):
        _out("refused: the database is open (stop PoPT first)")
        return True
    return False


def cmd_restore(args) -> int:
    if _offline_refused(args):
        return EXIT_REFUSED
    if not args.apply:
        pre = db_maint.check(args.source)
        _out(f"dry run: source {args.source}: {pre.line()}")
        _out(f"current database {args.db} ({db_maint.db_size(args.db) / 1e6:.1f} MB) would first be kept as "
             f"{db_maint.backup_name(datetime.now(), 'before_restore')} in {args.backup_dir}")
        _out("--apply to do it")
        return EXIT_OK if pre.ok else EXIT_FAILED
    result = db_maint.restore_offline(args.db, args.source, args.backup_dir)
    code = _result(result)
    if result.details.get('before_restore'):
        _out(f"previous state kept: {result.details['before_restore']}")
    return code


def cmd_vacuum(args) -> int:
    if _offline_refused(args):
        return EXIT_REFUSED
    if not args.apply:
        info = db_maint.storage_info(args.db, count_rows=False)
        needed = args.force or info['free_ratio'] >= db_maint.VACUUM_MIN_FREE_RATIO
        _out(f"dry run: free share {info['free_ratio'] * 100:.1f} % "
             f"(VACUUM from {db_maint.VACUUM_MIN_FREE_RATIO * 100:.0f} %): "
             + ('would run' if needed else 'not needed'))
        _out("--apply to do it")
        return EXIT_OK
    result = db_maint.vacuum_offline(args.db, force=args.force)
    if result.reason == 'not_needed':
        _out(result.line() + f" (free share {result.details['free_ratio'] * 100:.1f} %, --force to run anyway)")
        return EXIT_OK
    return _result(result)


def _password(args) -> str:
    if args.mysql_password_file:
        try:
            if os.stat(args.mysql_password_file).st_mode & 0o077:
                _out(f"warning: {args.mysql_password_file} can be read by others (chmod 600)")
        except OSError:
            pass                                # open() below reports a missing file
        with open(args.mysql_password_file, encoding='utf-8') as f:
            return f.read().strip()
    return getpass.getpass(f"password of {args.mysql_user}@{args.mysql_host}: ")


def _connect(args):
    """ (connection, mysql) to the database of the options; a connection of its own """
    if not args.mysql_db:
        return sqlite3.connect(args.db, timeout=10), False
    import mysql.connector                      # only when asked for: SQLite users need no driver
    return mysql.connector.connect(host=args.mysql_host, port=args.mysql_port, user=args.mysql_user,
                                   password=_password(args), database=args.mysql_db, connection_timeout=10), True


def _where(args) -> str:
    return (f"MySQL {args.mysql_user}@{args.mysql_host}:{args.mysql_port}/{args.mysql_db}" if args.mysql_db
            else args.db)


def cmd_export(args) -> int:
    if not args.apply:
        victims = db_maint.rotation_victims(db_export.list_exports(args.backup_dir), args.keep_daily,
                                            args.keep_weekly)
        _out(f"dry run: export of {_where(args)} to {args.backup_dir} (one folder, a file per table)")
        _out(f"rotation would remove {len(victims)} export(s) after the new one")
        for path in victims:
            _out(f"  {os.path.basename(path)}")
        _out("--apply to do it")
        return EXIT_OK
    conn, mysql = _connect(args)
    try:
        result = db_export.export_neutral(conn, mysql, args.backup_dir, pause=args.pause,
                                          keep_daily=args.keep_daily, keep_weekly=args.keep_weekly)
    finally:
        conn.close()
    code = _result(result)
    if result.reason == 'not_innodb':
        _out(f"  tables without InnoDB (no consistent snapshot): {', '.join(result.details['tables'])}")
    return code


def cmd_verify(args) -> int:
    return _result(db_export.verify_export(args.source))


def cmd_import(args) -> int:
    pre = db_export.verify_export(args.source)
    if not pre.ok:
        return _result(pre)
    if not args.apply:
        _out(f"dry run: {args.source} ({pre.details['tables']} tables, checked) into {_where(args)}, "
             f"mode {args.mode}; the target must be empty and PoPT stopped")
        _out("--apply to do it")
        return EXIT_OK
    if not args.mysql_db:
        if os.path.isfile(args.db):
            if _offline_refused(args):
                return EXIT_REFUSED
        else:                                   # a new database holds mails and user data: owner only
            db_maint._make_private_dir(os.path.dirname(args.db))
            db_maint._new_private_file(args.db)
    conn, mysql = _connect(args)
    try:
        result = db_export.import_neutral(conn, mysql, args.source, args.mode)
    finally:
        conn.close()
    code = _result(result)
    if not result.ok and result.reason in ('not_empty', 'columns'):
        _out(f"  {result.details}")
        code = EXIT_REFUSED
    if not result.ok and result.details.get('undone') is False:
        _out("  the target could not be emptied again: do not start PoPT on it")
    return code


def cmd_check_mysql(args) -> int:
    if not args.mysql_db:
        _out("refused: check-mysql needs --mysql-db (for SQLite: check)")
        return EXIT_REFUSED
    conn, _mysql = _connect(args)
    try:
        return _result(db_export.check_mysql(conn))
    finally:
        conn.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='popt_dbtool.py', description='PoPT database maintenance.')
    parser.add_argument('--db', help='SQLite file (default: data/popt_db of this PoPT)')
    parser.add_argument('--backup-dir', help='backup folder (default: backup/db/ next to the database)')
    parser.add_argument('--mysql-db', help='MySQL/MariaDB database name instead of the SQLite file')
    parser.add_argument('--mysql-host', default='127.0.0.1')
    parser.add_argument('--mysql-port', type=int, default=3306)
    parser.add_argument('--mysql-user', default='popt')
    parser.add_argument('--mysql-password-file', help='file with the password (else it is asked for)')
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('info', help='sizes and rows per table')
    p.add_argument('--no-rows', action='store_true', help='do not count rows (fast)')
    p.set_defaults(func=cmd_info)
    p = sub.add_parser('check', help='quick_check, --full: integrity_check')
    p.add_argument('--full', action='store_true')
    p.set_defaults(func=cmd_check)
    p = sub.add_parser('backup', help='consistent copy while PoPT runs, then rotation')
    p.add_argument('--apply', action='store_true')
    p.add_argument('--keep-daily', type=int, default=3)
    p.add_argument('--keep-weekly', type=int, default=2)
    p.add_argument('--step-pages', type=int, default=1024)
    p.add_argument('--pause', type=float, default=0.05)
    p.set_defaults(func=cmd_backup)
    p = sub.add_parser('restore', help='replace the database by a backup (PoPT stopped)')
    p.add_argument('source')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_restore)
    p = sub.add_parser('vacuum', help='compact the file (PoPT stopped)')
    p.add_argument('--force', action='store_true', help='also below 20 %% free share')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_vacuum)
    p = sub.add_parser('export', help='neutral export while PoPT runs (SQLite or MySQL), then rotation')
    p.add_argument('--apply', action='store_true')
    p.add_argument('--keep-daily', type=int, default=3)
    p.add_argument('--keep-weekly', type=int, default=2)
    p.add_argument('--pause', type=float, default=0.0, help='seconds between portions of 1000 rows')
    p.set_defaults(func=cmd_export)
    p = sub.add_parser('verify', help='check an export against its manifest')
    p.add_argument('source')
    p.set_defaults(func=cmd_verify)
    p = sub.add_parser('import', help='read an export into an empty database (PoPT stopped)')
    p.add_argument('source')
    p.add_argument('--mode', choices=('create', 'existing'), default='create',
                   help='create: PoPT tables created by this tool; existing: tables PoPT created before')
    p.add_argument('--apply', action='store_true')
    p.set_defaults(func=cmd_import)
    p = sub.add_parser('check-mysql', help='CHECK TABLE ... QUICK of every table (MySQL/MariaDB)')
    p.set_defaults(func=cmd_check_mysql)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.db = os.path.abspath(args.db or _default_db())
    args.backup_dir = os.path.abspath(args.backup_dir or os.path.join(os.path.dirname(args.db), 'backup', 'db'))
    if args.mysql_db and args.command in ('info', 'check', 'backup', 'restore', 'vacuum'):
        _out(f"refused: {args.command} is SQLite only (MySQL: export, import, check-mysql)")
        return EXIT_REFUSED
    if not args.mysql_db and args.command not in ('verify', 'import') and not os.path.isfile(args.db):
        _out(f"refused: {args.db} not found")
        return EXIT_REFUSED
    try:
        return args.func(args)
    except KeyboardInterrupt:
        _out("aborted")
        return EXIT_FAILED


if __name__ == '__main__':
    sys.exit(main())
