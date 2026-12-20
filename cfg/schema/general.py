"""
Schema of general settings: log files (config key 'log_cfg', cfg/logger_config.py) and units
(config key 'unit_cfg', cfg/units.py). Ranges come from those modules, no second source.
Log settings are not remote: shorter retention from afar could wipe the traces of an intrusion.
"""
from cfg.logger_config import LOG_LIMITS
from cfg.schema import P
from cfg.units import IMPERIAL, METRIC, UNIT_SYSTEMS, WIND_UNITS

GROUPS = {
    'general':       ('Allgemein', 'General'),
    'general.log':   ('Logdateien', 'Log files'),
    'general.units': ('Einheiten', 'Units'),
}

# = core/shutdown_disconnect.DISCONNECT_TIMEOUT_MAX (DEV-Core); not imported: cfg does not load core
DISCONNECT_TIMEOUT_MAX = 120

_OWNER = 'DEV-Config'
_SYSTEM_NAMES = {METRIC: ('Metrisch (km, °C, hPa)', 'Metric (km, °C, hPa)'),
                 IMPERIAL: ('Imperial (mi, °F, inHg)', 'Imperial (mi, °F, inHg)')}
_WIND_NAMES = {'': ('nach Einheitensystem', 'by unit system')}

ENTRIES = [
    P('log_cfg.retention_days', 'general.log', ('Logdateien aufbewahren', 'Keep log files'),
      ('Ältere Logdateien werden gelöscht.', 'Older log files are deleted.'),
      'int', range=LOG_LIMITS['retention_days'][1:], unit='d', owner=_OWNER),
    P('log_cfg.max_mb', 'general.log', ('Größe einer Logdatei', 'Size of a log file'),
      ('Danach beginnt eine neue Datei.', 'Then a new file starts.'),
      'int', range=LOG_LIMITS['max_mb'][1:], unit='MB', restart=True, owner=_OWNER),
    P('log_cfg.files', 'general.log', ('Anzahl Logdateien', 'Number of log files'),
      ('So viele Dateien je Log werden behalten.', 'This many files per log are kept.'),
      'int', range=LOG_LIMITS['files'][1:], restart=True, owner=_OWNER),
    P('log_cfg.cmd_log', 'general.log', ('Befehls-Log', 'Command log'),
      ('Schreibt die Befehle der Benutzer in cmd<Datum>.log.', 'Writes the commands of the users to cmd<date>.log.'),
      'bool', owner='DEV-CLI'),
    P('shutdown_cfg.disconnect_timeout', 'general', ('Beenden: Zeit zum Trennen', 'Shutdown: time to disconnect'),
      ('Beim Beenden werden alle Verbindungen erst sauber getrennt, nach dieser Zeit hart. 0 = sofort hart.',
       'At shutdown all links are first disconnected cleanly, after this time hard. 0 = hard at once.'),
      'int', range=(0, DISCONNECT_TIMEOUT_MAX), unit='s', owner='DEV-Core'),
    P('unit_cfg.unit_system', 'general.units', ('Einheitensystem', 'Unit system'), None,
      'choice', choices=tuple((name, _SYSTEM_NAMES.get(name, (name, name))) for name in UNIT_SYSTEMS),
      owner=_OWNER),
    P('unit_cfg.wind_unit', 'general.units', ('Windgeschwindigkeit', 'Wind speed'), None,
      'choice', choices=tuple((name, _WIND_NAMES.get(name, (name, name))) for name in WIND_UNITS),
      owner=_OWNER),
]
