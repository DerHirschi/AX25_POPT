from core.security.config import SECURITY_CLI_CMDS as CLI_SECURITY_CMDS

#######################################################
# CLI Default Commands
"""
CLI_DEF_CMD_ALL = ['?', 'ATR', 'AXIP', 'BELL', 'BWSTAT', 'BYE', 'C!', 'CH', 'CHINFO', 'CHIST', 'CHLIST', 'CONNECT', 'CONV', 'CSTAT', 'DXLIST', 'ECHO', 'EMAIL', 'FWDINFO', 'HELP', 'INFO', 'K', 'KM', 'L<', 'L>', 'L@', 'LANG', 'LB', 'LCSTATUS', 'LINFO', 'LL', 'LM', 'LMH', 'LN', 'LOC', 'MH', 'MR', 'NAME', 'NEWS', 'OP',
                   'POPT',
                   #'POKER',
                   'PORT',
                   'PRMAIL', 'PSTAT', 'QTH', 'QUIT', 'R', 'RTT', 'SB', 'SETAXIP', 'SP', 'SR', 'UMLAUT', 'USER', 'VERSION', 'WEB', 'WX', 'ZIP']
"""
CLI_DEF_CMD_BASIC = ['QUIT', 'BYE', 'HELP', '?']
# Level 'minimal' (restricted stations, the old 'guest'): quit/help plus TIME and STAT, which TNN gives to
# everybody (KOORDINATION>RECHTE-22 T1; no TALK/CQ/BEACON - they send). DEV-Rechte.
CLI_MINIMAL_CMDS = CLI_DEF_CMD_BASIC + ['TIME', 'STAT']

# Routing commands of the NODE CLI (cli_cmd_routing.py, TNN syntax). Display for every
# user level from 'basic' up, changes inside the commands need the SYS login.
CLI_ROUTING_CMDS = ['NODES', 'DEST', 'ROUTES', 'LINKS', 'PARMS', 'L4PARMS', 'L3MHEARD', 'ROUTING']
# N107 b (DEV-Rechte): the stability report, read only. In no default level (registry level 'sysop'); sysops of
# neighbour nodes get it on top (rights_manager.stab_reader), everybody when a level has it (the option 'all')
STAB_CMD = 'STAB'
# IP over NET/ROM / AX.25 (TNN IPROUTE, ARP, IPADDR, PING, KERNELIF; IPSTAT = TNN 'STAT I')
CLI_IP_CMDS = ['IPROUTE', 'ARP', 'IPADDR', 'PING', 'KERNELIF', 'IPSTAT']
# User right (User-DB / right levels): routing changes in the NODE CLI without SYS login
CLI_RIGHT_ROUTING_SYSOP = 'routing_sysop'
CLI_RIGHT_MESH_CONSOLE = 'mesh_console'   # MESH sysop command without SYS login (KOORDINATION, MESHTASTIC>CLI-1)
# Sysop commands that are never in a right level: SYS login, or the named right ('' = SYS login only)
CLI_SYSOP_ONLY_CMDS = {
    'MESH':    CLI_RIGHT_MESH_CONSOLE,      # DEV-Meshtastic
    'EXTPROC': '',                          # DEV-Direwolf, external programs (DIREWOLF>CLI-1)
    'WEBUSER': '',                          # BBS web accounts (PLAN_WEB W2, B-0230)
    'FT':      '',                          # file transfers; the handler also needs file_sysop (F5.3)
    'TEXT':    'station_text',              # station text variants (PRIO 52), right ex works for nobody
    'DEBUG':   '',                          # station debug (PRIO 65 D3c, DEV-Logs core)
    'DUMP':    '',                          # station dump (PRIO 65 D2a, DEV-Logs core)
    'AUDIT':   '',                          # event list and log ring (U8, DEV-Statistik core)
    'DAMA':    '',                          # DAMA diagnosis, read only (PRIO 46, R40, DEV-Plan-Protokoll)
    'SCHED':   'sched_view',                # planner (S5, DEV-Scheduler); T/S/R check sched_admin in the handler
    'DXMODE':  '',                          # DX mode on/off/state (PRIO 53 X-G1, DEV-Core)
    'PIPE':    '',                          # pipe state, read only (PRIO 60 D2, DEV-Core)
    'RULE':    '',                          # fire 'cli' automation rules (B2/A19, DEV-Plan-Automation)
    'GPIO':    '',                          # remote GPIO (PRIO 106, DEV-PRP); the handler needs gpio_read/_set too
    # R41 held mails in the BOX (DEV-BBS, RECHTE>BBS-1): HOLD OK/DEL/UNDO check release/discard in the handler
    'HOLD':    'bbs_hold_view',
    'LH':      'bbs_hold_view',
    'RH':      'bbs_hold_view',
    'RE':      'bbs_hold_release',
    'KH':      'bbs_hold_discard',
}
CLI_MAX_FRAME_LINES = 10            # PRIO 25: at most this many command lines of one frame run (flood guard)
CLI_MAX_LINE_LEN = 1024             # NODE: longest command line, also over several frames (TNN 'Commandline too long')
# Security system (cli_cmd_security.py): shows IP addresses of other users -> after the SYS login
# (right level 'basic': with_login), or with the user right 'security_sysop'
CLI_RIGHT_SECURITY_SYSOP = 'security_sysop'
# Function rights of sysop commands (is_cli_right), shown in the rights level editor and the User-DB rights tab
# with these texts (RECHTE>USERDB-1). Factory: only through 'all' (level admin, after the login).
# 'file_sysop' = cli_cmd_share.RIGHT_FILE_SYSOP (DEV-Filetransfer, FILETRANSFER>RECHTE-3)
CLI_FUNCTION_RIGHTS = {
    CLI_RIGHT_ROUTING_SYSOP:  'Routing ändern ohne SYS (routing_sysop)',
    # every SEC command, also BAN/BAN!/UNBAN/CALL/UNLOCK/ACK (SECURITY>RECHTE-1)
    CLI_RIGHT_SECURITY_SYSOP: 'Security ohne SYS: ansehen, sperren und entsperren (security_sysop)',
    CLI_RIGHT_MESH_CONSOLE:   'Mesh-Konsole ohne SYS (mesh_console)',
    'file_sysop':             'Dateibereich: Uploads freigeben (file_sysop)',
    'station_text':           'Stationstext-Varianten umschalten ohne SYS (station_text)',   # TEXT, PRIO 52
    # R41 held mails in the BOX (DEV-BBS, RECHTE>BBS-1); only with a proven call (cliBOX._hold_right)
    'bbs_hold_view':          'BBS: gehaltene Mails ansehen ohne SYS (bbs_hold_view)',
    'bbs_hold_release':       'BBS: gehaltene Mails freigeben ohne SYS (bbs_hold_release)',
    'bbs_hold_discard':       'BBS: gehaltene Mails verwerfen ohne SYS (bbs_hold_discard)',
    # S5 CLI SCHED (DEV-Scheduler planner); texts exactly as in the rights editor (DEV-Rechte RECHTE>CLI-3)
    'sched_view':             'Zeitplaner: Aufgaben ansehen ohne SYS (sched_view)',
    'sched_admin':            'Zeitplaner: auslösen, aussetzen und fortsetzen ohne SYS (sched_admin)',
    'beacon_sysop':           'Baken setzen und ändern ohne SYS (beacon_sysop)',
    'udb_get':                'User-DB als Datei holen: UDB GET (udb_get)',     # PRIO 91 S3f
}

# R72 PRIO 106 Fern-GPIO (KOORDINATION): rights given only to one call - in the rights tab of its user DB entry,
# never in a level (the level editor does not offer them, a level that names them gives nothing: core/rights
# explicit_only), only after the login. Switching needs both
CLI_EXPLICIT_RIGHTS = {
    'gpio_read': 'GPIO lesen, nur dieses Rufzeichen (gpio_read)',
    'gpio_set':  'GPIO schalten, nur dieses Rufzeichen, mit gpio_read (gpio_set)',
    # R72 PRIO 110 (KOORDINATION>FILETRANSFER-64, SECURITY SOLL 3): FS PACSAT - put a file into the PACSAT broadcast
    # (cli_cmd_share.RIGHT_PACSAT_TX), never through 'all': sending on the air under the station's responsibility
    'pacsat_tx': 'PACSAT: Datei als Rundsendung einstellen, nur dieses Rufzeichen (pacsat_tx)',
}

CLI_DEF_CMD_CONV  = []     # the converse engine reads every line itself (TNN names, R42 gap audit)

CLI_DEF_CMD_SYSOP = ['QUIT',
                               'BYE',
                               # NODE
                               'ECHO',
                               'CONNECT',
                               'C!',
                               'ALIAS',
                               'CH',
                               'CONV',
                               'PORT',
                               'PSTAT',
                               'BWSTAT',
                               'MH',
                               'LMH',
                               'AXIP',
                               'DXLIST',
                               'LCSTATUS',
                               'CSTAT',
                             'CHIST',

                             'RTT',
                               # APRS
                               'ATR',
                               'WX',
                               # User Info
                               'BELL',
                               'INFO',
                               'LINFO',
                               'NEWS',
                               # UserDB
                               'USER',
                               'NAME',
                               'QTH',
                               'LOC',
                               'ZIP',
                               'PRMAIL',
                               'EMAIL',
                               'WEB',
                               # BOX
                               #'LB',
                               #'LN',
                               #'LM',
                               #'R',
                               #'KM',
                               # CLI OPT
                               'OP',
                               'LANG',
                               'UMLAUT',
                               'ENCODER',
                               #
                               'VERSION',
                               'POPT',
                               'POKER',
                               'GAME',
                               'HELP',
                               '?',
                                # === Path  
                                'PATH',
                     # ==== AUTH

                     'SEC',
                     'SYS',
                     'LOGOUT',
                      # ==== Monitor
                      'MONITOR',
                      'UDB',
                      'CONVERS',
                      'FS',
                      'CITY',
                      'LOCATOR',
                      'SI',
                      'PERSONAL',
                      'TEL',
                      'BIRTHDAY',
                      'GEB',
                      'COMP',
                      'BEACON',
                      'MAP',
                      'ANSI',
                      ]

CLI_DEF_CMD_NODE =['QUIT',
                               'BYE',
                               # NODE
                               'ECHO',
                               'CONNECT',
                               'C!',
                               'ALIAS',
                               'CH',
                               'CONV',
                               'PORT',
                               'PSTAT',
                               'BWSTAT',
                               'RTT',
                               #'PREMON',
                               'MH',
                               'LMH',
                               'AXIP',
                               'DXLIST',
                               'LCSTATUS',
                               'CSTAT',
                               'CHIST',
                               # APRS
                               'ATR',
                               'WX',
                               # User Info
                               'BELL',
                               'INFO',
                               'LINFO',
                               'NEWS',
                               # UserDB
                               'USER',
                               'NAME',
                               'QTH',
                               'LOC',
                               'ZIP',
                               'PRMAIL',
                               'EMAIL',
                               'WEB',
                               # BOX
                               #'LB',
                               #'LN',
                               #'LM',
                               #'R',
                               #'KM',
                               # CLI OPT
                               'OP',
                               'LANG',
                               'UMLAUT',
                               'ENCODER',
                               #
                               'VERSION',
                               'POPT',

                               'POKER',
                               'GAME',

                               'HELP',
                               '?',
                                # ==== APRS Chat
                                'ACHAT',
                                'AMSGS',
                                'ACLEAR',
                                'ABLN',
                                'ABTX',
                                # === Path
                                'PATH',
                                # ==== AUTH
                                'SYS',
                                'LOGOUT',
                     # ==== Monitor
                     'MONITOR',
                     # ==== Routing (TNN syntax, cli_cmd_routing.py)
                     'NODES',
                     'DEST',
                     'ROUTES',
                     'LINKS',
                     'PARMS',
                     'L4PARMS',
                     'L3MHEARD',
                     'ROUTING',
                     'IPROUTE', 'ARP', 'IPADDR', 'PING', 'KERNELIF', 'IPSTAT',
                     # ==== Security (cli_cmd_security.py)
                     'SEC',
                     'UDB',
                     'CONVERS',
                     'FS',
                     'SHOUT',
                     'GUEST',
                     'TIME',
                     'TALK',
                     'CITY',
                     'LOCATOR',
                     'SI',
                     'PERSONAL',
                     'TEL',
                     'BIRTHDAY',
                     'GEB',
                     'COMP',
                     'STAT',
                     'CQ',
                     'BEACON',
                     'PARAMETER',
                     'MAP',
                     'ANSI',
                   ]

CLI_DEF_CMD_BOX = ['QUIT',
                              'BYE',
                              'CH',
                              'ALIAS',
                              'CONV',
                              'LCSTATUS',
                              'CSTAT',
                              'CHIST',
                              'PSTAT',
                              'BWSTAT',
                              'RTT',
                              ## APRS
                              # 'ATR',
                              'WX',
                              ## User Info
                              'BELL',
                              'FWDINFO',
                              'LT',             # PRIO 163: bulletins by theme
                              'ALTER',
                              'WEBCODE',
                              'INFO',
                              'LINFO',
                              'NEWS',
                              # UserDB
                              'USER',
                              'NAME',
                              'QTH',
                              'LOC',
                              'ZIP',
                              'PRMAIL',
                              'EMAIL',
                              'WEB',
                              # BOX
                              'LB',
                              'LN',
                              'LM',
                              'LL',
                              'L<',
                              'L>',
                              'L@',
                              'R',
                              'SP',
                              'SB',
                              'SR',
                              'KM',
                              'K',
                              'MR',
                              # CLI OPT
                              'OP',
                              'LANG',
                              'UMLAUT',
                   'ENCODER',
                   #
                              'VERSION',
                              'POPT',
                              'POKER',
                              'GAME',
                              'HELP',
                              '?',
                   # ==== APRS Chat
                   'ACHAT',
                   'AMSGS',
                   'ACLEAR',
                   'ABLN',
                   'ABTX',
                   # === Path
                   'PATH',
                   # ==== AUTH
                   'SYS',
                   'LOGOUT',
                   'UDB',
                   'CONVERS',
                   'CITY',
                   'LOCATOR',
                   'SI',
                   'PERSONAL',
                   'TEL',
                   'BIRTHDAY',
                   'GEB',
                   'L',
                   'S',
                   'COMP',
                   'SHOUT',     # guestbook like the node (KOORDINATION>BBS-274)
                   'GUEST',
                   'ANSI',
                   ]

CLI_DEF_CMD_MCAST = ['QUIT',
                              'BYE',
                              ## MCAST
                              'CH',
                              'CHLIST',
                              'CHINFO',
                              'SETAXIP',
                              ## NODE
                              # 'ECHO',
                              # 'CONNECT',
                              # 'C!',
                              # 'PORT',
                              # 'MH',
                              # 'LMH',
                              # 'AXIP',
                              # 'DXLIST',
                              # 'LCSTATUS',
                              ## APRS
                              # 'ATR',
                              # 'WX',
                              ## User Info
                              'BELL',
                              'INFO',
                              'LINFO',
                              'NEWS',
                              # UserDB
                              'USER',
                              'NAME',
                              'QTH',
                              'LOC',
                              'ZIP',
                              'PRMAIL',
                              'EMAIL',
                              'WEB',
                              # BOX
                              # 'LB',
                              # 'LN',
                              # 'LM',
                              # 'R',
                              # 'KM',
                              # CLI OPT
                              'OP',
                              'LANG',
                              'UMLAUT',
                     'ENCODER',
                     #
                              'VERSION',
                              'POPT',
                              'HELP',
                              '?',
                              'UDB',
                              'CITY',
                              'LOCATOR',
                              'SI',
                              'PERSONAL',
                              'TEL',
                              'BIRTHDAY',
                              'GEB',
                              'ANSI',
                              ]


CLI_DEF_CMD_ALL = []

for el in CLI_DEF_CMD_BASIC + CLI_DEF_CMD_SYSOP + CLI_DEF_CMD_NODE + CLI_DEF_CMD_BOX + CLI_DEF_CMD_MCAST:
    # CLI_DEF_CMD_ALL is the 'no_login' default of the right levels: SEC only after the SYS login
    if el not in CLI_DEF_CMD_ALL and el not in CLI_SECURITY_CMDS:
        CLI_DEF_CMD_ALL.append(el)

CLI_DEF_CMD_ALL = sorted(CLI_DEF_CMD_ALL)

# User decision N54 (like TNN): commands of the level 'guest' = unknown stations (default_level of new configs).
# Reading and using the node: yes. Changing the station's state, sending on the air/net, C!, AXIP: no.
# Changes inside a listed command (routing, IP, ALIAS, DXLIST reset ...) still need the SYS login.
CLI_GUEST_CMDS = [
    'QUIT', 'BYE', 'HELP', '?', 'ECHO', 'SYS', 'LOGOUT', 'VERSION', 'POPT',
    # information, statistics
    'INFO', 'LINFO', 'NEWS', 'USER', 'UDB', 'PATH', 'PORT', 'PSTAT', 'BWSTAT', 'RTT', 'CSTAT', 'CHIST',
    'LCSTATUS', 'MH', 'LMH', 'DXLIST', 'WX', 'ATR',
    'MAP',      # station map (P159, KOORDINATION>WEB-49 F2: guests like INFO/PORT, brake per connection)
    # TNN for everybody (Audit T1): time, status, one line to a user, CQ and the beacon list (setting
    # beacons and CQ limits: cli_cmd_beacon / cli_cmd_tnn, 7b70aa60)
    'TIME', 'STAT', 'TALK', 'CQ', 'BEACON',
    # routing and IP display (no PING: it sends)
    'NODES', 'DEST', 'ROUTES', 'LINKS', 'PARMS', 'PARAMETER', 'L4PARMS', 'L3MHEARD', 'ROUTING',
    'IPROUTE', 'ARP', 'IPADDR', 'IPSTAT', 'KERNELIF',
    # connect (not C!), converse, channels, monitor
    'CONNECT', 'CONV', 'CONVERS', 'L', 'ALIAS', 'BELL', 'CH', 'MONITOR', 'CHLIST', 'CHINFO', 'AMSGS',
    # APRS bulletins: reading the public board (N128, KOORDINATION Q2); ABTX not
    'ABLN',
    # mailbox like FBB: read and send (KOORDINATION>RECHTE-6); no K/KM/MR; ALTER (password) only after the
    # L18 fix (first password only with a proven call) - until then the sysop sets it
    'LB', 'LN', 'LM', 'LL', 'L<', 'L>', 'L@', 'R', 'FWDINFO', 'SP', 'SR', 'SB',
    'LT',                       # PRIO 163: bulletins by theme, read only like LB
    # confirm the own BBS-Web registration by radio (DEV-Web B-0230; refused over Telnet without password)
    'WEBCODE',
    # own session and own profile (R2a-2)
    'LANG', 'UMLAUT', 'ENCODER', 'OP', 'NAME', 'QTH', 'LOC', 'ZIP',
    'ANSI',                     # R83-2 D5: like LANG (a guest's value for the session only, U3)
    'GAME', 'POKER',
]

# Anonymous telnet guest (internet, call not proven; telnet mode 'guest'/'call', L3, KOORDINATION>RECHTE-7
# R-M2, KOORDINATION>CLI-55 (A)): minimal plus the read-only node information. No CONNECT (no way onto the
# air), no MONITOR, no mailbox, no converse/channels, nothing that stores a profile for the claimed call.
CLI_TELNET_GUEST_CMDS = [
    'QUIT', 'BYE', 'HELP', '?', 'ECHO', 'LOGOUT', 'VERSION', 'POPT',
    'TIME', 'STAT',     # T1 / KOORDINATION>CLI-74: read only; TALK, CQ, BEACON blocked by tag (core/rights)
    'INFO', 'LINFO', 'NEWS', 'PORT', 'PSTAT', 'BWSTAT', 'MH', 'LMH', 'DXLIST', 'WX',
    'MAP',      # P159: only public accesses, never an address from the config
    'NODES', 'DEST', 'ROUTES', 'LINKS', 'PARMS', 'PARAMETER', 'L4PARMS', 'L3MHEARD', 'ROUTING',
    'IPROUTE', 'ARP', 'IPADDR', 'IPSTAT',
]


# New commands for the STORED right levels 'basic' and 'extended' (cfg/popt_config.py
# _migrate_cli_rights, DEV-Config): (version, 'no_login'|'with_login', [commands]).
# Append only, never change or reuse a version: each version runs once per installation, so a
# command the sysop removed later stays removed. tests/cli_gen.py appends new commands here.
CLI_RIGHTS_MIGRATION = (
    (1, 'no_login', ['ALIAS']),     # 5b22a59b, user decision N18
    (2, 'no_login', ['UDB']),       # cb92a36f, user decision N20
    (3, 'no_login', ['CONVERS']),   # TNN converse host link (DEV-Converse V2b, user decision N27)
    (4, 'no_login', ['ALTER']),     # BBS login password A PW / A LO (DEV-BBS, PRIO 19, KOORDINATION>BBS-28)
    (5, 'no_login', ['FS']),
    (6, 'no_login', ['WEBCODE']),  # BBS-Web registration by radio (DEV-BBS for DEV-Web, B-0230)
    (7, 'no_login', ['SHOUT', 'GUEST']),
    (8, 'no_login', ['TIME', 'TALK']),
    (9, 'no_login', ['CITY', 'LOCATOR', 'SI', 'PERSONAL', 'TEL', 'BIRTHDAY', 'GEB']),
    (10, 'no_login', ['L', 'S']),
    (11, 'no_login', ['COMP']),
    (12, 'no_login', ['STAT']),
    (13, 'no_login', ['CQ']),
    (14, 'no_login', ['BEACON']),
    # level 'guest' (Audit T1): optional 4th element = the levels (cfg/popt_config.py, DEV-Config 0e21617c)
    (15, 'no_login', ['TIME', 'STAT', 'TALK', 'CQ', 'BEACON'], ('guest',)),
    (16, 'no_login', ['PARAMETER']),   # DEV-CLI d71221bc (was 15, renumbered after T1 at merge)
    # telnet guest: read only (KOORDINATION>CLI-74; TALK/CQ/BEACON stay blocked by tag), PARAMETER like PARMS
    (17, 'no_login', ['TIME', 'STAT', 'PARAMETER'], ('telnet_guest',)),
    (18, 'no_login', ['PARAMETER'], ('guest',)),
    (19, 'no_login', ['ABLN', 'ABTX']),             # APRS bulletins (N128, DEV-Rechte): basic and extended
    (20, 'no_login', ['ABLN'], ('guest',)),         # reading the board only (KOORDINATION Q2)
    (21, 'no_login', ['MAP']),                      # station map (P159, DEV-Web): basic and extended
    (22, 'no_login', ['MAP'], ('guest', 'telnet_guest')),   # KOORDINATION>WEB-49 F2: guests like INFO/PORT
    (23, 'no_login', ['LT'], ('basic', 'extended', 'guest')),   # PRIO 163 (DEV-BBS): bulletins by theme, like LB
    # R83-2 D2 (KOORDINATION>CORE-370, live 02.01.): a stored 'admin' with lists of its own (no 'all', an old rights
    # editor save) never got the rights made later - the user DB sync was refused to a logged in admin. Only lists
    # without 'all' get them (a list with 'all' has them already); nothing is removed; a notice tells the sysop
    (24, 'with_login', ['userdb_sync', 'udb_get'], ('admin',)),     # PRIO 91: OPT 29 sync, UDB GET (function rights)
    # the commands versions 1-23 gave 'basic' and 'extended' (an enumerated 'admin' got none of them)
    (25, 'no_login', ['ABLN', 'ABTX', 'ALIAS', 'ALTER', 'BEACON', 'BIRTHDAY', 'CITY', 'COMP', 'CONVERS', 'CQ', 'FS',
                      'GEB', 'GUEST', 'L', 'LOCATOR', 'LT', 'MAP', 'PARAMETER', 'PERSONAL', 'S', 'SHOUT', 'SI', 'STAT',
                      'TALK', 'TEL', 'TIME', 'UDB', 'WEBCODE'], ('admin',)),
    (26, 'no_login', ['ANSI']),                     # R83-2 D5 (user 02.01.): ANSI colours to oneself, like LANG
    (27, 'no_login', ['ANSI'], ('guest', 'admin')),  # where LANG stands too (an 'admin' with 'all' is skipped)
)
# versions whose additions the sysop is told about (cfg_notices 'cfg_note_rights_added'), once, only if any
CLI_RIGHTS_NOTICE = frozenset((24, 25))
