#!/usr/bin/env python3
"""
popt_dbtool - maintenance of the PoPT SQLite database from the command line (data plan S3).

    python3 -I tools/popt_dbtool.py info                     # sizes, rows per table, free share
    python3 -I tools/popt_dbtool.py check [--full]           # quick_check / integrity_check
    python3 -I tools/popt_dbtool.py backup [--apply]         # consistent copy + rotation
    python3 -I tools/popt_dbtool.py restore FILE [--apply]   # PoPT stopped only; current state kept first
    python3 -I tools/popt_dbtool.py vacuum [--force] [--apply]   # PoPT stopped only

Options before the command: --db PATH (default: data/popt_db of this PoPT), --backup-dir DIR
(default: data/backup/db/ next to the database).

* Commands that change files (backup, restore, vacuum) only show what they would do; --apply does it.
* info, check and backup also work while PoPT runs (own read connection, PoPT keeps writing).
  restore and vacuum are refused while any program has the database open.
* Output: sizes, counts, file names - never content of the tables.
* Exit code: 0 ok, 1 failed, 2 refused (database in use, not found, usage).

MySQL is not handled (see sql_db/db_maint.py). The work itself is done by sql_db/db_maint.py.
"""
import argparse
import os
import sys
from datetime import datetime

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from sql_db import db_maint                     # noqa: E402  (path set above)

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


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog='popt_dbtool.py', description='PoPT SQLite database maintenance.')
    parser.add_argument('--db', help='SQLite file (default: data/popt_db of this PoPT)')
    parser.add_argument('--backup-dir', help='backup folder (default: backup/db/ next to the database)')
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
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    args.db = os.path.abspath(args.db or _default_db())
    args.backup_dir = os.path.abspath(args.backup_dir or os.path.join(os.path.dirname(args.db), 'backup', 'db'))
    if not os.path.isfile(args.db):
        _out(f"refused: {args.db} not found")
        return EXIT_REFUSED
    try:
        return args.func(args)
    except KeyboardInterrupt:
        _out("aborted")
        return EXIT_FAILED


if __name__ == '__main__':
    sys.exit(main())
