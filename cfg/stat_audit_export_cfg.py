"""
Settings of the audit export without GUI (DEV-Statistik U8, core/statistics/audit_export.py). Tk-free.
Config key 'stat_audit_export', local only (cfg/schema LOCAL_ONLY_SECTIONS): it writes the event list and the
cleaned log ring into data/logs/audit_export.log. Off by default; an import never switches it on.

enabled     file export on/off
max_kb      size of the file before it rotates (KiB)
backups     rotated files kept (.1 .. .n)
period_s    write every n seconds
severities  events written: 'alarm', 'warn', 'info' ('info' only on request: many lines)
log         also write the log ring (WARNING and worse)

The values equal core/statistics/audit_export.DEFAULTS / LIMITS and core/statistics/audit.AUDIT_SEVERITIES.
Written out here: cfg.popt_config imports this module, importing core from there is a circular import;
tests/test_cfg_stat_audit_export.py checks they stay equal. The core normalizes again when it reads them.
"""
CFG_KEY = 'stat_audit_export'

LIMITS = {
    'max_kb':   (16, 65536),
    'backups':  (1, 9),
    'period_s': (10, 3600),
}
SEVERITIES = ('alarm', 'warn', 'info')
DEFAULT_SEVERITIES = ('alarm', 'warn')


def getNew_stat_audit_export_cfg() -> dict:
    return {
        'enabled': False,
        'max_kb': 1024,
        'backups': 3,
        'period_s': 60,
        'severities': list(DEFAULT_SEVERITIES),
        'log': True,
    }
