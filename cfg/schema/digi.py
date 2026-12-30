"""
Schema of the digipeater settings per station (digi_cfg.<call>.*, cfg/default_config.getNew_digi_cfg,
read by ax25/ax25_ports/ax25Port.py and ax25/ax25_l3/ax25Digi.py), DEV-AX25. So far only the keys of
PRIO 38 D3/D4/S10 (R24) and R25A and since B26 (R82) the older keys too. Only keys getNew_digi_cfg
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
# B26: field ranges of the older keys = gui/settings/digi_model.LIMITS (tests/test_ax25_digi_schema_b26.py)
MAX_BUFF_MAX = 100000
MAX_N2_MAX = 15
RX_FAIL_SEC_RANGE = (10, 3600)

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
    # R47 (DEV-NetRom BEFUND_DIGI_L2_R46 6.4): TNN behaviour as options, all as before by default
    P(_DIGI + 'downlink_path', 'digi', ('Weg der Weiterverbindung', 'Path of the onward link'),
      ('Verwalteter Digi. full (ab Werk): der Weg des Anrufers, wie er ist. entry (wie TNN): erster Digi des '
       'Anrufers, der eigene Eintrag und der Rest; die Digis dazwischen fallen weg.',
       'Managed digi. full (default): the caller\'s path as it is. entry (like TNN): the caller\'s first digi, our '
       'entry and the rest; the digis between them are dropped.'),
      'choice', choices=(('full', ('voller Weg', 'full path')), ('entry', ('wie TNN', 'like TNN'))), owner=_OWNER),
    P(_DIGI + 'collision_ssid', 'digi', ('Andere SSID bei belegter Adresse', 'Other SSID if the address is in use'),
      ('Verwalteter Digi: Ist die Adresse der Weiterverbindung schon belegt, geht sie mit dem eigenen Eintrag unter '
       'der nächsten freien SSID hinaus. Aus (ab Werk, wie TNN): DM an den Anrufer.',
       'Managed digi: if the address of the onward link is in use, it goes out with our entry under the next free '
       'SSID. Off (default, like TNN): DM to the caller.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'ssid_port_ui_only', 'digi', ('SSID = Port nur für UI', 'SSID = port for UI only'),
      ('Connects nur über das Stationsrufzeichen selbst und den Alias; Sendeport dann aus der MH-Liste (wie TNN). '
       'Aus (ab Werk): die SSID wählt auch für Connects den Port.',
       'Connects only via the station callsign itself and the alias; the TX port then comes from the MH list '
       '(like TNN). Off (default): the SSID picks the port for connects too.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'ui_port_ssid', 'digi', ('UI: Empfangsport als SSID', 'UI: receiving port as SSID'),
      ('UI über die SSID-Portweiche: Der eigene Eintrag bekommt die Nummer des Empfangsports als SSID, damit '
       'Antworten zurückfinden (wie TNN). Aus (ab Werk): SSID bleibt.',
       'UI through the SSID port switch: our entry gets the number of the receiving port as SSID, so answers find '
       'their way back (like TNN). Off (default): the SSID stays.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'alias_any_ssid', 'digi', ('Alias mit jeder SSID', 'Alias with any SSID'),
      ('Der Alias gilt mit jeder SSID (wie TNN). Aus (ab Werk): nur genau wie eingetragen.',
       'The alias matches with every SSID (like TNN). Off (default): only exactly as entered.'),
      'bool', owner=_OWNER),
    # B26 (R82 gap audit group B): the older keys
    P(_DIGI + 'digi_enabled', 'digi', ('Digipeater an', 'Digipeater on'),
      ('Diese Station wiederholt Frames, die über sie laufen. Ab Werk aus.',
       'This station repeats frames routed through it. Off by default.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'managed_digi', 'digi', ('Verwalteter Digi', 'Managed digi'),
      ('An (ab Werk): eigene Verbindung zu jeder Seite (L2-Digi, eigene Quittungen). Aus: einfacher Digi, '
       'Frames werden nur wiederholt.',
       'On (default): a link of its own to each side (L2 digi, own acknowledgements). Off: simple digi, frames '
       'are only repeated.'),
      'bool', owner=_OWNER),
    P(_DIGI + 'max_buff', 'digi', ('Puffer bis RNR (Byte)', 'Buffer until RNR (bytes)'),
      ('Verwalteter Digi, nur mit „RNR ab Frames“ 0: RNR, wenn mehr Byte als hier warten. 0 = keine Grenze.',
       'Managed digi, only with "RNR from frames" 0: RNR when more bytes than this wait. 0 = no limit.'),
      'int', range=(0, MAX_BUFF_MAX), owner=_OWNER),
    P(_DIGI + 'max_n2', 'digi', ('Wiederholungen (N2) bis RNR', 'Retries (N2) until RNR'),
      ('Verwalteter Digi: RNR an die andere Seite, wenn eine Seite so oft wiederholen musste. 0 = aus.',
       'Managed digi: RNR to the other side when one side had to retry this often. 0 = off.'),
      'int', range=(0, MAX_N2_MAX), owner=_OWNER),
    P(_DIGI + 'last_rx_fail_sec', 'digi', ('Aufbau aufgeben nach (s)', 'Give up setup after (s)'),
      ('Verwalteter Digi: Kommt vom Rufenden so lange nichts (kein SABM), solange die Weiterverbindung noch im '
       'Aufbau ist, gilt der Aufbau als gescheitert.',
       'Managed digi: when nothing (no SABM) comes from the caller for this long while the onward link is still '
       'being set up, the setup counts as failed.'),
      'int', range=RX_FAIL_SEC_RANGE, owner=_OWNER),
    P(_DIGI + 'digi_ssid_port', 'digi', ('Alter Schalter: SSID = Port', 'Old switch: SSID = port'),
      ('Nur wenn „Sendeport-Regel“ leer ist: Die SSID des Digi-Rufzeichens ist der Sendeport. Gewinnt vor '
       '„Port aus MH-Liste“.',
       'Only when "TX port rule" is empty: the SSID of the digi callsign is the TX port. Wins over "port from MH '
       'list".'),
      'bool', owner=_OWNER),
    P(_DIGI + 'digi_auto_port', 'digi', ('Alter Schalter: Port aus MH-Liste', 'Old switch: port from MH list'),
      ('Nur wenn „Sendeport-Regel“ leer ist und SSID = Port aus: Sendeport aus der MH-Liste.',
       'Only when "TX port rule" is empty and SSID = port is off: TX port from the MH list.'),
      'bool', owner=_OWNER),
]
ENTRIES = [entry for entry in _ALL if entry['path'].split('.')[-1] in _KEYS]
