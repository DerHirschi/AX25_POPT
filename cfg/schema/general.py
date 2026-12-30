"""
Schema of general settings: log files (config key 'log_cfg', cfg/logger_config.py) and units
(config key 'unit_cfg', cfg/units.py). Ranges come from those modules, no second source.
Guestbook of the node CLI (key 'guestbook', cfg/guestbook_cfg.py, DEV-CLI).
Log settings are not remote: shorter retention from afar could wipe the traces of an intrusion.
"""
from cfg.guestbook_cfg import LIMITS as GUESTBOOK_LIMITS
from cfg.logger_config import LOG_LIMITS, DUMP_LIMITS
from cfg.schema import P
from cfg.units import IMPERIAL, METRIC, UNIT_SYSTEMS, WIND_UNITS

GROUPS = {
    'general':       ('Allgemein', 'General'),
    'general.log':   ('Logdateien', 'Log files'),
    'general.units': ('Einheiten', 'Units'),
    'general.guestbook': ('Gästebuch (Node-CLI)', 'Guestbook (node CLI)'),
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
    P('log_cfg.dump_on', 'general.log', ('Stations-Dump', 'Station dump'),
      ('Schreibt im Abstand unten den Laufzustand (Ports, Verbindungen, Warteschlangen; nur Zahlen) nach '
       'popt_dump.jsonl. Für Dauerläufe. Ab Werk aus.',
       'Writes the running state (ports, links, queues; numbers only) to popt_dump.jsonl at the interval below. '
       'For long runs. Off by default.'),
      'bool', owner='DEV-Logs'),
    P('log_cfg.dump_min', 'general.log', ('Abstand Stations-Dump', 'Station dump interval'),
      ('So oft wird der Stations-Dump geschrieben.', 'How often the station dump is written.'),
      'int', range=DUMP_LIMITS['dump_min'][1:], unit='min', owner='DEV-Logs'),
    P('shutdown_cfg.disconnect_timeout', 'general', ('Beenden: Zeit zum Trennen', 'Shutdown: time to disconnect'),
      ('Beim Beenden werden alle Verbindungen erst sauber getrennt, nach dieser Zeit hart. 0 = sofort hart.',
       'At shutdown all links are first disconnected cleanly, after this time hard. 0 = hard at once.'),
      'int', range=(0, DISCONNECT_TIMEOUT_MAX), unit='s', owner='DEV-Core'),
    # R82 (KOORDINATION>CORE-251, user decision): station ID flag A + send filter (cli_station_ident_login.md 2.5)
    P('ansi_cfg.display', 'general', ('ANSI darstellen', 'Show ANSI'),
      ('PoPT zeigt ANSI-Farben im QSO an und meldet das der Gegenstation (Flag A in der Kennung). Stationen ohne '
       'A bekommen Text ohne ESC-Sequenzen. Startwert für neue Kanäle. Ab Werk aus.',
       'PoPT shows ANSI colours in the QSO and tells the peer (flag A in its ID). Stations without A get text '
       'without ESC sequences. Start value for new channels. Off by default.'),
      'bool', remote=True, owner='DEV-Core'),
    # guestbook (cfg/guestbook_cfg.py): the switch stays local, an import never switches it on
    P('guestbook.on', 'general.guestbook', ('Gästebuch ein', 'Guestbook on'),
      ('Besucher können sich im Node ins Gästebuch eintragen. Ab Werk aus.',
       'Visitors can sign the guestbook of the node. Off by default.'),
      'bool', owner='DEV-CLI'),
    P('guestbook.flood_interval_min', 'general.guestbook', ('Abstand je Rufzeichen', 'Interval per call'),
      ('Höchstens ein Eintrag je Rufzeichen in dieser Zeit, 0 = keine Grenze.',
       'At most one entry per call in this time, 0 = no limit.'),
      'int', range=GUESTBOOK_LIMITS['flood_interval_min'], unit='min', remote=True, owner='DEV-CLI'),
    P('guestbook.flood_per_day', 'general.guestbook', ('Einträge je Rufzeichen und Tag', 'Entries per call and day'),
      ('Höchstens so viele Einträge je Rufzeichen in 24 h, 0 = keine Grenze.',
       'At most this many entries per call in 24 h, 0 = no limit.'),
      'int', range=GUESTBOOK_LIMITS['flood_per_day'], remote=True, owner='DEV-CLI'),
    P('guestbook.keep', 'general.guestbook', ('Gespeicherte Einträge', 'Entries kept'),
      ('So viele Einträge bleiben gespeichert, ältere werden gelöscht.', 'This many entries are kept, older ones are deleted.'),
      'int', range=GUESTBOOK_LIMITS['keep'], remote=True, owner='DEV-CLI'),
    P('unit_cfg.unit_system', 'general.units', ('Einheitensystem', 'Unit system'), None,
      'choice', choices=tuple((name, _SYSTEM_NAMES.get(name, (name, name))) for name in UNIT_SYSTEMS),
      owner=_OWNER),
    P('unit_cfg.wind_unit', 'general.units', ('Windgeschwindigkeit', 'Wind speed'), None,
      'choice', choices=tuple((name, _WIND_NAMES.get(name, (name, name))) for name in WIND_UNITS),
      owner=_OWNER),
]
