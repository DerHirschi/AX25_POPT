"""
Schema of the DX mode settings (config key 'dx_mode_cfg', cfg/dx_mode_cfg.py; PRIO 53, owner DEV-Core,
planung/AUTOMATION/SKIZZE_DXMODUS.md section 3.1). Local only (LOCAL_ONLY_SECTIONS): the mode stops beacons,
forward and transfers on radio ports. Limits come from cfg/dx_mode_cfg (one source).
"""
from cfg.constant import MAX_PORTS
from cfg.dx_mode_cfg import AUTO_REASONS, LIMITS, PORT_PARAM_LIMITS
from cfg.schema import P

GROUPS = {
    'dx_mode': ('DX-Modus', 'DX mode'),
    'dx_mode.reduce': ('DX-Modus: was ruht', 'DX mode: what pauses'),
    'dx_mode.port': ('DX-Modus: Port-Werte', 'DX mode: port values'),
}

_OWNER = 'DEV-Core'
_REASON_TEXTS = {
    'new': ('neue Station', 'new station'),
    'back': ('wieder da', 'back again'),
    'rare': ('selten', 'rare'),
    'dx': ('DX', 'DX'),
    'unknown': ('unbekannt', 'unknown'),
    'list': ('Whitelist', 'white list'),
}
_K = 'dx_mode_cfg.'


def _bool(key, group, label, help_):
    return P(_K + key, group, label, help_, 'bool', owner=_OWNER)


def _num(key, group, label, help_, unit=''):
    return P(_K + key, group, label, help_, 'int', range=LIMITS[key], unit=unit, owner=_OWNER)


def _port_num(key, label, help_):
    return P(_K + 'port_params.*.' + key, 'dx_mode.port', label, help_, 'int', range=PORT_PARAM_LIMITS[key],
             owner=_OWNER)


ENTRIES = [
    P(_K + 'ports', 'dx_mode', ('Ports', 'Ports'),
      ('Leer: der Port des letzten DX-Alarms. Sonst nur diese Ports; es zählen nur Funk-Ports.',
       'Empty: the port of the last DX alarm. Else only these ports; only radio ports count.'),
      'list', item_type='port_id', range=(0, MAX_PORTS - 1), owner=_OWNER),
    _bool('auto_on_dx_alarm', 'dx_mode', ('Bei DX-Alarm starten', 'Start on DX alarm'),
          ('Der DX-Modus startet selbst, wenn ein DX-Alarm kommt. Ab Werk aus: nur von Hand.',
           'The DX mode starts by itself on a DX alarm. Off by default: by hand only.')),
    P(_K + 'auto_reasons', 'dx_mode', ('Automatik startet bei', 'Automatic start on'),
      ('Bei welchen Stations-Alarmen der DX-Modus selbst startet. Wirkt nur, wenn „Bei DX-Alarm starten“ an ist. '
       'Ab Werk nur DX.',
       'Which station alarms start the DX mode by itself. Only when "Start on DX alarm" is on. DX only by '
       'default.'),
      'list', item_type='choice', choices=tuple((reason, _REASON_TEXTS[reason]) for reason in AUTO_REASONS),
      max_len=len(AUTO_REASONS), owner=_OWNER),
    _num('tail_min', 'dx_mode', ('Nachlauf', 'Tail'),
         ('So lange bleibt der Modus nach dem Ende des DX-Alarms an (nur wenn der Alarm ihn gestartet hat).',
          'The mode stays on this long after the DX alarm ends (only when the alarm started it).'),
         unit='min'),
    _num('max_min', 'dx_mode', ('Höchstdauer', 'Maximum time'),
         ('Danach endet der Modus immer, mit Log und Meldung an den Sysop.',
          'Then the mode always ends, with a log line and a note to the sysop.'),
         unit='min'),
    _bool('beacons_off', 'dx_mode.reduce', ('Baken ruhen', 'Beacons pause'),
          ('Baken (auch MAIL- und APRS-Baken) werden übersprungen, solange der Modus an ist.',
           'Beacons (MAIL and APRS beacons too) are skipped while the mode is on.')),
    _bool('bbs_fwd_off', 'dx_mode.reduce', ('BBS-Forward ruht', 'BBS forward pauses'),
          ('Laufender Forward endet nach der aktuellen Nachricht, über diese Ports startet keiner neu, solange '
           'der Modus an ist.',
           'A running forward ends after the current message; none starts over these ports while the mode is on.')),
    _num('nodes_factor', 'dx_mode.reduce', ('NODES seltener (Faktor)', 'NODES less often (factor)'),
         ('1 = normal, 2 = halb so oft, höchstens 4. Gilt für die vollen NODES-Meldungen an Nachbarn vom Typ N+; '
          'Änderungsmeldungen gehen weiter sofort raus.',
          '1 = normal, 2 = half as often, at most 4. For the full NODES reports to N+ neighbours; change reports '
          'still go out at once.')),
    _bool('ft_pause', 'dx_mode.reduce', ('Dateiübertragungen pausieren', 'Pause file transfers'),
          ('Pausierbare Übertragungen halten an und laufen danach weiter; andere laufen weiter.',
           'Transfers that can pause stop and go on afterwards; others keep running.')),
    P(_K + 'text_variant', 'dx_mode.reduce', ('Stationstext-Variante', 'Station text variant'),
      ('Diese Textvariante gilt, solange der Modus an ist. Leer = keine.',
       'This text variant is used while the mode is on. Empty = none.'),
      'str', max_len=16, owner=_OWNER),
    _port_num('paclen', ('PacLen im DX-Modus', 'PacLen in DX mode'),
              ('Gilt nur für neue Verbindungen auf dem Port, solange der Modus an ist.',
               'Only for new connections on the port while the mode is on.')),
    _port_num('maxframe', ('MaxFrame im DX-Modus', 'MaxFrame in DX mode'),
              ('Gilt nur für neue Verbindungen auf dem Port, solange der Modus an ist.',
               'Only for new connections on the port while the mode is on.')),
    _port_num('eax_maxframe', ('EAX-MaxFrame im DX-Modus', 'EAX MaxFrame in DX mode'),
              ('Gilt nur für neue EAX.25-Verbindungen auf dem Port, solange der Modus an ist.',
               'Only for new EAX.25 connections on the port while the mode is on.')),
]
