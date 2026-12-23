"""
Schema of the digipeater settings per station (digi_cfg.<call>.*, cfg/default_config.getNew_digi_cfg,
read by ax25/ax25_ports/ax25Port.py and ax25/ax25_l3/ax25Digi.py), DEV-AX25. So far only the keys of
PRIO 38 D3/D4/S10 (R24) and R25A; the older keys follow with DEV-AX25 (SC2). Only keys getNew_digi_cfg
has get an entry, so the file fits branches with and without the newest keys (like cfg/schema/ft.py).
Not remote: every value changes what the digipeater sends on air. Read per frame or link, no restart.
Missing or bad values fall back to the defaults in the digi code (old configs, imports).
"""
from cfg.default_config import getNew_digi_cfg
from cfg.schema import P

# = ax25/ax25_ports/ax25Port.DIGI_MAX_VIAS (not imported, the schema stays light;
# tests/test_cfg_schema.py checks both are equal). AX.25: at most 8 repeaters in the address field.
DIGI_MAX_VIAS = 8
RNR_FRAMES_FACTOR_MAX = 10      # B-0273, field range of the digi tab
UI_DUPE_SEC_MAX = 600           # R43 gap audit: field range of the digi tab (ui_dupe_sec)

GROUPS = {
    'digi': ('Digipeater', 'Digipeater'),
}

_OWNER = 'DEV-AX25'
_DIGI = 'digi_cfg.*.'
_KEYS = frozenset(getNew_digi_cfg())

_ALL = [
    P(_DIGI + 'max_vias', 'digi', ('Höchstens Digis im Weg', 'At most digis in the path'),
      ('Frames mit mehr Digipeatern im Adressfeld werden nicht weitergegeben.',
       'Frames with more digipeaters in the address field are not repeated.'),
      'int', range=(1, DIGI_MAX_VIAS), owner=_OWNER),
    P(_DIGI + 'rnr_frames_factor', 'digi', ('RNR ab Frames (× MaxFrame)', 'RNR from frames (× MaxFrame)'),
      ('Verwalteter Digi: RNR, wenn mehr als Faktor × MaxFrame Frames warten. 0 = alte Grenze in Byte (max_buff).',
       'Managed digi: RNR when more than factor × MaxFrame frames wait. 0 = old limit in bytes (max_buff).'),
      'int', range=(0, RNR_FRAMES_FACTOR_MAX), owner=_OWNER),
    P(_DIGI + 'digi_dm_on_fail', 'digi', ('DM bei Fehlschlag', 'DM on failure'),
      ('Verwalteter Digi: Der Rufende bekommt ein DM, wenn der Aufbau zur Gegenstation scheitert.',
       'Managed digi: the caller gets a DM when the link to the other station cannot be set up.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'ui_mh_rx_port', 'digi', ('UI auf dem Empfangsport', 'UI on the receiving port'),
      ('Sendeport-Regel „MH“: UI-Frames (kein Ziel zum Nachschlagen) gehen auf dem Port raus, auf dem sie '
       'empfangen wurden. Aus: sie werden nicht weitergegeben.',
       'TX port rule "MH": UI frames (no target to look up) go out on the port they were received on. '
       'Off: they are not repeated.'),
      'bool', owner=_OWNER),
    # R43 gap audit (KOORDINATION>AX25-60): the PRIO 38 D5 keys
    P(_DIGI + 'tx_port_rule', 'digi', ('Sendeport-Regel', 'TX port rule'),
      ('Leer: aus den beiden alten Schaltern (SSID vor MH). ssid = SSID des Digi-Rufzeichens ist die Portnummer, '
       'mh = Port aus der MH-Liste, rx = Empfangsport.',
       'Empty: from the two old switches (SSID before MH). ssid = SSID of the digi callsign is the port number, '
       'mh = port from the MH list, rx = receiving port.'),
      'choice', choices=(('', ('alte Schalter', 'old switches')), ('ssid', ('SSID = Port', 'SSID = port')),
                         ('mh', ('MH-Liste', 'MH list')), ('rx', ('Empfangsport', 'Receiving port'))),
      owner=_OWNER),
    P(_DIGI + 'digi_alias', 'digi', ('Digi-Alias', 'Digi alias'),
      ('Zusätzliches Rufzeichen (genau, mit SSID), für das dieser Digi auch wiederholt. Leer = keins.',
       'Extra callsign (exact, with SSID) this digi also repeats for. Empty = none.'),
      'str', max_len=9, owner=_OWNER),
    P(_DIGI + 'ui_dupe_sec', 'digi', ('UI-Duplikate (s)', 'UI duplicates (s)'),
      ('Dasselbe UI-Frame wird in dieser Zeit nur einmal wiederholt, z. B. wenn es über einen zweiten Digi noch '
       'einmal ankommt. 0 = aus.',
       'The same UI frame is repeated only once within this time, e.g. when it comes in again from another '
       'digi. 0 = off.'),
      'int', range=(0, UI_DUPE_SEC_MAX), owner=_OWNER),
    # R46 S2, S3 (DEV-NetRom BEFUND_DIGI_L2_R46 B2, B3)
    P(_DIGI + 'station_ports_only', 'digi', ('Nur auf Ports der Station', 'Only on ports of the station'),
      ('Der Digi arbeitet nur auf Ports, auf denen seine Station (bzw. die Station des Alias) eingetragen ist. '
       'Aus (ab Werk): auf jedem Port, auf dem ein Frame für ihn ankommt.',
       'The digi works only on ports where its station (or the station of the alias) is entered. Off (default): '
       'on every port a frame for it comes in.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'UI_short_via', 'digi', ('UI: Weg kürzen', 'UI: shorten path'),
      ('Verwalteter Digi: schon wiederholte Digis fallen aus dem Weg eines UI-Frames. Ab Werk aus (AX.25 und TNN '
       'kürzen nie; Empfänger sehen sonst den Weg nicht mehr).',
       'Managed digi: digis already repeated are dropped from the path of a UI frame. Off by default (AX.25 and '
       'TNN never shorten; receivers would no longer see the path).'),
      'bool', owner=_OWNER),
    # R46 S1 (DEV-NetRom BEFUND_DIGI_L2_R46 B1)
    P(_DIGI + 'digi_ssids', 'digi', ('Digi-SSIDs', 'Digi SSIDs'),
      ('Nur für ein Stationsrufzeichen ohne SSID: Für diese SSIDs (1–15) arbeitet der Digi auch. Leer = jede SSID, '
       'zu der es einen Port mit derselben Nummer gibt. Andere SSIDs gehören anderen Geräten: kein DM, kein '
       'Digipeat.',
       'Only for a station callsign without SSID: the digi also works for these SSIDs (1–15). Empty = every SSID '
       'with a port of the same number. Other SSIDs belong to other devices: no DM, no digipeat.'),
      'list', item_type='int', range=(1, 15), max_len=15, owner=_OWNER),
]
ENTRIES = [entry for entry in _ALL if entry['path'].split('.')[-1] in _KEYS]
