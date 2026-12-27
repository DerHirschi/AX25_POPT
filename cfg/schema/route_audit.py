"""
Schema of the route audit thresholds (config key 'route_audit_cfg', cfg/route_audit_cfg.py; PRIO 73 R6, owner
DEV-Statistik). Only the display of suggestions depends on them: no restart, not remote (remote=False). 'hidden' is
runtime state (RUNTIME_SUBKEYS) and has no entry. Limits come from cfg/route_audit_cfg (one source).
"""
from cfg.route_audit_cfg import LIMITS, REPORT_LIMITS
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
    _num('a2_good_min', ('A2: Versuche des besseren Wegs mindestens', 'A2: tries of the better path at least'),
         ('So viele Versuche braucht der bessere Weg, damit seine Quote zählt. Ab Werk 3.',
          'The better path needs this many tries for its rate to count. Default 3.')),
    _num('a3_dead_days', ('A3: Digi nicht gehört seit', 'A3: digi not heard for'),
         ('Ein Digi eines benutzten Connect-Wegs, der so lange nicht gehört wurde (MH oder in gehörten Wegen), '
          'gilt als still. Ab Werk 30.',
          'A digi of a used connect path not heard for this long (MH or in heard paths) counts as silent. '
          'Default 30.'), 'd'),
    _num('n1_changes', ('N1: Wechsel mindestens', 'N1: changes at least'),
         ('So viele Wechsel des besten Wegs zu einem Ziel in 24 h gelten als Flattern. Ab Werk 6.',
          'This many changes of the best path to a destination within 24 h count as flapping. Default 6.')),
    _num('n3_dead_h', ('N3: Weg tot seit', 'N3: path dead for'),
         ('Meldet die Routenprüfung ein Paar aus Ziel und Nachbar so lange als tot, ohne dass es gesperrt ist, '
          'gibt es einen Vorschlag. Ab Werk 24.',
          'When the route check reports a pair of destination and neighbour as dead for this long and it is not '
          'blocked, there is a suggestion. Default 24.'), 'h'),
    _num('n4_changes', ('N4: Wechsel mindestens', 'N4: changes at least'),
         ('So viele Wechsel des besten Wegs in 24 h, an denen ein Nachbar beteiligt war, machen ihn verdächtig. '
          'Ab Werk 12.',
          'This many changes of the best path within 24 h that involve a neighbour make it suspicious. '
          'Default 12.')),
    _num('n4_dests', ('N4: Ziele mindestens', 'N4: destinations at least'),
         ('… und bei so vielen verschiedenen Zielen. Ab Werk 3.',
          '… and for this many different destinations. Default 3.')),
    _num('n5_changes', ('N5: Ping-Pong-Wechsel mindestens', 'N5: ping-pong changes at least'),
         ('So viele Wechsel in 24 h nur zwischen zwei Nachbarn gelten als Ping-Pong. Ab Werk 6.',
          'This many changes within 24 h only between two neighbours count as ping-pong. Default 6.')),
    _num('n5_diff_pct', ('N5: Qualitätsunterschied unter', 'N5: quality difference below'),
         ('Nur wenn sich die Qualität der beiden Nachbarn um weniger als so viel unterscheidet. Ab Werk 20 %.',
          'Only when the quality of the two neighbours differs by less than this. Default 20 %.'), '%'),
    _num('p1_max_hops', ('P1: Bakensprünge höchstens', 'P1: beacon hops at most'),
         ('Verlangt der eigene Bakenpfad mehr Sprünge als das und als nötig, gibt es einen Hinweis. Ab Werk 2.',
          'When the own beacon path asks for more hops than this and than needed, there is a hint. Default 2.')),
    _num('p2_share_pct', ('P2: Digi-Anteil über', 'P2: digi share above'),
         ('Ein Digi, der mehr als diesen Anteil der Funkwege von 24 h trägt, … Ab Werk 50 %.',
          'A digi that carries more than this share of the radio paths of 24 h … Default 50 %.'), '%'),
    _num('p2_silent_min', ('P2: Digi still seit', 'P2: digi silent for'),
         ('… und so lange nicht gehört wurde, gibt einen Hinweis. Ab Werk 30.',
          '… and was not heard for this long gives a hint. Default 30.'), 'min'),
    _num('b1_path_days', ('B1: Ziel nicht gesehen seit', 'B1: destination not seen for'),
         ('Kam so lange keine Forward-Mail mehr über einen Weg zu diesem Ziel, gilt der Weg als tot. Ab Werk 30.',
          'When no forward mail came over any path to this destination for this long, the path counts as dead. '
          'Default 30.'), 'd'),
    _num('b1_partner_days', ('B1: Partner ohne gute Sitzung seit', 'B1: partner without a good session for'),
         ('Ein Partner mit wartenden Mails, der so lange keine erfolgreiche Sitzung hatte, gilt als tot. '
          'Ab Werk 7.',
          'A partner with mails waiting and no successful session for this long counts as dead. Default 7.'), 'd'),
    _num('b2_max_hops', ('B2: Hops höchstens', 'B2: hops at most'),
         ('Ein Weg mit mehr Boxen als das gilt als teuer. Ab Werk 6.',
          'A path over more boxes than this counts as costly. Default 6.')),
    _num('b2_gain', ('B2: Umweg ab', 'B2: detour from'),
         ('So viele Hops mehr als ein Weg über einen anderen eigenen Partner gelten als Umweg. Ab Werk 2.',
          'This many hops more than a path over another own partner count as a detour. Default 2.')),
    _num('b4_err_h', ('B4: Fehler seit', 'B4: errors for'),
         ('Hat ein Partner so lange nur Fehler oder ist seine letzte, fehlgeschlagene Sitzung so alt, '
          'forwardet er schlecht. Ab Werk 24.',
          'When a partner has had only errors for this long, or its last, failed session is this old, it '
          'forwards badly. Default 24.'), 'h'),
    _num('b4_bad_pct', ('B4: Erfolg unter', 'B4: success below'),
         ('Erfolgsquote der letzten Sitzungen (seit Start der BBS), unter der ein Partner schlecht forwardet. '
          'Ab Werk 50 %.',
          'Success rate of the last sessions (since the BBS started) below which a partner forwards badly. '
          'Default 50 %.'), '%'),
    _num('b4_min_tries', ('B4: Sitzungen mindestens', 'B4: sessions at least'),
         ('Erst ab so vielen Sitzungen seit Start zählt die Erfolgsquote. Ab Werk 5.',
          'The success rate counts only from this many sessions since the start. Default 5.')),
    _num('b5_queue_h', ('B5: Mail wartet seit', 'B5: mail waiting for'),
         ('Wartet eine Mail so lange auf einen Partner, staut die Queue. Ab Werk 24.',
          'When a mail waits this long for a partner, the queue is stuck. Default 24.'), 'h'),
    _num('b5_tries', ('B5: Versuche mindestens', 'B5: tries at least'),
         ('Ein Queue-Eintrag mit so vielen Versuchen hängt. Ab Werk 5.',
          'A queue entry with this many tries hangs. Default 5.')),
    _num('b5_queue_n', ('B5: Einträge mehr als', 'B5: entries more than'),
         ('Mehr offene Einträge als das für einen Partner gelten als Stau. Ab Werk 20.',
          'More open entries than this for one partner count as a jam. Default 20.')),
    _num('b9_slow_h', ('B9: Mails langsamer als', 'B9: mails slower than'),
         ('Brauchen die Mails eines Partners im Mittel so lange bis hierher, ist der Weg langsam. Ab Werk 6.',
          'When the mails of a partner take this long to us on the median, the way is slow. Default 6.'), 'h'),
    _num('b9_min_n', ('B9: Mails mindestens', 'B9: mails at least'),
         ('Erst ab so vielen Mails eines Partners in 30 Tagen bewertet B9 die Laufzeit. Ab Werk 5.',
          'B9 rates the transit time only from this many mails of a partner in 30 days. Default 5.')),
    _num('b10_wait_h', ('B10: FWDNEG-Entwurf wartet seit', 'B10: FWDNEG draft waiting for'),
         ('Wartet ein ausgehandelter FWDNEG-Entwurf so lange auf den Sysop, meldet B10 ihn. Ab Werk 24.',
          'When a negotiated FWDNEG draft waits this long for the sysop, B10 reports it. Default 24.'), 'h'),
    P('route_audit_cfg.report_auto', 'stat.route_audit',
      ('Bericht an Sysops automatisch', 'Report to sysops automatically'),
      ('Schickt den Sysops der beteiligten Boxen ihre offenen BBS-Vorschläge als PN an SYSOP@Box, je Box höchstens '
       'einmal je Intervall und nur bei Änderungen. Ab Werk aus.',
       'Sends the sysops of the boxes involved their open BBS suggestions as PN to SYSOP@box, per box at most once '
       'per interval and only after changes. Off by default.'), 'bool', owner=_OWNER),
    P('route_audit_cfg.report_days', 'stat.route_audit',
      ('Bericht an Sysops: Intervall', 'Report to sysops: interval'),
      ('Höchstens ein automatischer Bericht je Box in so vielen Tagen. Ab Werk 30 (monatlich).',
       'At most one automatic report per box in this many days. Default 30 (monthly).'), 'int',
      range=REPORT_LIMITS['report_days'], unit='d', owner=_OWNER),
]
