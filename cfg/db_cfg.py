"""
Database settings (PLAN_DATEN S1, KOORDINATION>CONFIG-28): backend and connection data in the
config instead of constants in cfg/constant.py. Tk-free, Python >= 3.8.

    POPT_CFG.get_db_cfg() -> {'backend': 'sqlite', 'host': ..., 'port': 3306, 'name': ...,
                              'user': ..., 'password': ...}

backend   'sqlite' (data/ file) or 'mysql'
host      MySQL server; port 1..65535
name      database name (MySQL); user, password: MySQL login
password  a secret: not in a config export without its option (cfg_transfer SECRET_KEY),
          never logged (use db_cfg_for_log())

Takes effect after a restart (the database is opened at start, sql_db/db_main.py, DEV-DB B14).
Migration: a config without 'db_cfg' gets the values of cfg/constant.py once (the default
factory reads them), so an installation that changed the constants starts unchanged. After
that only the config counts. The password of the constants is taken over only when MySQL is
in use (review R17 G2): with SQLite it would only put the shipped default password into every
config file and backup. Unknown keys are kept (settings of a newer PoPT).

db_maint_cfg: nightly DB job of DEV-Core (core/db_nightjob.py), normalized here (G3).
"""
import os
import re

from cfg import constant

BACKENDS = ('sqlite', 'mysql')
DEFAULT_MYSQL_PORT = 3306
_TEXT_KEYS = ('host', 'name', 'user', 'password')


def getNew_db_cfg() -> dict:
    """ Values of cfg/constant.py (first start with this key, see module doc) """
    return dict(
        backend='mysql' if getattr(constant, 'MYSQL', False) else 'sqlite',
        host=str(getattr(constant, 'MYSQL_HOST', '')),
        port=int(getattr(constant, 'MYSQL_PORT', DEFAULT_MYSQL_PORT)),
        name=str(getattr(constant, 'MYSQL_DB', '')),
        user=str(getattr(constant, 'MYSQL_USER', '')),
        password=str(getattr(constant, 'MYSQL_PASS', '')) if getattr(constant, 'MYSQL', False) else '',
    )


def getNew_db_maint_cfg() -> dict:
    """ Nightly database job (DEV-Core S4, core/db_nightjob.py DB_MAINT_DEFAULTS; set in the
    settings with PLAN_DATEN S5). The job ignores unknown keys and adds missing ones. """
    return dict(
        backup_on=False,
        time='03:30',
        backup_dir='',
        keep_daily=3,
        keep_weekly=2,
        check_on=True,
        check_weekday=6,
        conn_hist_keep_days=365,    # days the connection history is kept, 0 = never delete (DEV-DB)
        net_inventory_purge_on=True,    # night job empties old rows of the network inventory (CORE>DB-5)
        bbs_hold_log_keep_days=90,  # days the log of held mails is kept, 0 = never delete (R41, DEV-DB)
        # R43: rows of the peer parameter table at most (sql_db/db_peer_params.PEER_PARAMS_MAX, spec
        # AX25_GEGENSTATION_PARAMETER 7); the rows not seen for the longest time are evicted (KOORDINATION>CONFIG-38)
        peer_params_max=5000,
        # R43: switch of spec AX25_GEGENSTATION_PARAMETER 5, measure the peer parameters; read by DEV-AX25
        # (ax25/ax25_l3/peer_params.enabled) at link start and at the write (KOORDINATION>CONFIG-62)
        peer_params=True,
        # C4 (user 29.12., KOORDINATION>CORE-237): a new link without XID raises its PacLen to the peer's learnt
        # paclen_min (only raising, up to the port's parm_PacLen_auto_max); off with peer_params too
        peer_paclen_auto=True,
    )


MAINT_LIMITS = {
    'keep_daily': (1, 365),
    'keep_weekly': (1, 104),
    'check_weekday': (0, 6),
    'conn_hist_keep_days': (0, 36500),  # same limit as sql_db.db_conn_hist (DB>CONFIG-3)
    'bbs_hold_log_keep_days': (0, 3650),    # same limit as sql_db.db_bbs_hold (R41)
    'peer_params_max': (100, 50000),
}
_TIME_RE = re.compile(r'^([01][0-9]|2[0-3]):[0-5][0-9]\Z')     # \Z: no trailing '\n' (RE-DOLLAR)


def valid_maint_time(text) -> bool:
    """ HH:MM of the nightly job, the same rule as normalize_db_maint_cfg (settings page of DEV-DB, DB>CONFIG-6) """
    return isinstance(text, str) and bool(_TIME_RE.fullmatch(text.strip()))


_KEEP_DAYS_KEYS = ('conn_hist_keep_days', 'bbs_hold_log_keep_days')


def _keep_days(value, key='conn_hist_keep_days') -> int:
    """ Same rule as sql_db.db_conn_hist.conn_hist_keep_days, sql_db.db_bbs_hold.hold_log_keep_days and
    core/db_nightjob (CORE>CONFIG-9): unreadable or negative -> default, above the limit -> the limit,
    0 = never delete """
    default = getNew_db_maint_cfg()[key]
    try:
        days = int(value)
    except (TypeError, ValueError):
        return default
    if days < 0:
        return default
    return min(days, MAINT_LIMITS[key][1])


def normalize_db_maint_cfg(raw) -> dict:
    """ A valid copy (G3): invalid values fall back to the default of the key. backup_dir is
    '' or an absolute path; unknown keys are kept. """
    default = getNew_db_maint_cfg()
    if not isinstance(raw, dict):
        return default
    cfg = dict(raw)
    for key in ('backup_on', 'check_on', 'net_inventory_purge_on', 'peer_params', 'peer_paclen_auto'):
        cfg[key] = cfg[key] if isinstance(cfg.get(key), bool) else default[key]
    time = cfg.get('time')
    cfg['time'] = time.strip() if isinstance(time, str) and _TIME_RE.fullmatch(time.strip()) else default['time']
    backup_dir = cfg.get('backup_dir')
    if isinstance(backup_dir, str) and (not backup_dir.strip() or os.path.isabs(backup_dir.strip())):
        cfg['backup_dir'] = backup_dir.strip()
    else:
        cfg['backup_dir'] = default['backup_dir']
    for key, (low, high) in MAINT_LIMITS.items():
        if key in _KEEP_DAYS_KEYS:
            continue
        value = cfg.get(key)
        ok = isinstance(value, int) and not isinstance(value, bool) and low <= value <= high
        cfg[key] = value if ok else default[key]
    for key in _KEEP_DAYS_KEYS:
        cfg[key] = _keep_days(cfg.get(key, default[key]), key)
    return cfg


def normalize_db_cfg(raw) -> dict:
    """ A valid copy: invalid values fall back to the default of the key. """
    default = getNew_db_cfg()
    if not isinstance(raw, dict):
        return default
    cfg = dict(raw)
    backend = str(cfg.get('backend', '')).strip().lower()
    cfg['backend'] = backend if backend in BACKENDS else default['backend']
    try:
        port = int(cfg.get('port', default['port']))
    except (TypeError, ValueError):
        port = default['port']
    cfg['port'] = port if 1 <= port <= 65535 else default['port']
    for key in _TEXT_KEYS:
        value = cfg.get(key, default[key])
        cfg[key] = value.strip() if isinstance(value, str) and key != 'password' else (
            value if isinstance(value, str) else default[key])
    return cfg


def db_cfg_for_log(cfg: dict) -> dict:
    """ Copy for log lines and displays: password replaced ('***' if set) """
    out = dict(cfg)
    if 'password' in out:
        out['password'] = '***' if out['password'] else ''
    return out
