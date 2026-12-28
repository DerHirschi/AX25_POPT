"""
Schema of the AXIP MCast server settings (config key 'mcast_cfg', cfg/default_config.getNew_mcast_cfg,
read by ax25/ax25_ports/ax25Multicast.py and ax25/ax25_ports/mcast/limits.py). Channels and the
address list (mcast_axip_list) are tables, not single fields: later with DEV-Multicast (SC2).
remote=True only for mcast_new_user_reg and mcast_welcome_text (DEV-Multicast, MULTICAST>CONFIG-10: the
remote write keeps the server's runtime state since round 26); everything else stays local. Effective
once mcast_cfg is in REMOTE_ALLOWLIST_AREAS.
mcast_server_call has no entry on purpose: the server sets it at every start and reinit from the station
with CLI type MCAST (POPT_CFG.get_MCast_server_call), a field would have no effect.
"""
from cfg.schema import P

# = ax25/ax25_ports/mcast/limits.WELCOME_COOLDOWN_MAX (not imported: that package loads the port drivers;
# tests/test_cfg_schema.py checks both are equal)
WELCOME_COOLDOWN_MAX = 1440
# the server cuts the welcome UI frame at 256 bytes (ax25Multicast._send_UI_to_user, MULTICAST>CONFIG-5)
WELCOME_TEXT_MAX = 256
# = ax25/ax25_ports/mcast/limits.MEMBER_MAX_PPS_MAX (tests/test_mcast_member_rate.py checks both are equal)
MEMBER_MAX_PPS_MAX = 1000

GROUPS = {
    'mcast': ('MCast-Server', 'MCast server'),
}

_OWNER = 'DEV-Multicast'

ENTRIES = [
    P('mcast_cfg.mcast_new_user_reg', 'mcast', ('Neue Teilnehmer melden sich an', 'New members register'),
      ('Neue Teilnehmer müssen sich erst beim Server anmelden. Aus: nur der Sysop trägt sie ein.',
       'New members have to register with the server first. Off: only the sysop adds them.'),
      'bool', remote=True, owner=_OWNER),
    P('mcast_cfg.mcast_member_timeout', 'mcast', ('Teilnehmer-Zeitlimit', 'Member timeout'),
      ('Ohne Lebenszeichen gilt ein Teilnehmer nach dieser Zeit als weg.',
       'Without a sign of life a member counts as gone after this time.'),
      'int', range=(1, 10080), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_member_init_timeout', 'mcast', ('Zeitlimit nach Neustart', 'Timeout after restart'),
      ('Nach einem Neustart gelten bekannte Teilnehmer so lange noch als erreichbar.',
       'After a restart, known members count as reachable for this time.'),
      'int', range=(0, 1440), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_fixed_add', 'mcast', ('Feste Adressen', 'Fixed addresses'),
      ('Rufzeichen mit fester Adresse (vom Sysop gesetzt, SETAXIP).',
       'Calls with a fixed address (set by the sysop, SETAXIP).'),
      'list', item_type='call', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_on', 'mcast', ('Willkommen: Hinweis senden', 'Welcome: send notice'),
      ('Nicht angemeldete Stationen bekommen einen Hinweis „bitte anmelden“ als UI-Frame (je Station höchstens '
       'einmal in der Pause unten). Auf UI-Antworten an das Server-Rufzeichen oder CH2ALL (Hinweise anderer '
       'Server) gibt es nie einen Hinweis.',
       'Stations that are not registered get a notice "please register" as a UI frame (per station at most once '
       'in the cooldown below). UI responses to the server call or CH2ALL (notices of other servers) never '
       'get a notice.'),
      'bool', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_cooldown', 'mcast', ('Willkommen: Pause', 'Welcome: cooldown'),
      ('Mindestabstand zwischen zwei Willkommenstexten je Station, 0 = bei jedem Frame.',
       'Minimum gap between two welcome texts per station, 0 = on every frame.'),
      'int', range=(0, WELCOME_COOLDOWN_MAX), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_max_per_min', 'mcast', ('Willkommen: Höchstzahl', 'Welcome: maximum'),
      ('Willkommenstexte insgesamt je Minute (Schutz), 0 = aus.', 'Welcome texts in total per minute (protection), 0 = off.'),
      'int', range=(0, 1000), unit='1/min', owner=_OWNER),
    P('mcast_cfg.mcast_member_max_pps', 'mcast', ('Ratenlimit je Teilnehmer', 'Rate limit per member'),
      ('Höchstens so viele Rahmen je Sekunde nimmt der Server von einem Teilnehmer an und verteilt sie; der Rest wird '
       'verworfen und gemeldet. 0 = aus.',
       'The server accepts and forwards at most this many frames per second from one member; the rest is dropped '
       'and reported. 0 = off.'),
      'int', range=(0, MEMBER_MAX_PPS_MAX), unit='1/s', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_text', 'mcast', ('Willkommenstext', 'Welcome text'),
      ('Leer = Standardtext DE/EN. Variablen: $serverCall, $destCall, $ownCall und die Baken-Variablen. '
       'Nach dem Ersetzen geht höchstens ein UI-Frame mit 256 Byte raus, der Rest wird abgeschnitten.',
       'Empty = standard text DE/EN. Variables: $serverCall, $destCall, $ownCall and the beacon variables. '
       'After replacing them at most one UI frame of 256 bytes goes out, the rest is cut off.'),
      'text', max_len=WELCOME_TEXT_MAX, remote=True, owner=_OWNER),
]
