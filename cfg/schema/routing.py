"""
Schema of the routing settings (config key 'routing', core/routing/config.py getNew_routing_cfg).
Local only (LOCAL_ONLY_SECTIONS, L17): nothing here is remote. Every change takes effect without
a restart (RoutingAdmin.apply_config -> engine.reload_config).
Limits come from the routing modules, never a second copy (tests/test_routing_cfg_schema.py).
Not described here (tables, DEV-Config): links, local, check.blocked, auto.ports, ip.routes, ip.arp,
ip.ports. Internal: version, cli_rights, migrated_from.
"""
from cfg.schema import P
from core.routing.bridge import CLASSES
from core.routing.config import AUTO_LIMITS, AUTO_SWITCHES, CHECK_LIMITS, CHECK_SWITCHES
from core.routing.constants import PARAM_LIMITS
from core.routing.debug_log import CATEGORIES, DEBUG_LIMITS, DEBUG_SWITCHES
from core.routing.ip.ip_config import LIMITS_RANGE

_OWNER = 'DEV-NetRom'

GROUPS = {
    'routing':        ('Routing: Node', 'Routing: node'),
    'routing.params': ('Routing: Parameter (PARMS)', 'Routing: parameters (PARMS)'),
    'routing.auto':   ('Routing: Autorouting', 'Routing: autorouting'),
    'routing.check':  ('Routing: Wege-Prüfung', 'Routing: route check'),
    'routing.bridge': ('Routing: Export zwischen Netzarten', 'Routing: export between network types'),
    'routing.ip':     ('Routing: IP', 'Routing: IP'),
    'routing.debug':  ('Routing: Diagnose', 'Routing: diagnostics'),
}


def _rng(limits: dict, key: str) -> tuple:
    """ (low, high) of a (default, low, high) table """
    return tuple(limits[key][1:])


# ---- node -----------------------------------------------------------------------------------
_NODE = [
    P('routing.enabled', 'routing', ('Routing ein', 'Routing on'),
      ('Ohne Node-Rufzeichen bleibt das Routing aus.', 'Without a node call routing stays off.'),
      'bool', owner=_OWNER),
    P('routing.node_call', 'routing', ('Node-Rufzeichen', 'Node call'),
      ('Leer = das erste Stationsrufzeichen mit Node-Port.', 'Empty = the first station call with a node port.'),
      'call', owner=_OWNER),
    P('routing.alias', 'routing', ('Node-Alias', 'Node alias'),
      ('Höchstens 6 Zeichen; leer = aus dem Rufzeichen.', 'At most 6 characters; empty = from the call.'),
      'str', max_len=6, owner=_OWNER),
]

# ---- PARMS (TNN names, core/routing/admin.PARMS_TAB / L4PARMS_TAB) ---------------------------
# key: (label DE, label EN, help DE, help EN, unit)
_PARAM_TEXT = {
    'min_quality': ('Min-Quality', 'Min-Quality',
                    'Kleinste Qualität, die in NET/ROM-Broadcasts eingeht (PARMS 17).',
                    'Lowest quality taken from NET/ROM broadcasts (PARMS 17).', ''),
    'l3_max_lt':   ('L3-MaxLT', 'L3-MaxLT', 'Höchste Laufzeit-Stufe eines Ziels (PARMS 18).',
                    'Highest hop limit of a destination (PARMS 18).', ''),
    'infocast':    ('Infocast', 'Infocast', 'Abstand der Meldungen an TNN-Nachbarn in 10 s (PARMS 19).',
                    'Interval of the updates to TNN neighbours in 10 s (PARMS 19).', ''),
    'broadcast':   ('Broadcast', 'Broadcast',
                    'Abstand der NET/ROM-Broadcasts (PARMS 20; THENET: Minuten, sonst 10 s).',
                    'Interval of the NET/ROM broadcasts (PARMS 20; THENET: minutes, else 10 s).', ''),
    'lifetime':    ('Lifetime', 'Lifetime', 'TTL eigener L3-Frames (PARMS 21).',
                    'TTL of own L3 frames (PARMS 21).', ''),
    't_window':    ('T-Window', 'T-Window', 'L4-Fenster (PARMS 22).', 'L4 window (PARMS 22).', ''),
    'l4_bsytim':   ('L4-Bsytim', 'L4-Bsytim', 'Faktor auf die Laufzeit (SRTT) für den Busy-/Request-Timer T3 (PARMS 23).',
                    'Factor on the round trip time (SRTT) for the busy/request timer T3 (PARMS 23).', ''),
    'l4_retrans':  ('L4-Retrans', 'L4-Retrans', 'Faktor auf die Laufzeit (SRTT) für den Wiederhol-Timer T1 (PARMS 24).',
                    'Factor on the round trip time (SRTT) for the retransmit timer T1 (PARMS 24).', ''),
    'l4_acktim':   ('L4-Acktim', 'L4-Acktim', 'Faktor auf die Laufzeit (SRTT) für den Quittungs-Timer T2 (PARMS 25).',
                    'Factor on the round trip time (SRTT) for the ack timer T2 (PARMS 25).', ''),
    'timeout':     ('Timeout', 'Timeout', 'L4-Verbindung ohne Verkehr wird getrennt (PARMS 13).',
                    'An L4 connection without traffic is closed (PARMS 13).', 's'),
    'l4_timeout':  ('L4-Timeout', 'L4-Timeout', 'N--Link auf Anforderung fällt ohne L3-Verkehr (L4PARMS 6).',
                    'An N- link on demand drops without L3 traffic (L4PARMS 6).', 's'),
    'l3_max_time': ('L3-MaxTime', 'L3-MaxTime', '0 = aus (PARMS 2).', '0 = off (PARMS 2).', ''),
    'test_ssid':   ('TestSSID', 'TestSSID', 'SSID der L+-Messverbindung (PARMS 10).',
                    'SSID of the L+ test connect (PARMS 10).', ''),
    'autoipr':     ('AutoIPR', 'AutoIPR',
                    'IP-Routen aus INP: 0 aus, 1 ein, 2 + Host-Prüfung, 3 + gleiches /8 (PARMS 12).',
                    'IP routes from INP: 0 off, 1 on, 2 + host check, 3 + same /8 (PARMS 12).', ''),
    'max_nodes':   ('Max. Ziele', 'Max. destinations', 'Höchstzahl der Ziele in der Node-Liste.',
                    'Highest number of destinations in the node list.', ''),
    'cir_hang':    ('Hänger nach', 'Hanging after',
                    'Ein Kreis in Aufbau oder Abbau gilt danach als hängend (Überwachung).',
                    'A circuit in setup or disconnect counts as hanging after this (monitoring).', 's'),
}
_PARAMS = [P(f'routing.params.{key}', 'routing.params', (t[0], t[1]), (t[2], t[3]), 'int',
             range=tuple(PARAM_LIMITS[key]), unit=t[4], owner=_OWNER)
           for key, t in _PARAM_TEXT.items()]

# ---- autorouting (TNN L4AUTO) ------------------------------------------------------------------
_AUTO_TEXT = {
    'max_km':      (('Höchstabstand', 'Max. distance'), ('0 = ohne Grenze.', '0 = no limit.'), 'km'),
    'max_links':   (('Höchstzahl Auto-Links', 'Max. auto links'), (), ''),
    'idle_min':    (('Ruhezeit bis Abbau', 'Idle time before removal'), (), 'min'),
    'unknown':     (('Unbekannter Abstand zulassen', 'Allow unknown distance'),
                    ('Stationen ohne Locator bekommen trotzdem einen Auto-Link.',
                     'Stations without a locator get an auto link anyway.'), ''),
    'lock_export': (('Neue Auto-Links: Export sperren', 'New auto links: lock export'),
                    ('Was ein neuer Auto-Link meldet, geht an keinen anderen Link.',
                     'What a new auto link announces goes to no other link.'), ''),
    'lock_transit': (('Neue Auto-Links: Transit sperren', 'New auto links: lock transit'),
                     ('Kein Durchgangsverkehr zwischen einem neuen Auto-Link und anderen Links.',
                      'No transit traffic between a new auto link and other links.'), ''),
}
_AUTO = [P(f'routing.auto.{key}', 'routing.auto', label, hlp,
           'int' if key in AUTO_LIMITS else 'bool',
           range=_rng(AUTO_LIMITS, key) if key in AUTO_LIMITS else None, unit=unit, owner=_OWNER)
         for key, (label, hlp, unit) in _AUTO_TEXT.items()]

# ---- route check / stabilisation (BERICHT_PHASE7.md 7.1) ----------------------------------------
_CHECK_TEXT = {
    'min_gap':          (('Mindestabstand der Prüfungen', 'Min. gap between checks'), (), 's'),
    'per_dest':         (('Prüfungen je Ziel und Tag', 'Checks per destination and day'), (), ''),
    'bytes_hour':       (('Prüf-Bytes je Stunde', 'Check bytes per hour'), (), 'B'),
    'timeout':          (('Zeitlimit einer Prüfung', 'Timeout of a check'), (), 's'),
    'fail_count':       (('Fehlschläge bis Verdacht', 'Failures until suspect'), (), ''),
    'fail_window':      (('Zeitfenster der Fehlschläge', 'Window of the failures'), (), 'min'),
    'ok_count':         (('Erfolge bis Freigabe', 'Successes until release'), (), ''),
    'max_block':        (('Längste Sperre', 'Longest lock'), (), 'min'),
    'keep_days':        (('Verlauf aufbewahren', 'Keep history'), (), 'd'),
    'probation_factor': (('Bewährung: Startfaktor', 'Probation: start factor'),
                         ('Wird je Stufe halbiert.', 'Halved per step.'), ''),
    'probation_step':   (('Bewährung: Minuten je Stufe', 'Probation: minutes per step'), (), 'min'),
    'backoff_max':      (('Längste verdoppelte Sperre', 'Longest doubled lock'), (), 'min'),
    'recheck_min':      (('Abstand der Nachprüfungen', 'Interval of rechecks'),
                         ('0 = automatisch (Zeitfenster / Fehlschläge, mindestens Mindestabstand).',
                          '0 = automatic (window / failures, at least the min. gap).'), 'min'),
    'passive':          (('Passiv auswerten', 'Evaluate passively'),
                         ('Echte Verbindungen werden als Prüfung gezählt.', 'Real connections count as checks.'), ''),
    'effect':           (('Ergebnis wirkt auf Wege', 'Result affects routes'),
                         ('Aus = nur beobachten.', 'Off = observe only.'), ''),
    'on_demand':        (('Prüfung bei Bedarf', 'Check on demand'), (), ''),
    'cyclic':           (('Zyklische Prüfung', 'Cyclic check'), (), ''),
    'alternatives':     (('Ersatzwege nutzen', 'Use alternative routes'), (), ''),
    'history':          (('Verlauf schreiben', 'Write history'), (), ''),
    'verify':           (('Manuelle Meldungen nachprüfen', 'Verify manual reports'),
                         ('„no route“/„loop“ von Hand: Verdacht und eine Nachprüfung.',
                          "Manual 'no route'/'loop': suspect and one recheck."), ''),
    'backoff':          (('Sperre verdoppeln', 'Double the lock'),
                         ('Gescheiterte Bewährung verdoppelt die Sperre.', 'A failed probation doubles the lock.'), ''),
}
_CHECK = [P(f'routing.check.{key}', 'routing.check', label, hlp,
            'int' if key in CHECK_LIMITS else 'bool',
            range=_rng(CHECK_LIMITS, key) if key in CHECK_LIMITS else None, unit=unit, owner=_OWNER)
          for key, (label, hlp, unit) in _CHECK_TEXT.items()]
_CHECK.append(P('routing.check.links', 'routing.check', ('Geprüfte Links', 'Checked links'),
                ('Leer = alle Links.', 'Empty = all links.'), 'list', item_type='call', owner=_OWNER))

# ---- export between network types (core/routing/bridge.py) -------------------------------------
_CLASS_NAMES = {'local': ('Lokal', 'Local'), 'netrom': ('NET/ROM', 'NET/ROM'), 'inp': ('INP', 'INP'),
                'flexnet': ('FlexNet', 'FlexNet')}
_BRIDGE = [P(f'routing.bridge.{src}.{dst}', 'routing.bridge',
             (f'{_CLASS_NAMES[src][0]} → {_CLASS_NAMES[dst][0]}', f'{_CLASS_NAMES[src][1]} → {_CLASS_NAMES[dst][1]}'),
             (f'Ziele von {_CLASS_NAMES[src][0]}-Links an {_CLASS_NAMES[dst][0]}-Links melden.',
              f'Announce destinations of {_CLASS_NAMES[src][1]} links to {_CLASS_NAMES[dst][1]} links.'),
             'bool', owner=_OWNER)
           for src in CLASSES for dst in CLASSES if dst != 'local']

# ---- IP (core/routing/ip/ip_config.py) ---------------------------------------------------------
_IP = [
    P('routing.ip.my_ip', 'routing.ip', ('Eigene IP-Adresse', 'Own IP address'),
      ('Leer = IP aus (TNN IPA).', 'Empty = IP off (TNN IPA).'), 'str', max_len=18, owner=_OWNER),
    P('routing.ip.my_bits', 'routing.ip', ('Eigenes Netz (Bits)', 'Own subnet (bits)'),
      ('0 ohne eigene Adresse.', '0 without an own address.'), 'int', range=(0, 32), owner=_OWNER),
    P('routing.ip.kernel.enabled', 'routing.ip', ('Route zum Rechner (TUN)', 'Route to the host (TUN)'),
      (), 'bool', owner=_OWNER),
    P('routing.ip.kernel.dev', 'routing.ip', ('TUN-Gerät', 'TUN device'), (), 'str', max_len=15, owner=_OWNER),
    P('routing.ip.kernel.ip', 'routing.ip', ('IP der Rechnerseite', 'IP of the host side'), (),
      'str', max_len=18, owner=_OWNER),
    P('routing.ip.kernel.bits', 'routing.ip', ('Netz der Rechnerseite (Bits)', 'Subnet of the host side (bits)'),
      (), 'int', range=(1, 32), owner=_OWNER),
    P('routing.ip.no_ip_links', 'routing.ip', ('Links ohne IP-Optionen', 'Links without IP options'),
      ('In INP-Meldungen an diese Links keine IP-Optionen.', 'No IP options in INP updates to these links.'),
      'list', item_type='call', owner=_OWNER),
    P('routing.ip.limits.arp_per_min', 'routing.ip', ('ARP-Anfragen je Minute', 'ARP requests per minute'), (),
      'int', range=tuple(LIMITS_RANGE['arp_per_min']), owner=_OWNER),
    P('routing.ip.limits.icmp_per_sec', 'routing.ip', ('ICMP-Antworten je Sekunde', 'ICMP replies per second'),
      (), 'int', range=tuple(LIMITS_RANGE['icmp_per_sec']), owner=_OWNER),
    P('routing.ip.limits.netrom_queue', 'routing.ip', ('IP-Frames in der L2-Warteschlange', 'IP frames in the L2 queue'),
      (), 'int', range=tuple(LIMITS_RANGE['netrom_queue']), owner=_OWNER),
]

# ---- diagnostics (core/routing/debug_log.py) ---------------------------------------------------
_DEBUG = [
    P('routing.debug.log_mb', 'routing.debug', ('routing.log: Größe je Datei', 'routing.log: size per file'), (),
      'int', range=_rng(DEBUG_LIMITS, 'log_mb'), unit='MB', owner=_OWNER),
    P('routing.debug.log_files', 'routing.debug', ('routing.log: Anzahl Dateien', 'routing.log: number of files'),
      (), 'int', range=_rng(DEBUG_LIMITS, 'log_files'), owner=_OWNER),
    P('routing.debug.status_min', 'routing.debug', ('Statuszeile alle', 'Status line every'),
      ('0 = aus.', '0 = off.'), 'int', range=_rng(DEBUG_LIMITS, 'status_min'), unit='min', owner=_OWNER),
    P('routing.debug.frames', 'routing.debug', ('Frames protokollieren', 'Log frames'), (), 'bool', owner=_OWNER),
    P('routing.debug.anonymize', 'routing.debug', ('Adressen unkenntlich', 'Anonymize addresses'),
      ('Host-Adressen der Links im Diagnose-Paket unkenntlich machen.',
       'Hide the host addresses of links in the diagnostics bundle.'),
      'bool', owner=_OWNER),
    P('routing.debug.categories', 'routing.debug', ('Debug-Bereiche', 'Debug categories'), (),
      'list', item_type='choice', choices=tuple((c, (c, c)) for c in CATEGORIES), owner=_OWNER),
    P('routing.debug.frame_calls', 'routing.debug', ('Frames nur von', 'Frames only of'),
      ('Leer = alle Rufzeichen.', 'Empty = all calls.'), 'list', item_type='call', owner=_OWNER),
]

ENTRIES = _NODE + _PARAMS + _AUTO + _CHECK + _BRIDGE + _IP + _DEBUG

