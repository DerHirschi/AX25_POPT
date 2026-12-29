"""
Nightly database job (data plan S4, planung/DATEN/PLAN_DATEN.md).

Inside the night window [time, time + 4 h): APRS-WX retention (PRIO 23 F2, before the backup so
the copy is smaller) and online backup of the SQLite database with rotation once a day, quick_check
once per ISO week on the set weekday. Outside the window nothing runs, so a
start in the evening does not copy the database in the middle of the day (no catching up). The work itself is done by DEV-DB (sql_db/db_maint.py); this module
only decides WHEN, runs it in a worker thread (never in the tasker loop), logs one line per result
and hands the result to listeners as an event (level info | warn | alarm).

Settings: POPT_CFG key 'db_maint_cfg' (dict), missing keys from DB_MAINT_DEFAULTS.
Factory default is safe: backup OFF (user question 5: on only after WX retention), weekly
quick_check ON (read only). MySQL (S7d, DB>CORE-10): the same switches run DEV-DB's SQL_Database.mysql_export
(snapshot export with rotation in backup_dir) and mysql_check on their own second connection; a DB layer
without them turns backup/check off as before. SQLite: after the other jobs of a night the WAL is truncated
once (SQL_Database.wal_checkpoint('TRUNCATE'), DEV-DB), when the DB layer has it.
WX retention: days from the APRS config (DEV-APRS ax25aprs.aprs_wx.wx_purge_old, 0 = never), deleted in
batches by DEV-DB (aprsWX_delete_older); missing module or DB -> skipped.
Connection history retention (DB>CORE-3): 'conn_hist_keep_days' (365, 0 = never), after the WX retention
and before the backup, also on MySQL; DEV-DB sql_db.db_conn_hist.conn_hist_purge_old deletes in windows.
Held BBS mails log retention (DB>CORE-8, R41): 'bbs_hold_log_keep_days' (90, 0 = never), right after the
connection history, also on MySQL; DEV-DB's bbs_hold_log_prune deletes in portions (stop between them).
Network inventory retention (USERDB>KOORDINATION-55 6a): 'net_inventory_purge_on' (True), after the connection
history and before the backup, also on MySQL and also while the inventory is switched off (old rows still go).
The cutoffs per table come from DEV-UserDB (core.net_inventory.retention.purge_cutoffs(cfg, now) -> {table:
epoch}, {} = nothing), DEV-DB's net_inventory_purge deletes them in portions; a stop request works between
portions. One log line per run with the rows per table.
Peer station parameters retention (AX25_GEGENSTATION_PARAMETER.md spec 7, KOORDINATION R43): once per night
after the network inventory and before the backup, also on MySQL; DEV-DB's peer_params_purge deletes rows not
seen for PEER_PARAMS_KEEP_DAYS (365). No setting of its own; a DB without the method (before DEV-DB R43) or
switched off is skipped silently.
Port statistics roll-up (S2b, R43): every night after the peer parameter retention and before the backup (the
copy gets smaller), also on MySQL; DEV-Statistik's core.statistics.compaction.compact(db, should_stop=...) rolls
old minute rows up into hours and days in short chunks (keep times from 'stat_compaction'). A stop request
works between chunks. Without the module, with the DB off or an old DB it is skipped without a line.

Days/weeks already done are remembered in memory; the backup day also from the newest backup file, so
a restart on the same day does not copy the database again. PoPT off in the window of the check
weekday -> no check that week (next week again). A failed run counts as done for that day
(no retry every 30 s); its error is logged once as ERROR, repeats are throttled.

No Tk, stdlib only (Python >= 3.8).
"""
import importlib
import inspect
import logging
import os
import threading
import time
from datetime import datetime, timedelta

from cfg.logger_config import logger
from cfg.log_helpers import Throttle, log_throttled, safe_text
from core.shutdown_steps import ShutdownStep

DB_MAINT_CFG_KEY = 'db_maint_cfg'
DB_MAINT_DEFAULTS = {
    'backup_on':     False,     # daily online backup (factory: off, user question 5)
    'time':          '03:30',   # HH:MM local time for backup and check
    'backup_dir':    '',        # '' = data/backup/db/
    'keep_daily':    3,         # rotation: newest backup of each of the last n days
    'keep_weekly':   2,         # ... and of each of the last n ISO weeks
    'check_on':      True,      # weekly quick_check (read only)
    'check_weekday': 6,         # 0 = Monday ... 6 = Sunday
    'conn_hist_keep_days': 365, # connection history retention in days, 0 = keep for ever (DB>CORE-3)
    'bbs_hold_log_keep_days': 90,       # log of held BBS mails in days, 0 = keep for ever (DB>CORE-8)
    'net_inventory_purge_on': True,     # network inventory retention (cutoffs: DEV-UserDB)
}
CONN_HIST_DAYS_MAX = 36500
HOLD_LOG_DAYS_MAX = 3650        # same limit as sql_db.db_bbs_hold / cfg.db_cfg (R41)
STARTUP_GRACE_S = 600           # no job in the first 10 min after start (start already loads the disk)
WINDOW_S        = 4 * 3600      # jobs start only within [time, time + 4 h)
KEEP_MAX        = 366

LEVEL_INFO  = 'info'
LEVEL_WARN  = 'warn'
LEVEL_ALARM = 'alarm'
_WARN_REASONS = ('not_found', 'no_space', 'not_needed', 'in_use', 'stopped')


def fwd_paths_days() -> int:
    """ PRIO 164 S4 (M8): days a learnt BBS forward path is kept after it was last seen (cfg/sd_mode, 3650) """
    try:
        from cfg import sd_mode
        return int(sd_mode.effective('fwd_paths_days'))
    except Exception:       # noqa: BLE001 - the factory value, never a shorter one
        return 3650


def parse_hhmm(text, default=(3, 30)):
    """ 'HH:MM' -> (h, m); invalid -> default """
    try:
        h, m = str(text).strip().split(':')
        h, m = int(h), int(m)
        if 0 <= h < 24 and 0 <= m < 60:
            return h, m
    except (ValueError, AttributeError):
        pass
    return default


def _int_in(value, low, high, default):
    try:
        value = int(value)
    except (TypeError, ValueError):
        return default
    return min(max(value, low), high)


def merged_cfg(cfg) -> dict:
    """ Settings with defaults for missing keys and values clamped (config file/import may hold anything) """
    out = dict(DB_MAINT_DEFAULTS)
    if isinstance(cfg, dict):
        out.update({k: v for k, v in cfg.items() if k in DB_MAINT_DEFAULTS})
    out['backup_on'] = bool(out['backup_on'])
    out['check_on'] = bool(out['check_on'])
    out['net_inventory_purge_on'] = bool(out['net_inventory_purge_on'])
    out['time'] = '%02d:%02d' % parse_hhmm(out['time'])
    # keep at least 1: 0 would rotate away the backup just made and still report ok (R17 C3)
    out['keep_daily'] = _int_in(out['keep_daily'], 1, KEEP_MAX, DB_MAINT_DEFAULTS['keep_daily'])
    out['keep_weekly'] = _int_in(out['keep_weekly'], 1, KEEP_MAX, DB_MAINT_DEFAULTS['keep_weekly'])
    out['check_weekday'] = _int_in(out['check_weekday'], 0, 6, DB_MAINT_DEFAULTS['check_weekday'])
    # negative/unreadable -> factory value (same rule as DEV-DB conn_hist_keep_days), 0 = never
    days = _int_in(out['conn_hist_keep_days'], -1, CONN_HIST_DAYS_MAX, -1)
    out['conn_hist_keep_days'] = DB_MAINT_DEFAULTS['conn_hist_keep_days'] if days < 0 else days
    days = _int_in(out['bbs_hold_log_keep_days'], -1, HOLD_LOG_DAYS_MAX, -1)
    out['bbs_hold_log_keep_days'] = DB_MAINT_DEFAULTS['bbs_hold_log_keep_days'] if days < 0 else days
    out['backup_dir'] = backup_dir_of(out['backup_dir'])
    return out


def backup_dir_of(value) -> str:
    """ db_maint_cfg.backup_dir as the night job and the backup before a migration use it (SECURITY>KOORDINATION-838
        KANN 2): an absolute path, stripped; '' (= data/backup/db/) for anything else - no str, empty, or relative (it
        would be resolved against the working directory, the schema wants it absolute; cfg/db_cfg rejects it too) """
    if not isinstance(value, str) or not value.strip():
        return ''
    value = value.strip()
    if os.path.isabs(value):
        return value
    log_throttled(logger, logging.WARNING, ('db_backup_dir_rel',),
                  'DB maintenance: backup_dir is no absolute path - data/backup/db/ is used')
    return ''


def window_start(now: datetime, hhmm: str):
    """ Start of the window now is in, or None. The window may run past midnight (22:00 + 4 h -> 02:00);
    its day is the day it started on. """
    h, m = parse_hhmm(hhmm)
    start = now.replace(hour=h, minute=m, second=0, microsecond=0)
    if now < start:
        start -= timedelta(days=1)
    return start if (now - start).total_seconds() < WINDOW_S else None


def result_level(result) -> str:
    level = getattr(result, 'level', None)          # db_maint.MaintResult.level (one place for the rule)
    if level in (LEVEL_INFO, LEVEL_WARN, LEVEL_ALARM):
        return level
    if getattr(result, 'ok', False):
        return LEVEL_INFO
    if getattr(result, 'reason', '') in _WARN_REASONS:
        return LEVEL_WARN
    return LEVEL_ALARM      # check_failed, error, anything unknown


class _DefaultJobs:
    """ Adapter to DEV-DB's sql_db/db_maint (imported late: the module may be missing). """

    def __init__(self):
        # import_module honours sys.modules (a test can block the module), ImportError -> job off
        db_maint = importlib.import_module('sql_db.db_maint')
        from cfg.constant import CFG_data_path
        self._m = db_maint
        self._data_path = CFG_data_path

    def db_path(self):
        return self._m.default_db_path()

    def backup_dir(self, cfg):
        return cfg.get('backup_dir') or (self._data_path + 'backup/db/')

    def last_backup_date(self, cfg):
        backups = self._m.list_backups(self.backup_dir(cfg))
        return backups[0][0].date() if backups else None

    def backup(self, cfg, now, should_stop):
        fnc = self._m.backup_online
        kwargs = dict(keep_daily=int(cfg['keep_daily']), keep_weekly=int(cfg['keep_weekly']), now=now)
        try:
            if 'should_stop' in inspect.signature(fnc).parameters:
                kwargs['should_stop'] = should_stop
        except (TypeError, ValueError):
            pass
        return fnc(self.db_path(), self.backup_dir(cfg), **kwargs)

    def check(self, cfg):
        return self._m.check(self.db_path(), full=False)


class _MysqlJobs:
    """ Adapter to DEV-DB's MySQL maintenance (sql_db/db_export MysqlMaintMixin, S7d): same interface as
    _DefaultJobs. Both calls open their own connection, never throw and return a db_maint.MaintResult;
    None when the DB is off (then nothing is logged). """

    def __init__(self, get_db):
        from cfg.constant import CFG_data_path
        self._get_db = get_db
        self._data_path = CFG_data_path

    def backup_dir(self, cfg):
        return cfg.get('backup_dir') or (self._data_path + 'backup/db/')

    def last_backup_date(self, cfg):
        list_exports = importlib.import_module('sql_db.db_export').list_exports
        exports = list_exports(self.backup_dir(cfg))
        return exports[0][0].date() if exports else None

    def backup(self, cfg, now, should_stop):
        db = self._get_db()
        if db is None:
            return None
        return db.mysql_export(self.backup_dir(cfg), now=now, should_stop=should_stop,
                               keep_daily=int(cfg['keep_daily']), keep_weekly=int(cfg['keep_weekly']))

    def check(self, cfg):
        db = self._get_db()
        return None if db is None else db.mysql_check()


def has_mysql_maint(db) -> bool:
    return callable(getattr(db, 'mysql_export', None)) and callable(getattr(db, 'mysql_check', None))


class _CountResult:
    """ Result of a retention run for _call (same shape as db_maint.MaintResult) """
    ok, reason, level = True, '', LEVEL_INFO

    def __init__(self, count, secs, label='APRS-WX retention', verb='deleted', stopped=False):
        self.count = int(count or 0)
        self.secs = secs
        self.label = label
        self.verb = verb
        self.stopped = bool(stopped)

    def line(self):
        return (f"{self.label}: {self.count} rows {self.verb} in {self.secs:.1f} s"
                f"{' (stopped, rest next night)' if self.stopped else ''}")


class _HkResult:
    """ A7: an error in the report of BBS.housekeeping_night for _call - a warning, the backup still runs """
    ok, reason, level = False, 'hk_error', LEVEL_WARN

    def __init__(self, report: dict, secs: float):
        self.report = report
        self.secs = secs

    def line(self):
        return f"BBS housekeeping: FAILED in {self.secs:.1f} s: {safe_text(self.report.get('error'), 120)}"


class _InvResult:
    """ Result of the network inventory retention for _call: rows per table """
    level = LEVEL_INFO

    def __init__(self, counts, secs, stopped=False):
        self.counts = {t: int(n or 0) for t, n in (counts or {}).items()}
        self.count = sum(self.counts.values())
        self.secs = secs
        self.ok = not stopped
        self.reason = 'stopped' if stopped else ''
        self.level = LEVEL_WARN if stopped else LEVEL_INFO

    def line(self):
        parts = ', '.join(f'{t} {n}' for t, n in sorted(self.counts.items()) if n)
        text = f"NetInventory retention: {self.count} rows deleted" + (f" ({parts})" if parts else '')
        return text + (" - stopped" if not self.ok else '') + f" in {self.secs:.1f} s"


class _NightJobShutdownStep(ShutdownStep):
    name = 'db_nightjob'

    def __init__(self, job):
        self._job = job

    def begin(self, port_id=None):
        if port_id is None:
            self._job.request_stop()

    def pending(self, port_id=None):
        if port_id is None and self._job.is_running():
            return [self._job.running_label()]
        return []


class DbNightJob:
    def __init__(self, get_cfg=None, jobs=None, is_mysql=False,
                 now_fn=datetime.now, clock=time.monotonic, run_async=True,
                 get_db=None, wx_purge=None, conn_purge=None, inv_cutoffs=None, stat_compact=None, get_bbs=None):
        """
        get_cfg:  callable -> dict (default: POPT_CFG.get_CFG_by_key('db_maint_cfg'))
        jobs:     object with db_path/backup_dir/last_backup_date/backup/check (default: db_maint adapter)
        get_db:   callable -> SQL DB for the WX retention (None and no wx_purge: retention off)
        wx_purge: callable(should_stop) -> rows deleted (default: ax25aprs.aprs_wx.wx_purge_old(get_db()))
        conn_purge: callable(keep_days, should_stop) -> rows deleted
                  (default: sql_db.db_conn_hist.conn_hist_purge_old(get_db(), ...))
        inv_cutoffs: callable(now_epoch) -> {table: epoch} for get_db().net_inventory_purge
                  (default: core.net_inventory.retention.purge_cutoffs with the 'net_inventory' config)
        stat_compact: callable(db, should_stop, now) -> counter dict (default: core.statistics.compaction.compact;
                  False = not available)
        get_bbs:  callable -> the BBS or None, for its housekeeping step (A7, BBS.housekeeping_night)
        run_async False: run in the calling thread (tests)
        """
        self._get_cfg   = get_cfg or self._cfg_from_popt
        self._jobs      = jobs
        self._is_mysql  = bool(is_mysql)
        self._now       = now_fn
        self._clock     = clock
        self._async     = run_async
        self._start_t   = clock()
        self._thread    = None
        self._stop      = threading.Event()
        self._disabled  = ''        # reason when the job can never run (MySQL, module missing)
        self._backup_day = None     # date of the last backup (file or run)
        self._backup_day_read = False
        self._check_week = None     # (ISO year, ISO week) of the last check
        self._get_db     = get_db
        self._wx_purge   = wx_purge # callable, False = not available
        self._wx_day     = None     # day of the last WX retention run
        self._conn_purge = conn_purge   # callable, False = not available
        self._conn_day   = None     # day of the last connection history retention run
        self._hold_day   = None     # day of the last held-mails log retention run
        self._get_bbs    = get_bbs
        self._hk_day     = None     # day of the last BBS housekeeping run (A7)
        self._inv_cutoffs = inv_cutoffs     # callable, False = not available
        self._inv_day    = None     # day of the last network inventory retention run
        self._peer_day   = None     # day of the last peer params retention run (R43)
        self._fwd_day    = None     # day of the last BBS forward paths retention run (PRIO 164 S4, M8)
        self._stat_compact = stat_compact   # callable, False = not available (S2b)
        self._stat_day   = None     # day of the last port statistics roll-up (R43, S2b)
        self._wal_day    = None     # day of the last WAL truncation (SQLite)
        self._epoch      = time.time
        self._current    = ''       # label of the running action (shutdown progress)
        self._listeners  = []
        self._last       = {}       # action -> event dict
        self._throttle   = Throttle()   # own throttle: errors of this job never mute other log lines
        self.shutdown_step = _NightJobShutdownStep(self)

    @staticmethod
    def _cfg_from_popt():
        from cfg.popt_config import POPT_CFG
        getter = getattr(POPT_CFG, 'get_db_maint_cfg', None)    # normalised copy (DEV-Config, R17 G3)
        if callable(getter):
            return getter()
        return POPT_CFG.get_CFG_by_key(DB_MAINT_CFG_KEY)

    # == Public
    def add_listener(self, callback):
        """ callback(event: dict) - action, ok, level, reason, line, time; called in the worker thread """
        if callback not in self._listeners:
            self._listeners.append(callback)

    def get_status(self) -> dict:
        """ For GUI/CLI/statistics: last event per action, running, disabled reason """
        return {'running': self.is_running(), 'disabled': self._disabled,
                'last': {k: dict(v) for k, v in self._last.items()}}

    def is_running(self) -> bool:
        th = self._thread
        return bool(th is not None and th.is_alive())

    def running_label(self) -> str:
        return self._current or 'DB-Nightjob'

    def request_stop(self):
        self._stop.set()

    def task(self):
        """ Tasker (30 s): cheap check whether a job is due, starts the worker """
        try:
            self._task()
        except Exception as ex:
            log_throttled(logger, logging.ERROR, ('db_nightjob', 'task'), f"DB-Nightjob: task failed: {ex!r}",
                          throttle=self._throttle)

    # == Internal
    def _task(self):
        if self._stop.is_set() or self.is_running():
            return
        if self._clock() - self._start_t < STARTUP_GRACE_S:
            return
        cfg = merged_cfg(self._get_cfg())
        now = self._now()
        start = window_start(now, cfg['time'])
        if start is None:
            return
        today = start.date()
        week = start.isocalendar()[:2]
        do_purge = self._wx_day != today and self._load_wx()
        do_conn = (self._conn_day != today and cfg['conn_hist_keep_days'] > 0 and self._load_conn())
        do_hold = (self._hold_day != today and cfg['bbs_hold_log_keep_days'] > 0 and self._get_db is not None)
        do_inv = (self._inv_day != today and cfg['net_inventory_purge_on'] and self._load_inv())
        do_peer = self._peer_day != today and self._peer_purge_possible()
        do_fwd = self._fwd_day != today and self._fwd_purge_possible()
        do_hk = self._hk_day != today and self._hk_possible()
        do_stat = self._stat_day != today and self._get_db is not None and self._load_stat()
        do_backup = do_check = False
        if (cfg['backup_on'] or cfg['check_on']) and self._maint_possible() and self._load_jobs():
            do_backup = cfg['backup_on'] and self._backup_due(cfg, today)
            do_check = (cfg['check_on'] and start.weekday() == cfg['check_weekday']
                        and self._check_week != week)
        do_wal = self._wal_day != today and self._wal_possible()
        if not (do_purge or do_conn or do_hold or do_inv or do_peer or do_stat or do_backup or do_check
                or do_wal or do_fwd or do_hk):
            return
        # count as done before the run: a failure is not retried every 30 s (next day/week again)
        if do_purge:
            self._wx_day = today
        if do_conn:
            self._conn_day = today
        if do_hold:
            self._hold_day = today
        if do_inv:
            self._inv_day = today
        if do_peer:
            self._peer_day = today
        if do_fwd:
            self._fwd_day = today
        if do_hk:
            self._hk_day = today        # once a night, also when it was skipped for a forward (BBS-35)
        if do_stat:
            self._stat_day = today
        if do_backup:
            self._backup_day = today
        if do_check:
            self._check_week = week
        if do_wal:
            self._wal_day = today
        args = (cfg, now, do_backup, do_check, do_purge, do_conn, do_inv, do_hold, do_wal, do_peer, do_stat, do_fwd,
                do_hk)
        if self._async:
            self._thread = threading.Thread(target=self._run, args=args, name='DB-Nightjob', daemon=True)
            self._thread.start()
        else:
            self._run(*args)

    def _maint_possible(self) -> bool:
        """ backup/check: not after the db_maint module was found missing; MySQL only with DEV-DB's
        mysql_export/mysql_check (S7d) """
        if self._disabled:
            return False
        if self._is_mysql and not isinstance(self._jobs, _MysqlJobs):
            db = self._get_db() if self._get_db is not None else None
            if not has_mysql_maint(db):
                self._disable('MySQL: database layer without mysql_export/mysql_check (plan S7)')
                return False
            self._jobs = _MysqlJobs(self._get_db)
        return True

    def _wal_possible(self) -> bool:
        """ SQLite with DEV-DB's wal_checkpoint (cheap: only asked inside the night window) """
        if self._is_mysql or self._get_db is None:
            return False
        return callable(getattr(self._get_db(), 'wal_checkpoint', None))

    def _load_wx(self) -> bool:
        """ WX retention available? (imported late: DEV-APRS module may be missing) """
        if self._wx_purge is None:
            if self._get_db is None:
                self._wx_purge = False
            else:
                try:
                    fnc = importlib.import_module('ax25aprs.aprs_wx').wx_purge_old
                except (ImportError, AttributeError) as ex:
                    logger.info(f"DB-Nightjob: APRS-WX retention not available ({ex})")
                    self._wx_purge = False
                else:
                    get_db = self._get_db
                    self._wx_purge = lambda should_stop: fnc(get_db(), should_stop=should_stop)
        return self._wx_purge is not False

    def _load_conn(self) -> bool:
        """ Connection history retention available? (imported late: comes with DEV-DB's feature/db) """
        if self._conn_purge is None:
            if self._get_db is None:
                self._conn_purge = False
            else:
                try:
                    fnc = importlib.import_module('sql_db.db_conn_hist').conn_hist_purge_old
                except (ImportError, AttributeError) as ex:
                    logger.info(f"DB-Nightjob: connection history retention not available ({ex})")
                    self._conn_purge = False
                else:
                    get_db = self._get_db
                    self._conn_purge = lambda keep_days, should_stop: fnc(get_db(), keep_days=keep_days,
                                                                          should_stop=should_stop)
        return self._conn_purge is not False

    def _load_inv(self) -> bool:
        """ Network inventory retention available? (cutoffs from DEV-UserDB, imported late) """
        if self._inv_cutoffs is None:
            if self._get_db is None:
                self._inv_cutoffs = False
            else:
                try:
                    fnc = importlib.import_module('core.net_inventory.retention').purge_cutoffs
                except (ImportError, AttributeError) as ex:
                    logger.info(f"DB-Nightjob: network inventory retention not available ({ex})")
                    self._inv_cutoffs = False
                else:
                    def cutoffs(now_epoch, _fnc=fnc):
                        from cfg.popt_config import POPT_CFG
                        return _fnc(POPT_CFG.get_net_inventory_cfg(), now_epoch)
                    self._inv_cutoffs = cutoffs
        return self._inv_cutoffs is not False

    def _load_jobs(self) -> bool:
        if self._disabled:
            return False
        if self._jobs is not None:
            return True
        try:
            self._jobs = _DefaultJobs()
        except ImportError as ex:
            self._disable(f"sql_db.db_maint not available ({ex})")
            return False
        return True

    def _disable(self, reason: str):
        self._disabled = reason
        logger.info(f"DB-Nightjob: off - {reason}")

    def _backup_due(self, cfg, today) -> bool:
        if not self._backup_day_read:
            self._backup_day_read = True
            try:
                self._backup_day = self._jobs.last_backup_date(cfg)
            except Exception as ex:
                logger.warning(f"DB-Nightjob: cannot read backup dir: {ex!r}")
        return self._backup_day != today

    def _run(self, cfg, now, do_backup, do_check, do_purge=False, do_conn=False, do_inv=False, do_hold=False,
             do_wal=False, do_peer=False, do_stat=False, do_fwd=False, do_hk=False):
        try:
            if do_purge and not self._stop.is_set():
                self._current = 'APRS-WX'
                self._call('wx_purge', self._run_wx_purge)
            if do_conn and not self._stop.is_set():
                self._current = 'ConnHistory'
                self._call('conn_hist_purge', lambda: self._run_conn_purge(cfg['conn_hist_keep_days']))
            if do_hold and not self._stop.is_set():
                self._current = 'BBS-HoldLog'
                self._call('bbs_hold_log_prune', lambda: self._run_hold_prune(cfg['bbs_hold_log_keep_days']))
            if do_hk and not self._stop.is_set():
                # A7 (bbs_housekeeping.md 1, BBS>CORE-35): after the hold log, before the backup - the backup
                # then holds the box without what the housekeeping removed
                self._current = 'BBS-Housekeeping'
                self._call('bbs_housekeeping', lambda: self._run_hk(now))
            if do_inv and not self._stop.is_set():
                self._current = 'NetInventory'
                self._call('net_inventory_purge', self._run_inv_purge)
            if do_peer and not self._stop.is_set():
                self._current = 'PeerParams'
                self._call('peer_params_purge', self._run_peer_purge)
            if do_fwd and not self._stop.is_set():
                self._current = 'BBS-FwdPaths'
                self._call('bbs_fwd_paths_purge', lambda: self._run_fwd_purge(now))
            if do_stat and not self._stop.is_set():
                # after peer_params, before backup/check: the copy gets smaller (S2b)
                self._current = 'PortStat'
                self._call('stat_compaction', lambda: self._run_stat_compaction(now))
            if do_backup and not self._stop.is_set():
                self._current = 'DB-Backup'
                self._call('backup', lambda: self._jobs.backup(cfg, now, self._stop.is_set))
            if do_check and not self._stop.is_set():
                self._current = 'DB-Check'
                self._call('quick_check', lambda: self._jobs.check(cfg))
            if do_wal and not self._stop.is_set():
                # last: the backup/check readers are gone, the WAL can go back to zero (DB>CORE-10)
                self._current = 'DB-WAL'
                self._call('wal_checkpoint', self._run_wal_checkpoint)
        finally:
            self._current = ''

    def _run_wal_checkpoint(self):
        db = self._get_db()
        fnc = getattr(db, 'wal_checkpoint', None)
        return fnc('TRUNCATE') if callable(fnc) else None

    def _run_wx_purge(self):
        t0 = self._clock()
        count = self._wx_purge(self._stop.is_set)
        return _CountResult(count, self._clock() - t0)

    def _run_conn_purge(self, keep_days):
        t0 = self._clock()
        count = self._conn_purge(keep_days, self._stop.is_set)
        return _CountResult(count, self._clock() - t0, label='ConnHistory retention')

    def _run_hold_prune(self, keep_days):
        """ -> _CountResult, or None when the DB is off or has no bbs_hold_log_prune yet (before DEV-DB R41) """
        t0 = self._clock()
        prune = getattr(self._get_db(), 'bbs_hold_log_prune', None)
        if prune is None:
            return None
        count = prune(keep_days, should_stop=self._stop.is_set)
        if count is None:
            return None
        return _CountResult(count, self._clock() - t0, label='BBS hold log retention')

    def _peer_possible_db(self):
        return self._get_db() if self._get_db is not None else None

    def _peer_purge_possible(self) -> bool:
        """ only with a DB layer that has peer_params_purge (DEV-DB R43); asks nothing of the DB itself """
        try:
            return callable(getattr(self._peer_possible_db(), 'peer_params_purge', None))
        except Exception:   # noqa: a broken DB layer only skips this step, the other night jobs still run
            return False

    def _run_peer_purge(self):
        """ -> _CountResult, or None when the DB is off or has no peer_params_purge """
        t0 = self._clock()
        purge = getattr(self._peer_possible_db(), 'peer_params_purge', None)
        if purge is None:
            return None
        count = purge()
        if count is None:
            return None
        return _CountResult(count, self._clock() - t0, label='Peer params retention')

    def _hk_bbs(self):
        """ the BBS with its housekeeping step, or None """
        bbs = self._get_bbs() if self._get_bbs is not None else None
        return bbs if callable(getattr(bbs, 'housekeeping_night', None)) else None

    def _hk_possible(self) -> bool:
        """ A7: a BBS with housekeeping_night and a DB layer with DEV-DB's bbs_hk_* methods (before their pick:
            nothing, no line); BBS.housekeeping_possible() decides when it is there """
        try:
            bbs = self._hk_bbs()
            if bbs is None:
                return False
            possible = getattr(bbs, 'housekeeping_possible', None)
            if callable(possible):
                return bool(possible())
            return callable(getattr(self._peer_possible_db(), 'bbs_hk_candidates', None))
        except Exception:   # noqa: a broken BBS only skips this step, the other night jobs still run
            return False

    def _run_hk(self, now=None):
        """ -> _HkResult, or None when it was off or skipped (a forward ran; the BBS logs that itself). The BBS writes
            its own line; an error in its report is a warning, the backup runs anyway """
        bbs = self._hk_bbs()
        if bbs is None:
            return None
        db = self._peer_possible_db()
        wal_pace = getattr(db, 'wal_pace', None)
        stop = self._stop.is_set

        def pace():
            if callable(wal_pace):
                wal_pace(should_stop=stop)
        t0 = self._clock()
        report = bbs.housekeeping_night(now=now or self._now(), should_stop=stop, pace=pace)
        if not isinstance(report, dict) or report.get('off') or report.get('skipped'):
            return None
        if not report.get('error'):
            return None         # the BBS wrote its own line (BBS>CORE-35): no second one
        return _HkResult(report, self._clock() - t0)

    def _fwd_purge_possible(self) -> bool:
        """ PRIO 164 S4 (M8): only with a DB layer that has bbs_fwd_paths_delete_older (DEV-BBS, S6) """
        try:
            return callable(getattr(self._peer_possible_db(), 'bbs_fwd_paths_delete_older', None))
        except Exception:   # noqa: a broken DB layer only skips this step, the other night jobs still run
            return False

    def _run_fwd_purge(self, now=None):
        """ -> _CountResult, or None when the DB is off or has no bbs_fwd_paths_delete_older. Learnt forward paths
            not seen for fwd_paths_days (cfg/sd_mode, 3650 from the factory, always - not only in the SD mode) go """
        t0 = self._clock()
        delete = getattr(self._peer_possible_db(), 'bbs_fwd_paths_delete_older', None)
        if delete is None:
            return None
        before = (now or self._now()) - timedelta(days=fwd_paths_days())
        count = delete(before, should_stop=self._stop.is_set)
        if count is None:
            return None
        return _CountResult(count, self._clock() - t0, label='BBS forward paths retention')

    def _load_stat(self) -> bool:
        """ S2b: DEV-Statistik's compaction; missing module (before R43) = never, without a line """
        if self._stat_compact is None:
            try:
                from core.statistics.compaction import compact
            except ImportError:
                compact = False
            self._stat_compact = ((lambda db, should_stop, now: compact(db, now=now, should_stop=should_stop))
                                  if compact else False)
        return bool(self._stat_compact)

    def _run_stat_compaction(self, now=None):
        """ -> _CountResult (rows moved = minutes + hours), or None when the DB is off or the DB layer has no
        roll-up yet (empty counters) """
        t0 = self._clock()
        db = self._get_db() if self._get_db is not None else None
        if db is None or getattr(db, 'stat_roll_up', None) is None:
            return None         # DB off or a DB layer without the roll-up (compact() would return zeros)
        res = self._stat_compact(db, self._stop.is_set, now)
        if not res:
            return None
        count = int(res.get('minutes', 0) or 0) + int(res.get('hours', 0) or 0)
        return _CountResult(count, self._clock() - t0, label='Port statistics roll-up', verb='rolled up',
                            stopped=res.get('stopped'))

    def _run_inv_purge(self):
        """ -> _InvResult, or None when there is nothing to do (no cutoffs, DB off, tables not made yet) """
        t0 = self._clock()
        cutoffs = self._inv_cutoffs(int(self._epoch()))
        if not cutoffs:
            return None
        db = self._get_db() if self._get_db is not None else None
        purge = getattr(db, 'net_inventory_purge', None)
        if purge is None:
            return None
        counts = purge(dict(cutoffs), should_stop=self._stop.is_set)
        if not counts:                  # None: DB off; {}: inventory never used on this DB (DB>CORE-7)
            return None
        return _InvResult(counts, self._clock() - t0, stopped=self._stop.is_set())

    def _call(self, action, fnc):
        t0 = self._clock()
        try:
            result = fnc()
            if result is None:          # nothing to do (e.g. no inventory tables): no line, no event
                return
            line = result.line() if hasattr(result, 'line') else str(result)
            ok = bool(getattr(result, 'ok', False))
            reason = getattr(result, 'reason', '')
            level = result_level(result)
        except Exception as ex:
            ok, reason, level = False, 'error', LEVEL_ALARM
            line = f"DB {action}: FAILED (error) in {self._clock() - t0:.1f} s: {ex!r}"
        if ok:
            logger.info(f"DB-Nightjob: {line}")
        elif level == LEVEL_WARN:
            log_throttled(logger, logging.WARNING, ('db_nightjob', action), f"DB-Nightjob: {line}",
                          throttle=self._throttle)
        else:
            log_throttled(logger, logging.ERROR, ('db_nightjob', action), f"DB-Nightjob: {line}",
                          throttle=self._throttle)
        event = {'action': action, 'ok': ok, 'level': level, 'reason': reason,
                 'line': line, 'time': self._now()}
        self._last[action] = event
        for cb in list(self._listeners):
            try:
                cb(dict(event))
            except Exception as ex:
                logger.error(f"DB-Nightjob: listener failed: {ex!r}")
