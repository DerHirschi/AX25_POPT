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
that only the config counts. Unknown keys are kept (settings of a newer PoPT).
"""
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
        password=str(getattr(constant, 'MYSQL_PASS', '')),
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
    )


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
