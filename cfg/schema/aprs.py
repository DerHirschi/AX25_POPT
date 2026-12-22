"""
Schema of the APRS settings (config key 'aprs_ais', cfg/default_config.getNew_APRS_ais_cfg), DEV-APRS.
So far only the bulletin board keys of PRIO 32 R42 §5.1 (ax25aprs/aprs_msg_store.bln_alarm_params /
bln_groups, read at every received line: no restart). None of them makes PoPT send; the other APRS keys
follow with DEV-APRS. Not remote: 'aprs_ais' is not in REMOTE_ALLOWLIST_AREAS (CONFIG>APRS-11).
"""
from cfg.schema import P

try:
    from ax25aprs.aprs_msg_store import BLN_GROUP_MAX
except ImportError:                     # pragma: no cover - branch without the bulletin groups
    BLN_GROUP_MAX = 5

REALARM_MAX_MIN = 1440
GROUPS_MAX = 20                 # list entries (the schema limits the count; names over BLN_GROUP_MAX are ignored)

GROUPS = {
    'aprs.bulletins': ('APRS: Bulletins', 'APRS: Bulletins'),
}

_OWNER = 'DEV-APRS'
_G = 'aprs.bulletins'

ENTRIES = [
    P('aprs_ais.aprs_bln_alarm', _G, ('Alarm bei neuem Bulletin', 'Alarm on a new bulletin'),
      ('Eine neue oder geänderte Zeile im Bulletin-Brett löst den APRS-Nachrichten-Alarm aus. '
       'Die Wiederholung derselben Zeile und eigene Bulletins nie.',
       'A new or replaced line of the bulletin board raises the APRS message alarm. '
       'The repeat of the same line and own bulletins never.'), 'bool', owner=_OWNER),
    P('aprs_ais.aprs_bln_realarm_min', _G, ('Alarm wiederholen alle', 'Repeat the alarm every'),
      ('Bis das Nachrichtenfenster geöffnet wird. 0 = nur einmal.',
       'Until the message window is opened. 0 = only once.'), 'int', range=(0, REALARM_MAX_MIN),
      unit='min', owner=_OWNER),
    P('aprs_ais.aprs_bln_alarm_is', _G, ('Alarm auch für Bulletins aus APRS-IS', 'Alarm also for APRS-IS bulletins'),
      ('Zeilen aus APRS-IS werden immer gespeichert und als ungelesen gezeigt; der Alarm nur mit diesem Schalter '
       '(ein weiter Filter bringt viele Bulletins).',
       'Lines from the APRS-IS are always stored and shown as unread; the alarm only with this switch '
       '(a wide filter brings many bulletins).'), 'bool', owner=_OWNER),
    P('aprs_ais.aprs_bln_groups', _G, ('Bulletin-Gruppen', 'Bulletin groups'),
      (f'Gruppen-Bulletins (BLNnGRUPPE), die gemeldet werden, höchstens {GROUPS_MAX}. Leer = alle. Namen mit '
       f'mehr als {BLN_GROUP_MAX} Zeichen gelten nicht. Gespeichert wird immer alles; allgemeine Bulletins und '
       'Ankündigungen immer.',
       f'Group bulletins (BLNnGROUP) that are reported, at most {GROUPS_MAX}. Empty = all. Names longer than '
       f'{BLN_GROUP_MAX} characters do not count. Everything is stored; general bulletins and announcements '
       'always.'), 'list', item_type='str', max_len=GROUPS_MAX, owner=_OWNER),
]
