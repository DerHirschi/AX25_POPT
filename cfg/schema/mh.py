"""
Schema of the station alarm settings of the MH list (config key 'mh_cfg', cfg/default_config.getNew_MH_cfg,
read by ax25/ax25_util/ax25MHList.py; R41 S3, doc/specs/station_alarm.txt). Alarm history lists and the takeover
marker alarm_v2 are runtime data (RUNTIME_SUBKEYS), not in the schema.
"""
from cfg.schema import P

# = ax25MHList.ALARM_INT_RANGE (written out: cfg must not import ax25; tests/test_cfg_mh_alarm.py compares)
ALARM_INT_RANGE = {
    'parm_rare_days':        (0, 30),
    'parm_rare_window':      (7, 62),
    'parm_alarm_per_call_h': (0, 168),
    'parm_alarm_flood_h':    (1, 1000),
}
ALARM_LIST_MAX = 200        # = core/call_pattern.MAX_WILDCARDS

GROUPS = {
    'mh': ('MH-Liste und Stations-Alarm', 'MH list and station alarm'),
}

_OWNER = 'DEV-Statistik'

ENTRIES = [
    P('mh_cfg.parm_new_call_alarm', 'mh', ('Alarm bei neuer Station', 'Alarm on a new station'),
      ('Stations-Alarm, wenn eine Station zum ersten Mal gehört wird.',
       'Station alarm when a station is heard for the first time.'),
      'bool', remote=True, owner=_OWNER),
    P('mh_cfg.parm_distance_alarm', 'mh', ('Alarm ab Entfernung', 'Alarm from distance'),
      ('Stations-Alarm, wenn eine Station mindestens so weit entfernt ist, 0 = aus.',
       'Station alarm when a station is at least this far away, 0 = off.'),
      'int', range=(0, 20000), unit='km', remote=True, owner=_OWNER),
    P('mh_cfg.parm_lastseen_alarm', 'mh', ('Alarm: wieder da', 'Alarm: back again'),
      ('Stations-Alarm, wenn eine Station so viele Tage nicht gehört wurde und wieder da ist, 0 = aus. '
       'Ab Werk 30.',
       'Station alarm when a station has not been heard for this many days and is back, 0 = off. Default 30.'),
      'int', range=(0, 3650), unit='d', remote=True, owner=_OWNER),
    # PRIO 170 (DEV-Core): the switch of the whole station, formerly only the GUI's gui_cfg_dx_alarm
    P('mh_cfg.parm_dx_alarm_on', 'mh', ('DX-Alarm', 'DX alarm'),
      ('Schaltet den DX-Alarm der Station: Alarmsymbol, Ton, GPIO, Auto-Tracer und den Start des DX-Modus. '
       'Aus: Alarme stehen weiter in der Liste und gehen an die Benachrichtigung. Ab Werk an.',
       'Switches the station\'s DX alarm: alarm symbol, sound, GPIO, auto tracer and the start of the DX mode. '
       'Off: alarms are still listed and go to the notification. On from the factory.'),
      'bool', remote=True, owner='DEV-Core'),
    P('mh_cfg.parm_alarm_ports', 'mh', ('Alarm-Ports', 'Alarm ports'),
      ('Ports, auf denen der Stations-Alarm gilt.', 'Ports the station alarm applies to.'),
      'list', item_type='port_id', remote=True, owner=_OWNER),
    # Retention (DEV-Cleanup 13g); ranges = ax25MHList.MH_LIMITS. Not remote: a low value deletes MH entries.
    P('mh_cfg.parm_mh_max_entries', 'mh', ('MH: höchstens Einträge', 'MH: at most entries'),
      ('Einträge (Station je Port) über alle Ports; die am längsten nicht gehörten gehen zuerst. '
       'AXIP-Stationen, eigene Stationen und die DX-Alarm-Liste bleiben immer.',
       'Entries (station per port) over all ports; those heard longest ago go first. '
       'AXIP stations, own stations and the DX alarm list always stay.'),
      'int', range=(100, 100000), owner=_OWNER),
    P('mh_cfg.parm_mh_max_routes', 'mh', ('MH: Wege je Station', 'MH: routes per station'),
      ('Gespeicherte Digipeater-Wege je Eintrag, die ältesten gehen zuerst.',
       'Stored digipeater routes per entry, the oldest go first.'),
      'int', range=(5, 1000), owner=_OWNER),
    P('mh_cfg.parm_mh_max_to_calls', 'mh', ('MH: Ziele je Station', 'MH: destinations per station'),
      ('Gespeicherte Ziele je Eintrag, die am längsten nicht gesehenen gehen zuerst.',
       'Stored destinations per entry, those seen longest ago go first.'),
      'int', range=(5, 1000), owner=_OWNER),
    # PRIO 162 (DEV-Core, range = core/ext_process/rx_quality.RXQ_DAYS_RANGE). Remote (audit B33, N172/N173): a
    # lower value drops days - from the net a step-up and a notice (net_admin._mh_widened), not a refusal.
    P('mh_cfg.parm_rxq_days', 'mh', ('MH: Tage Empfangsgüte', 'MH: days of receive quality'),
      ('Tage, die die Empfangsgüte von Dire-Wolf-Stationen im MH-Eintrag bleibt (Tageswerte). Ab Werk 90.',
       'Days the receive quality of Dire Wolf stations stays with the MH entry (day values). Default 90.'),
      'int', range=(7, 365), unit='d', remote=True, owner='DEV-Core'),
    # read and written by ax25MHList get/set_alarm_cfg (values DEV-Statistik, STATISTIK>CONFIG-6)
    P('mh_cfg.parm_alarm_auto_reset_min', 'mh', ('Alarm automatisch zurücksetzen', 'Reset alarm automatically'),
      ('Minuten, nach denen der Stations-Alarm von selbst zurückgesetzt wird, 0 = erst beim Zurücksetzen von Hand.',
       'Minutes after which the station alarm resets itself, 0 = only when reset by hand.'),
      'int', range=(0, 1440), unit='min', remote=True, owner=_OWNER),
    P('mh_cfg.parm_distance_direct_only', 'mh', ('Entfernungsalarm nur direkt', 'Distance alarm only direct'),
      ('Entfernungsalarm nur für direkt gehörte Stationen, nicht über Digis.',
       'Distance alarm only for stations heard directly, not via digis.'),
      'bool', remote=True, owner=_OWNER),
    # station alarm R41 S3 (DEV-Statistik, STATISTIK>CONFIG-9; doc/specs/station_alarm.txt section 3)
    P('mh_cfg.parm_rare_alarm', 'mh', ('Alarm: selten gehört', 'Alarm: rarely heard'),
      ('Stations-Alarm für eine Station, die an wenigen der letzten Tage gehört wurde. Ab Werk an.',
       'Station alarm for a station heard on few of the last days. Default on.'),
      'bool', remote=True, owner=_OWNER),
    P('mh_cfg.parm_rare_days', 'mh', ('Selten: an höchstens Tagen', 'Rare: on at most days'),
      ('Als selten gilt eine Station, die an höchstens so vielen Tagen gehört wurde. Ab Werk 2.',
       'A station counts as rare when heard on at most this many days. Default 2.'),
      'int', range=ALARM_INT_RANGE['parm_rare_days'], unit='d', remote=True, owner=_OWNER),
    P('mh_cfg.parm_rare_window', 'mh', ('Selten: Zeitraum', 'Rare: period'),
      ('So viele der letzten Tage, an denen PoPT lief, werden gezählt. Ab Werk 30.',
       'This many of the last days with PoPT running are counted. Default 30.'),
      'int', range=ALARM_INT_RANGE['parm_rare_window'], unit='d', remote=True, owner=_OWNER),
    P('mh_cfg.parm_unknown_alarm', 'mh', ('Alarm: unbekannte Station', 'Alarm: unknown station'),
      ('Stations-Alarm für eine Station, die nicht in der User-DB steht. Ab Werk aus.',
       'Station alarm for a station not in the user DB. Default off.'),
      'bool', remote=True, owner=_OWNER),
    P('mh_cfg.alarm_white', 'mh', ('Immer Alarm (Muster)', 'Always alarm (patterns)'),
      ('Rufzeichen oder Muster mit * und ?, z. B. DL* oder *-15. Ohne - gilt das Muster für jede SSID.',
       'Calls or patterns with * and ?, e.g. DL* or *-15. Without - the pattern covers every SSID.'),
      'list', item_type='call_pattern', max_len=ALARM_LIST_MAX, remote=True, owner=_OWNER),
    P('mh_cfg.alarm_black', 'mh', ('Nie Alarm (Muster)', 'Never alarm (patterns)'),
      ('Rufzeichen oder Muster mit * und ?. Bei Gleichstand gewinnt diese Liste.',
       'Calls or patterns with * and ?. On a tie this list wins.'),
      'list', item_type='call_pattern', max_len=ALARM_LIST_MAX, remote=True, owner=_OWNER),
    P('mh_cfg.parm_alarm_per_call_h', 'mh', ('Je Station höchstens alle', 'Per station at most every'),
      ('Dieselbe Station löst höchstens einmal in so vielen Stunden einen Alarm aus, 0 = immer. Ab Werk 6.',
       'The same station raises an alarm at most once in this many hours, 0 = always. Default 6.'),
      'int', range=ALARM_INT_RANGE['parm_alarm_per_call_h'], unit='h', remote=True, owner=_OWNER),
    P('mh_cfg.parm_alarm_flood_h', 'mh', ('Höchstens Alarme je Stunde', 'At most alarms per hour'),
      ('Flutbremse: mehr Alarme je Stunde werden nur gezählt. Ab Werk 20.',
       'Flood brake: more alarms per hour are only counted. Default 20.'),
      'int', range=ALARM_INT_RANGE['parm_alarm_flood_h'], remote=True, owner=_OWNER),
]
