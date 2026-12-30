"""
Schema of the network inventory switches (config key 'net_inventory', cfg/net_inventory_cfg.py; PRIO 63 B2,
owner DEV-UserDB). Nothing is remote: the inventory stores data of the net on this node, a decision of the local
sysop. Limits come from cfg/net_inventory_cfg.LIMITS (one source).
"""
from cfg.net_inventory_cfg import LIMITS
from cfg.schema import P

GROUPS = {
    'net_inventory': ('Netz-Inventar', 'Network inventory'),
    'net_inventory.src': ('Netz-Inventar: Quellen', 'Network inventory: sources'),
    'net_inventory.pos': ('Netz-Inventar: Positionen', 'Network inventory: positions'),
    'net_inventory.load': ('Netz-Inventar: Last', 'Network inventory: load'),
    'net_inventory.keep': ('Netz-Inventar: Aufbewahrung', 'Network inventory: retention'),
}

_OWNER = 'DEV-UserDB'
_K = 'net_inventory.'


def _src(key, label):
    return P(_K + key, 'net_inventory.src', label,
             ('Diese Quelle trägt ins Netz-Inventar ein. Ab Werk an; wirkt nur mit dem Hauptschalter.',
              'This source feeds the network inventory. On by default; only with the master switch.'),
             'bool', owner=_OWNER)


_KEEP_HELP = (' Der Nachtlauf löscht ältere Daten in kleinen Portionen. 0 = nie löschen; kleinere Werte als 7 '
              'gelten als 7 Tage.',
              ' The night job deletes older data in small portions. 0 = never delete; values below 7 count as '
              '7 days.')


def _keep(key, label, what):
    return _num(key, 'net_inventory.keep', label, (what[0] + _KEEP_HELP[0], what[1] + _KEEP_HELP[1]), unit='d')


def _num(key, group, label, help_, unit=''):
    return P(_K + key, group, label, help_, 'int', range=LIMITS[key], unit=unit, owner=_OWNER)


ENTRIES = [
    P(_K + 'enabled', 'net_inventory', ('Netz-Inventar ein', 'Network inventory on'),
      ('Sammelt Nodes, BBS, Digis und Stationen aus den Quellen unten in eigene Tabellen der PoPT-Datenbank. '
       'Ab Werk aus.',
       'Collects nodes, BBS, digis and stations from the sources below into tables of their own in the PoPT '
       'database. Off by default.'),
      'bool', owner=_OWNER),
    _src('src_nr', ('NET/ROM', 'NET/ROM')),
    _src('src_mh', ('Monitor (MH)', 'Monitor (MH)')),
    _src('src_aprs_rf', ('APRS über Funk', 'APRS over radio')),
    P(_K + 'src_aprs_is', 'net_inventory.src', ('APRS-IS', 'APRS-IS'),
      ('Stationen aus APRS-IS als Fundort fürs Call-Audit („wo wurde der Call gesehen“). Ab Werk aus. Empfohlen, '
       'wenn der APRS-IS-Filter eng ist (Umkreis bis 1000 km oder b/, p/ …); mit weltweitem Filter kommt nichts '
       'hinein. APRS-IS löst nie einen Alarm aus.',
       'Stations from APRS-IS as a place seen for the call audit ("where was the call seen"). Off by default. '
       'Recommended with a narrow APRS-IS filter (range up to 1000 km or b/, p/ ...); with a worldwide filter '
       'nothing comes in. APRS-IS never raises an alarm.'),
      'bool', owner=_OWNER),
    _num('ais_day_max', 'net_inventory.src', ('APRS-IS: neue Calls je Tag', 'APRS-IS: new calls per day'),
         ('Höchstens so viele neue Rufzeichen aus APRS-IS je Tag (UTC); weitere werden nur gezählt.',
          'At most this many new calls from APRS-IS per day (UTC); more are only counted.')),
    _src('src_bbs', ('BBS', 'BBS')),
    _src('src_conn', ('Verbindungen', 'Connections')),
    _num('pull_s', 'net_inventory', ('Abfrage-Abstand', 'Poll interval'),
         ('So oft holt das Inventar neue Einträge aus den Quellen.', 'How often the inventory fetches new entries.'),
         unit='s'),
    _num('pos_min_move_m', 'net_inventory.pos', ('Mindestbewegung', 'Minimum move'),
         ('Kleinere Positionsänderungen werden nicht gespeichert.', 'Smaller position changes are not stored.'),
         unit='m'),
    _num('pos_track_s', 'net_inventory.pos', ('Abstand Spurpunkte', 'Track point interval'),
         ('Höchstens ein Spurpunkt je mobiler Station in dieser Zeit.',
          'At most one track point per mobile station in this time.'),
         unit='s'),
    _num('pos_jump_km', 'net_inventory.pos', ('Sprunggrenze', 'Jump limit'),
         ('Ein Sprung weiter als das gilt erst nach Bestätigung (unten).',
          'A jump farther than this counts only after confirmation (below).'),
         unit='km'),
    _num('pos_confirm_n', 'net_inventory.pos', ('Bestätigungen für Sprung', 'Confirmations of a jump'),
         ('So oft muss die neue Position gemeldet werden.', 'This many reports of the new position are needed.')),
    _num('rank_expire_d', 'net_inventory', ('Einstufung verfällt nach', 'Rank expires after'),
         ('Ohne neue Meldung fällt die Einstufung einer Station nach dieser Zeit zurück.',
          'Without a new report the rank of a station falls back after this time.'),
         unit='d'),
    _num('buffer_max', 'net_inventory.load', ('Puffer höchstens', 'Buffer at most'),
         ('Höchstens so viele Einträge im Puffer; darüber wird verworfen und gezählt.',
          'At most this many entries in the buffer; more are dropped and counted.')),
    _num('batch_max_items', 'net_inventory.load', ('Einträge je Lieferung', 'Entries per delivery'),
         ('Eine Lieferung einer Quelle mit mehr Einträgen wird ganz verworfen und gezählt.',
          'A delivery of a source with more entries is dropped as a whole and counted.')),
    _num('tx_max_items', 'net_inventory.load', ('Sichtungen je Transaktion', 'Sightings per transaction'),
         ('Höchstens so viele Sichtungen schreibt das Inventar in einer Datenbank-Transaktion.',
          'At most this many sightings are written in one database transaction.')),
    _num('tx_pause_ms', 'net_inventory.load', ('Pause zwischen Transaktionen', 'Pause between transactions'),
         ('Wartezeit zwischen zwei Datenbank-Transaktionen, damit andere Zugriffe drankommen.',
          'Wait between two database transactions, so other accesses get their turn.'),
         unit='ms'),
    _keep('keep_station_d', ('Stationen', 'Stations'),
          ('Stationen ohne Sichtung; mit User-DB-Eintrag: immer.',
           'Stations without a sighting; user DB entries stay.')),
    _keep('keep_link_d', ('Verbindungswege', 'Links'),
          ('Wege zwischen Stationen ohne Sichtung.', 'Links between stations without a sighting.')),
    _keep('keep_seen_day_d', ('Sichtungen je Tag', 'Sightings per day'),
          ('Tageszeilen „wann wo gehört“.', 'Day rows "when heard where".')),
    _keep('keep_link_day_d', ('Wege je Tag', 'Links per day'),
          ('Tageszeilen der Wege (Zahl, Qualität).', 'Day rows of links (count, quality).')),
    _keep('keep_pos_hist_d', ('Positionswechsel', 'Position changes'),
          ('Gespeicherte Positionswechsel.', 'Stored position changes.')),
    _keep('keep_seen_ais_d', ('Sichtungen über APRS-IS', 'Sightings over APRS-IS'),
          ('Tageszeilen aus APRS-IS (Calls aus aller Welt).', 'Day rows from APRS-IS (calls worldwide).')),
    _keep('keep_pos_mobile_d', ('Positionen beweglicher Stationen', 'Positions of mobile stations'),
          ('Positionswechsel beweglicher Stationen.', 'Position changes of mobile stations.')),
    _keep('keep_event_d', ('Ereignisse', 'Events'),
          ('Ereignisse (neue Station, Typ-, Softwarewechsel).', 'Events (new station, type, software change).')),
    _num('udb_wx_age_d', 'net_inventory.keep', ('User-DB: reine WX-Einträge', 'User DB: pure WX entries'),
         ('Reine APRS-WX-Einträge der User-DB (ohne Verbindung, Rechte, Sysop-Angaben) so lange ohne Sichtung '
          'behalten. 0 = nie; kleinere Werte als 30 gelten als 30 Tage. Wirkt nur mit dem Netz-Inventar.',
          'Keep pure APRS-WX entries of the user DB (no connection, rights, sysop data) this long without a '
          'sighting. 0 = never; values below 30 count as 30 days. Only with the network inventory.'),
         unit='d'),
]
