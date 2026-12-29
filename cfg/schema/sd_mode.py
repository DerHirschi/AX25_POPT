"""
Schema of the SD card protection mode (config key 'sd_mode_cfg', cfg/sd_mode.py; PRIO 164 S2, owner DEV-Core).
Local only (LOCAL_ONLY_SECTIONS): it is about the disk of this computer. Read once at the start (restart). The
intervals apply while the mode is active; fwd_paths_days always. Limits come from cfg/sd_mode (one source).
"""
from cfg.schema import P
from cfg.sd_mode_const import LIMITS, MODES

GROUPS = {
    'system.sd_mode': ('System: SD-Karten schonen', 'System: protect SD cards'),
}

_OWNER = 'DEV-Core'

_MODE_LABELS = {'auto': ('automatisch', 'automatic'), 'on': ('an', 'on'), 'off': ('aus', 'off')}


def _num(key, label, help_, unit):
    return P('sd_mode_cfg.' + key, 'system.sd_mode', label, help_, 'int', range=LIMITS[key], unit=unit,
             restart=True, owner=_OWNER)


ENTRIES = [
    P('sd_mode_cfg.mode', 'system.sd_mode', ('SD-Schonmodus', 'SD protection mode'),
      ('Schreibt seltener auf den Datenträger, damit eine SD-Karte länger hält. Automatisch: an auf einem '
       'Raspberry Pi oder wenn die Daten auf einer SD-Karte oder einem USB-Stick liegen. Preis: Bei Stromausfall '
       'fehlen höchstens die Werte der eingestellten Takte; die Datenbank bleibt heil. Ab Werk automatisch.',
       'Writes less often to the disk so that an SD card lasts longer. Automatic: on on a Raspberry Pi or when the '
       'data is on an SD card or USB stick. Price: a power cut loses at most the values of the intervals set; the '
       'database stays intact. Default automatic.'),
      'choice', choices=tuple((m, _MODE_LABELS[m]) for m in MODES), restart=True, owner=_OWNER),
    _num('checkpoint_idle_s', ('Datenbank zurückschreiben nach', 'Write the database back after'),
         ('Neue Datenbank-Seiten gehen nach so viel Ruhe in die Datenbankdatei (nur im SD-Modus). Ab Werk 600 s.',
          'New database pages go into the database file after this much quiet (SD mode only). Default 600 s.'),
         's'),
    _num('stat_flush_s', ('Statistik schreiben alle', 'Write statistics every'),
         ('Statistik, Verbindungen und Wetter sammeln sich im Speicher und gehen als ein Block in die Datenbank '
          '(nur im SD-Modus). Ab Werk 600 s.',
          'Statistics, connections and weather collect in memory and go into the database as one block '
          '(SD mode only). Default 600 s.'), 's'),
    _num('autosave_min', ('Automatisch sichern alle', 'Autosave every'),
         ('MH-Liste, Benutzer-Datenbank und Einstellungen werden höchstens so oft gesichert, nur bei Änderungen '
          '(nur im SD-Modus). Ab Werk 240 min.',
          'MH list, user database and settings are saved at most this often, only when changed (SD mode only). '
          'Default 240 min.'), 'min'),
    _num('notify_beat_s', ('Laufzeit-Datei schreiben alle', 'Write the uptime file every'),
         ('So oft schreiben die Benachrichtigungen ihre Laufzeit-Datei (nur im SD-Modus). Ab Werk 1800 s.',
          'This often the notifications write their uptime file (SD mode only). Default 1800 s.'), 's'),
    _num('fwd_paths_days', ('BBS-Forward-Wege aufbewahren', 'Keep BBS forward paths'),
         ('Gelernte Forward-Wege, die so lange nicht mehr gesehen wurden, löscht der Nachtjob (immer, auch ohne '
          'SD-Modus). Ab Werk 3650 Tage.',
          'Learnt forward paths not seen for this long are deleted by the night job (always, also without SD '
          'mode). Default 3650 days.'), 'd'),
]
