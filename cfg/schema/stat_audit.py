"""
Schema of the audit export without GUI (config key 'stat_audit_export', cfg/stat_audit_export_cfg.py; DEV-Statistik
U8, core/statistics/audit_export.py). Local only (LOCAL_ONLY_SECTIONS): it writes a file on this computer.
Limits come from cfg/stat_audit_export_cfg (one source). A change takes effect after a restart.
"""
from cfg.schema import P
from cfg.stat_audit_export_cfg import LIMITS, SEVERITIES

GROUPS = {
    'stat.audit': ('Statistik: Audit-Ausleitung', 'Statistics: audit export'),
}

_OWNER = 'DEV-Statistik'
_K = 'stat_audit_export.'
_SEVERITY_NAMES = {
    'alarm': ('Alarm', 'alarm'),
    'warn': ('Warnung', 'warning'),
    'info': ('Info', 'info'),
}


def _num(key, label, help_, unit):
    return P(_K + key, 'stat.audit', label, help_, 'int', range=LIMITS[key], unit=unit, restart=True,
             owner=_OWNER)


ENTRIES = [
    P(_K + 'enabled', 'stat.audit', ('Ausleitung in eine Datei', 'Export into a file'),
      ('Schreibt die Ereignisliste und das bereinigte Log in data/logs/audit_export.log (für ein Programm, das '
       'die Datei mitliest). Ab Werk aus; ein Import schaltet sie nicht ein.',
       'Writes the event list and the cleaned log into data/logs/audit_export.log (for a program that reads '
       'the file). Off by default; an import does not switch it on.'), 'bool', restart=True, owner=_OWNER),
    _num('max_kb', ('Dateigröße', 'File size'),
         ('Ab dieser Größe wird die Datei gewechselt. Ab Werk 1024 KiB.',
          'The file rotates at this size. Default 1024 KiB.'), 'KiB'),
    _num('backups', ('Alte Dateien', 'Old files'),
         ('So viele gewechselte Dateien bleiben (.1 bis .n). Ab Werk 3.',
          'Rotated files kept (.1 to .n). Default 3.'), ''),
    _num('period_s', ('Schreibtakt', 'Write period'),
         ('Neue Zeilen werden in diesem Abstand geschrieben. Ab Werk 60 s.',
          'New lines are written at this interval. Default 60 s.'), 's'),
    P(_K + 'severities', 'stat.audit', ('Welche Ereignisse', 'Which events'),
      ('Ab Werk Alarm und Warnung. Info nur bei Bedarf: viele Zeilen. Leer = Alarm und Warnung.',
       'Default alarm and warning. Info only when needed: many lines. Empty = alarm and warning.'),
      'list', item_type='choice', choices=tuple((s, _SEVERITY_NAMES[s]) for s in SEVERITIES), max_len=3,
      restart=True, owner=_OWNER),
    P(_K + 'log', 'stat.audit', ('Auch das Log', 'Also the log'),
      ('Schreibt zusätzlich die Log-Zeilen ab WARNING (bereinigt, ohne Adressen und Passwörter). Ab Werk an.',
       'Also writes the log lines from WARNING up (cleaned, without addresses and passwords). Default on.'),
      'bool', restart=True, owner=_OWNER),
]
