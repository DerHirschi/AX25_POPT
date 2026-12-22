"""
Schema of the route audit thresholds (config key 'route_audit_cfg', cfg/route_audit_cfg.py; PRIO 73 R6, owner
DEV-Statistik). Only the display of suggestions depends on them: no restart, not remote (remote=False). 'hidden' is
runtime state (RUNTIME_SUBKEYS) and has no entry. Limits come from cfg/route_audit_cfg (one source).
"""
from cfg.route_audit_cfg import LIMITS
from cfg.schema import P

GROUPS = {
    'stat.route_audit': ('Statistik: Routen-Audit', 'Statistics: route audit'),
}

_OWNER = 'DEV-Statistik'


def _num(key, label, help_, unit=''):
    return P('route_audit_cfg.' + key, 'stat.route_audit', label, help_, 'int', range=LIMITS[key], unit=unit,
             owner=_OWNER)


ENTRIES = [
    _num('window_days', ('Zeitraum', 'Period'),
         ('So viele Tage Routendaten lesen die Regeln. Ab Werk 30.',
          'The rules read this many days of route data. Default 30.'), 'd'),
    _num('a1_direct_days', ('A1: direkt gehört seit', 'A1: heard directly within'),
         ('Eine Station, die so lange direkt gehört wurde, braucht keinen Digi-Weg. Ab Werk 7.',
          'A station heard directly within this time needs no digi path. Default 7.'), 'd'),
    _num('a2_min_tries', ('A2: Versuche mindestens', 'A2: tries at least'),
         ('Erst ab so vielen Verbindungsversuchen bewertet A2 einen Weg. Ab Werk 5.',
          'A2 rates a path only after this many connect tries. Default 5.')),
    _num('a2_bad_pct', ('A2: schlecht unter', 'A2: bad below'),
         ('Erfolgsquote, unter der ein Weg als schlecht gilt. Ab Werk 30 %.',
          'Success rate below which a path counts as bad. Default 30 %.'), '%'),
    _num('a2_good_pct', ('A2: gut ab', 'A2: good from'),
         ('Erfolgsquote, ab der ein anderer Weg als gut gilt. Ab Werk 70 %.',
          'Success rate from which another path counts as good. Default 70 %.'), '%'),
    _num('a2_good_min', ('A2: gute Verbindungen mindestens', 'A2: good connects at least'),
         ('So viele erfolgreiche Verbindungen braucht der bessere Weg. Ab Werk 3.',
          'The better path needs this many successful connects. Default 3.')),
    _num('a3_dead_days', ('A3: unbenutzt seit', 'A3: unused for'),
         ('Ein Eintrag, der so lange nicht benutzt wurde, gilt als verwaist. Ab Werk 30.',
          'An entry unused for this long counts as orphaned. Default 30.'), 'd'),
    _num('n1_changes', ('N1: Wechsel mindestens', 'N1: changes at least'),
         ('So viele Wechsel der besten Route im Zeitraum gelten als unruhig. Ab Werk 6.',
          'This many changes of the best route in the period count as unsteady. Default 6.')),
    _num('n3_dead_h', ('N3: Nachbar still seit', 'N3: neighbour silent for'),
         ('Ein NET/ROM-Nachbar, so lange ohne Meldung, gilt als weg. Ab Werk 24.',
          'A NET/ROM neighbour without a report for this long counts as gone. Default 24.'), 'h'),
]
