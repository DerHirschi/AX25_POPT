"""
Backup before a schema migration (A10, KOORDINATION>DB-40, R82): one building block for every migration.

A migration (ALTER TABLE of stat_migrate_columns, peer_params_migrate, later ones) calls
SQL_Database._before_migration(what) right before its first change. The SQLite file is copied with
db_maint.backup_online (kind 'premig': own names, own rotation, a nightly backup is never pushed out):

* only when a migration will really change something - nothing is copied at a normal start;
* at most once per run: the first migration makes the copy, the others of the same start reuse it;
* no second write burst (SD cards, PRIO 164): a backup in the backup directory that is newer than the last change
  of the database and its WAL file (nightly or premig) is taken as it is, nothing is written;
* space check of backup_online (database + WAL + 10 %): too little space - no copy and NO migration. The
  migration is skipped and logged (ERROR); it runs at the next start. Every migration of PoPT only widens or adds,
  older code works without it;
* any failure (no space, a broken backup_dir, a directory that is a file, any exception) never stops the start:
  ERROR line, the migrations of this run are skipped (one try per run), and once a day a sysop notice (security
  notices, severity warn), so it does not stay unseen on a full SD card;
* backup_dir from db_maint_cfg through the same normalisation as the night job (core.db_nightjob.merged_cfg).

MySQL has no file: _before_migration answers True and logs once that no file backup was made (the neutral export
of db_export is the sysop's backup there). An in-memory database (tests) needs no backup.
"""
import os
import time
from datetime import datetime
from typing import Optional

from cfg.logger_config import logger
from sql_db import db_maint
from sql_db.db_checkpoint import wal_path

KIND = 'premig'
KEEP = 2                        # premig backups kept (rotation of their own kind)


def _mtime(path: str) -> float:
    try:
        return os.path.getmtime(path)
    except OSError:
        return 0.0


def fresh_backup(path: str, target_dir: str) -> str:
    """ Path of a backup in target_dir (nightly or premig) newer than the last change of path and its WAL, else ''. """
    changed = max(_mtime(path), _mtime(wal_path(path)))
    for kind in ('', KIND):
        for _ts, backup in db_maint.list_backups(target_dir, kind)[:1]:
            if _mtime(backup) >= changed:
                return backup
    return ''


def migration_backup(path: str, target_dir: str, now: Optional[datetime] = None,
                     step_pages: int = 1024, pause: float = 0.05) -> db_maint.MaintResult:
    """ Backup of the SQLite file before a migration: reuses a fresh one (details['reused']), else backup_online
        with kind 'premig'. ok False: no usable backup (reason of backup_online, e.g. 'no_space'). """
    if not os.path.isfile(path):
        return db_maint.MaintResult(True, 'backup', '', 0.0, '', {'reused': False, 'no_file': True})
    reuse = fresh_backup(path, target_dir)
    if reuse:
        return db_maint.MaintResult(True, 'backup', '', 0.0, reuse, {'reused': True})
    res = db_maint.backup_online(path, target_dir, step_pages=step_pages, pause=pause, keep_daily=KEEP,
                                 keep_weekly=0, now=now, kind=KIND)
    if res.ok:
        res.details['reused'] = False
    return res


class MigrationBackupMixin:
    """ Mixed into SQL_Database. migration_backup_dir: None = db_maint_cfg backup_dir or data/backup/db/. """
    migration_backup_dir = None

    def _migration_target(self) -> str:
        if self.migration_backup_dir:
            return self.migration_backup_dir
        try:
            from cfg.popt_config import POPT_CFG
            from core.db_nightjob import merged_cfg
            backup_dir = merged_cfg(POPT_CFG.get_CFG_by_key('db_maint_cfg'))['backup_dir']
            if backup_dir:
                return backup_dir
        except Exception:           # no config (tools, tests): the default directory
            pass
        from cfg.constant import CFG_data_path
        return CFG_data_path + 'backup/db/'

    def _migration_skipped(self, what: str, why: str, reason: str = 'error'):
        """ ERROR with the details (log only), a sysop notice with the reason word only (no path, no raw value). """
        logger.error(self._logTag + f"migration {what} skipped: no backup before it ({why}); "
                                    "it runs at the next start")
        day = time.strftime('%Y-%m-%d')
        try:
            from core.security import get_security
            get_security().notice('db', 'migration_skipped', text_key='db_ntc_migration_skipped',
                                  args={'reason': str(reason)[:20]}, severity='warn',
                                  key=f'db|migration_skipped|{day}')
        except Exception as e:      # no security engine (tools): the ERROR line stays
            logger.error(self._logTag + f"migration notice failed: {e!r}")

    def _before_migration(self, what: str) -> bool:
        """ True: the migration `what` may change the schema now (backup there, or none needed). False: skip it. """
        state = getattr(self, '_migration_backup_ok', None)
        if state is not None:
            return state                # one try per run: no second copy, no second ERROR
        if self.MYSQL:
            logger.info(self._logTag + f"migration {what}: MySQL, no file backup (use the neutral export)")
            self._migration_backup_ok = True
            return True
        path = getattr(self.db, 'path', '') or ''
        if not path or ':memory:' in path:
            return True
        try:
            res = migration_backup(path, self._migration_target())
        except Exception as e:          # bad backup_dir, a file in its place, ...: the start goes on
            res = db_maint.MaintResult(False, 'backup', 'error', 0.0, '', {'error': f'{type(e).__name__}: {e}'})
        if not res.ok:
            self._migration_skipped(what, f"{res.reason}{', ' + str(res.details) if res.details else ''}",
                                    res.reason or 'error')
            self._migration_backup_ok = False
            return False
        how = 'reused' if res.details.get('reused') else 'made'
        logger.info(self._logTag + f"migration {what}: backup {how}: {res.file}")
        self._migration_backup_ok = True
        return True
