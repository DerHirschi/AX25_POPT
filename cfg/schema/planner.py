"""
Schema of the planner settings (config key 'planner_cfg', cfg/planner_cfg.py; PRIO 69, owner DEV-Scheduler,
SCHEDULER>CONFIG-1). history_file, history_file_max_kb and cmd_enabled are local only (LOCAL_FIELDS): never
written remotely, an import keeps the local value. No entry is remote yet (DEV-Scheduler/DEV-PRP decide).
Limits come from cfg/planner_cfg (one source).
"""
from cfg.planner_cfg import CATCHUP_CHOICES, LIMITS
from cfg.schema import P

GROUPS = {
    'planner': ('Planer', 'Planner'),
    'planner.history': ('Planer: Verlauf', 'Planner: history'),
}

_OWNER = 'DEV-Scheduler'
_CATCHUP_NAMES = {
    'none': ('nicht nachholen', 'do not catch up'),
    'once': ('einmal nachholen', 'catch up once'),
}
_K = 'planner_cfg.'


# switches the planner does not use yet (SCHEDULER>CONFIG-2/-3): S7, S1b, CMD (F9); max_search_years is not
# passed on yet. Remove a key here when its stage is merged.
NOT_YET = frozenset(('gate_advances', 'interval_grid', 'burst_spread_s',      # catchup(_max_min): L5, R43
                     'cmd_enabled', 'max_search_years',      # history_file(_max_kb): S1b in R39 (SCHEDULER>CONFIG-5)
                     'gui_refresh_s'))     # R43 gap audit: no reader; gate_advances acts only on planner-polled entries,
                                           # all tasks today are polled by the tasker (self_polled)
_NOT_YET_TEXT = (' Noch ohne Wirkung (kommt später).', ' No effect yet (comes later).')


def _help(key, help_):
    if key not in NOT_YET:
        return help_
    return help_[0] + _NOT_YET_TEXT[0], help_[1] + _NOT_YET_TEXT[1]


def _bool(key, group, label, help_):
    return P(_K + key, group, label, _help(key, help_), 'bool', owner=_OWNER)


def _num(key, group, label, help_, unit=''):
    return P(_K + key, group, label, _help(key, help_), 'int', range=LIMITS[key], unit=unit, owner=_OWNER)


ENTRIES = [
    _num('history_max', 'planner.history', ('Verlauf im Speicher', 'History in memory'),
         ('So viele Einträge hält der Verlauf im Speicher.', 'The history keeps this many records in memory.')),
    _bool('history_file', 'planner.history', ('Verlauf über Neustart', 'History over a restart'),
          ('Der Verlauf wird in eine Datei geschrieben und überlebt den Neustart. Nur lokal einstellbar.',
           'The history is written to a file and survives a restart. Set locally only.')),
    _num('history_file_max_kb', 'planner.history', ('Größe der Verlaufsdatei', 'Size of the history file'),
         ('Darüber wird die Datei rotiert. Nur lokal einstellbar.', 'Above this the file is rotated. Set locally only.'),
         unit='KB'),
    _bool('log_skips', 'planner.history', ('Übersprungene Läufe', 'Skipped runs'),
          ('Übersprungene Läufe kommen in den Verlauf; aus: nur die Zähler.',
           'Skipped runs go into the history; off: counters only.')),
    _bool('gate_advances', 'planner', ('Gesperrter Termin rückt vor', 'Closed gate moves on'),
          ('Ist ein Termin gesperrt, rückt der Plan zum nächsten vor. Aus: wie bisher.',
           'When a run is closed by its gate the plan moves on to the next one. Off: as before.')),
    _bool('interval_grid', 'planner', ('Feste Intervall-Raster', 'Fixed interval grid'),
          ('Intervalle laufen auf einem festen Raster statt ab dem letzten Lauf.',
           'Intervals run on a fixed grid instead of from the last run.')),
    P(_K + 'catchup', 'planner', ('Verpasste Läufe', 'Missed runs'),
      _help('catchup', ('Nicht nachholen: verpasste Läufe entfallen. Einmal nachholen: einer wird nachgeholt, wenn er nicht zu '
       'alt ist.',
       'Do not catch up: missed runs are dropped. Catch up once: one is caught up when it is not too old.')),
      'choice', choices=tuple((mode, _CATCHUP_NAMES[mode]) for mode in CATCHUP_CHOICES), owner=_OWNER),
    _num('catchup_max_min', 'planner', ('Nachholen bis', 'Catch up within'),
         ('So spät darf ein verpasster Lauf noch nachgeholt werden.', 'A missed run is caught up only this late.'),
         unit='min'),
    _num('max_search_years', 'planner', ('Suchgrenze Kalender', 'Calendar search limit'),
         ('So weit sucht der Planer nach dem nächsten Termin.', 'The planner searches this far for the next run.'),
         unit='a'),
    _num('burst_spread_s', 'planner', ('Funk-Einträge verteilen', 'Spread radio entries'),
         ('Fallen mehrere Funk-Einträge auf denselben Zeitpunkt, werden sie über so viele Sekunden verteilt. '
          '0 = aus.',
          'Radio entries due at the same time are spread over this many seconds. 0 = off.'),
         unit='s'),
    _num('gui_refresh_s', 'planner', ('Fenster auffrischen', 'Window refresh'),
         ('So oft frischt das Planer-Fenster seine Anzeige auf.', 'How often the planner window refreshes.'),
         unit='s'),
    _bool('cmd_enabled', 'planner', ('Connect+Befehl-Einträge', 'Connect+command entries'),
          ('Erlaubt Einträge, die eine Station connecten und dort Befehle senden. Nur lokal einstellbar; '
           'ab Werk aus.',
           'Allows entries that connect a station and send commands there. Set locally only; off by default.')),
    _bool('status_next', 'planner', ('Nächsten Termin in der Statusleiste zeigen', 'Show the next run in the status bar'),
          ('Zeigt unten rechts den nächsten geplanten Lauf (z. B. Bake in 4 min). Klick öffnet den Planer.',
           'Shows the next planned run at the bottom right (e.g. beacon in 4 min). A click opens the planner.')),
]
