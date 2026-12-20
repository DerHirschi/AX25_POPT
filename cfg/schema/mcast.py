"""
Schema of the AXIP MCast server settings (config key 'mcast_cfg', cfg/default_config.getNew_mcast_cfg,
read by ax25/ax25_ports/ax25Multicast.py and ax25/ax25_ports/mcast/limits.py). Channels and the
address list (mcast_axip_list) are tables, not single fields: later with DEV-Multicast (SC2).
No entry is remote yet: DEV-Multicast decides which ones the remote admin may set.
"""
from cfg.schema import P

# = ax25/ax25_ports/mcast/limits.WELCOME_COOLDOWN_MAX (not imported: that package loads the port drivers;
# tests/test_cfg_schema.py checks both are equal)
WELCOME_COOLDOWN_MAX = 1440

GROUPS = {
    'mcast': ('MCast-Server', 'MCast server'),
}

_OWNER = 'DEV-Multicast'

ENTRIES = [
    P('mcast_cfg.mcast_server_call', 'mcast', ('Rufzeichen des Servers', 'Server call'),
      ('Rufzeichen, unter dem der MCast-Server arbeitet.', 'Call the MCast server works under.'),
      'call', owner=_OWNER),
    P('mcast_cfg.mcast_new_user_reg', 'mcast', ('Neue Teilnehmer melden sich an', 'New members register'),
      ('Neue Teilnehmer müssen sich erst beim Server anmelden. Aus: nur der Sysop trägt sie ein.',
       'New members have to register with the server first. Off: only the sysop adds them.'),
      'bool', owner=_OWNER),
    P('mcast_cfg.mcast_member_timeout', 'mcast', ('Teilnehmer-Zeitlimit', 'Member timeout'),
      ('Ohne Lebenszeichen gilt ein Teilnehmer nach dieser Zeit als weg.',
       'Without a sign of life a member counts as gone after this time.'),
      'int', range=(1, 10080), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_member_init_timeout', 'mcast', ('Zeitlimit nach Neustart', 'Timeout after restart'),
      ('Zusätzliche Frist für Teilnehmer nach einem Neustart des Servers.',
       'Extra time for members after a restart of the server.'),
      'int', range=(0, 1440), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_fixed_add', 'mcast', ('Feste Adressen', 'Fixed addresses'),
      ('Rufzeichen mit fester Adresse (vom Sysop gesetzt, SETAXIP).',
       'Calls with a fixed address (set by the sysop, SETAXIP).'),
      'list', item_type='call', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_cooldown', 'mcast', ('Willkommen: Pause', 'Welcome: cooldown'),
      ('Mindestabstand zwischen zwei Willkommenstexten je Station, 0 = bei jedem Frame.',
       'Minimum gap between two welcome texts per station, 0 = on every frame.'),
      'int', range=(0, WELCOME_COOLDOWN_MAX), unit='min', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_max_per_min', 'mcast', ('Willkommen: Höchstzahl', 'Welcome: maximum'),
      ('Willkommenstexte insgesamt je Minute (Schutz), 0 = aus.', 'Welcome texts in total per minute (protection), 0 = off.'),
      'int', range=(0, 1000), unit='1/min', owner=_OWNER),
    P('mcast_cfg.mcast_welcome_text', 'mcast', ('Willkommenstext', 'Welcome text'),
      ('Leer = Standardtext DE/EN.', 'Empty = standard text DE/EN.'), 'text', max_len=2000, owner=_OWNER),
]
