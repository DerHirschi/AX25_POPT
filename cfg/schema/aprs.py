"""
Schema of the APRS settings (config key 'aprs_ais', cfg/default_config.getNew_APRS_ais_cfg), DEV-APRS.
So far only the bulletin board keys of PRIO 32 R42 §5.1 (ax25aprs/aprs_msg_store.bln_alarm_params /
bln_groups, read at every received line: no restart). None of them makes PoPT send; the other APRS keys
follow with DEV-APRS. Not remote: 'aprs_ais' is not in REMOTE_ALLOWLIST_AREAS (CONFIG>APRS-11).
"""
from cfg.schema import P

# written out, the cfg package imports nothing from ax25aprs (CONFIG>APRS-12); a test compares it with
# ax25aprs.aprs_msg_store.BLN_GROUP_MAX
BLN_GROUP_MAX = 5

REALARM_MAX_MIN = 1440
GROUPS_MAX = 20                 # list entries (the schema limits the count; names over BLN_GROUP_MAX are ignored)

GROUPS = {
    'aprs.bulletins': ('APRS: Bulletins', 'APRS: Bulletins'),
    'aprs.messages': ('APRS: Nachrichten', 'APRS: Messages'),
}
MSG_PATH_MAX_LEN = 80           # characters of a path text ('WIDE1-1,WIDE2-1'); at most 8 hops are used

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
    # own bulletins (N128, doc/protokolle/aprs_bulletins.md 7.1): every switch off ex works; the sysop lines
    # (aprs_bln_tx, a list of dicts) are set over aprs.bln_tx_set, checked in ax25aprs/aprs_bln_tx.normalize_cfg
    P('aprs_ais.aprs_bln_tx_active', _G, ('Eigene Bulletins senden', 'Send own bulletins'),
      ('Hauptschalter für alle eigenen Bulletins (Sysop- und Nutzerzeilen), nur auf Funk-Ports, nie APRS-IS. '
       'Der Bakenschalter stoppt sie ebenso.',
       'Master switch of all own bulletins (sysop and user lines), RF ports only, never APRS-IS. '
       'The beacon switch stops them as well.'), 'bool', owner=_OWNER),
    P('aprs_ais.aprs_bln_user_tx', _G, ('Nutzer dürfen Bulletins senden (ABTX)', 'Users may send bulletins (ABTX)'),
      ('Nur mit geprüftem Rufzeichen, unter dem eigenen Ruf, mit festen Grenzen (2 aktiv, 4 am Tag, 6 je Station).',
       'Only with a proven call, under the own call, with fixed limits (2 active, 4 a day, 6 per station).'),
      'bool', owner=_OWNER),
    P('aprs_ais.aprs_bln_user_ports', _G, ('Ports für Nutzer-Bulletins', 'Ports for user bulletins'),
      ('Funk-Ports, auf denen Nutzerzeilen gesendet werden. Leer = keine.',
       'RF ports user lines are sent on. Empty = none.'), 'list', item_type='int', max_len=16, owner=_OWNER),
    P('aprs_ais.aprs_bln_user_allow', _G, ('Nur diese Rufe dürfen senden', 'Only these calls may send'),
      ('Leer = jeder geprüfte Ruf.', 'Empty = every proven call.'), 'list', item_type='call', max_len=200,
      owner=_OWNER),
    P('aprs_ais.aprs_bln_user_block', _G, ('Diese Rufe dürfen nie senden', 'These calls may never send'),
      ('Grundrufzeichen ohne SSID.', 'Base calls without SSID.'), 'list', item_type='call', max_len=200,
      owner=_OWNER),
    # sending messages (PRIO 32 M2, ax25aprs/aprs_msg_store.msg_default_path / reply_ack_on; audit Z16,
    # KOORDINATION>CONFIG-48). Read at every message: no restart.
    P('aprs_ais.aprs_msg_path', 'aprs.messages', ('Weg für Nachrichten', 'Path for messages'),
      ('Digipeater-Weg für eigene Nachrichten und Bestätigungen auf Funk, z. B. WIDE1-1,WIDE2-1. Leer = direkt. '
       'Höchstens 8 Einträge werden genutzt. APRS-IS: nie ein Weg.',
       'Digipeater path of own messages and acks on radio, e.g. WIDE1-1,WIDE2-1. Empty = direct. At most 8 '
       'hops are used. APRS-IS: never a path.'), 'str', max_len=MSG_PATH_MAX_LEN, owner=_OWNER),
    P('aprs_ais.aprs_msg_port_paths.*', 'aprs.messages', ('Weg je Port', 'Path per port'),
      ('Je Port ein eigener Weg; er gilt vor dem allgemeinen. Leer = direkt.',
       'A path of its own per port; it comes before the general one. Empty = direct.'),
      'str', max_len=MSG_PATH_MAX_LEN, owner=_OWNER),
    P('aprs_ais.aprs_msg_reply_ack', 'aprs.messages', ('Reply-Acks senden', 'Send reply-acks'),
      ('APRS-1.1-Reply-Acks nur an Stationen, die sie selbst benutzen. Ab Werk an.',
       'APRS 1.1 reply-acks only to stations that use them themselves. On by default.'), 'bool', owner=_OWNER),
]
