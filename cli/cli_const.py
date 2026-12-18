#######################################################
# CLI Default Commands
"""
CLI_DEF_CMD_ALL = ['?', 'ATR', 'AXIP', 'BELL', 'BWSTAT', 'BYE', 'C!', 'CH', 'CHINFO', 'CHIST', 'CHLIST', 'CONNECT', 'CONV', 'CSTAT', 'DXLIST', 'ECHO', 'EMAIL', 'FWDINFO', 'HELP', 'INFO', 'K', 'KM', 'L<', 'L>', 'L@', 'LANG', 'LB', 'LCSTATUS', 'LINFO', 'LL', 'LM', 'LMH', 'LN', 'LOC', 'MH', 'MR', 'NAME', 'NEWS', 'OP',
                   'POPT',
                   #'POKER',
                   'PORT',
                   'PRMAIL', 'PSTAT', 'QTH', 'QUIT', 'R', 'RTT', 'SB', 'SETAXIP', 'SP', 'SR', 'UMLAUT', 'USER', 'VERSION', 'WEB', 'WX', 'ZIP']
"""
CLI_DEF_CMD_BASIC = ['QUIT', 'BYE', 'HELP', '?', 'Q']

# Routing commands of the NODE CLI (cli_cmd_routing.py, TNN syntax). Display for every
# user level from 'basic' up, changes inside the commands need the SYS login.
CLI_ROUTING_CMDS = ['NODES', 'DEST', 'ROUTES', 'LINKS', 'PARMS', 'L4PARMS', 'L3MHEARD', 'ROUTING']
# IP over NET/ROM / AX.25 (TNN IPROUTE, ARP, IPADDR, PING, KERNELIF; IPSTAT = TNN 'STAT I')
CLI_IP_CMDS = ['IPROUTE', 'ARP', 'IPADDR', 'PING', 'KERNELIF', 'IPSTAT']
# User right (User-DB / right levels): routing changes in the NODE CLI without SYS login
CLI_RIGHT_ROUTING_SYSOP = 'routing_sysop'

CLI_DEF_CMD_CONV  = ['L', 'H', 'Q', 'U']

CLI_DEF_CMD_SYSOP = ['QUIT',
                               'BYE',
                               # NODE
                               'ECHO',
                               'CONNECT',
                               'C!',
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
                                'L', 'U', 'H', 'Q', # Converse,
                                # === Path  
                                'PATH',
                     # ==== AUTH

                     'SYS',
                     'LOGOUT',
                      # ==== Monitor
                      'MONITOR',
                      ]

CLI_DEF_CMD_NODE =['QUIT',
                               'BYE',
                               # NODE
                               'ECHO',
                               'CONNECT',
                               'C!',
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
                   ]

CLI_DEF_CMD_BOX = ['QUIT',
                              'BYE',
                              'CH',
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
                   # === Path
                   'PATH',
                   # ==== AUTH
                   'SYS',
                   'LOGOUT',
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
                              '?']


CLI_DEF_CMD_ALL = []

for el in CLI_DEF_CMD_BASIC + CLI_DEF_CMD_SYSOP + CLI_DEF_CMD_NODE + CLI_DEF_CMD_BOX + CLI_DEF_CMD_MCAST:
    if el not in CLI_DEF_CMD_ALL:
        CLI_DEF_CMD_ALL.append(el)

CLI_DEF_CMD_ALL = sorted(CLI_DEF_CMD_ALL)