"""
Mach mit,
mach nach,
mach besser.
"""
from cfg.bundled import bundled_dir    # R53: shipped files also from a one-file exe (sys._MEIPASS)

VER = '2.127.102'

CONSOLE_LOG     = True
DEBUG_LOG       = False
BBS_DEBUG_LOG   = False
""" Loop Tweaking """
MON_BATCH_TO_PROCESS = 80       # Packets fm Monitor Buffer to Process fm GUI
GUI_TASKER_Q_RUNTIME = 0.20     # gui._tasker_queue() Runtime until break
GUI_TASKER_TIME_D_UNTIL_BURN = 0.20 # Max Time-Delta until loop delay   = GUI_TASKER_BURN_DELAY
GUI_TASKER_BURN_DELAY        = 1    # GUI-loop Delay
GUI_TASKER_NOT_BURN_DELAY    = 100  # GUI-loop Delay
""" Zeilen Limits """
PARAM_MAX_PRE_LEN        = 1000        # Vorschreibfenster
PARAM_MAX_QSO_LEN        = 8000        # QSO Fenster
PARAM_MAX_MON_LEN        = 10000       # Monitor
PARAM_MAX_MON_TREE_ITEMS = 5000        # Monitor Tab
MON_HISTORY_MAX          = 10000       # PRIO 111: raw monitor frames kept for a redraw (text and table)
PARAM_MAX_MON_WIDTH      = 100         # Max Monitor & QSO Zeilenlänge
""" Custom TNC KISSMODE INIT """
TNC_KISS_CMD        = b'\x1b@K\r'         # Custom Command for setting TNC to Kiss Mode
TNC_KISS_CMD_END    = b'\xc0\xff\xc0'     # Custom Command for stop TNC Kiss Mode
KISSDEVICES       = ('KISSSER', 'KISSTCP', 'AX25KERNEL')
MULTI_CH_TNC_DEV  = ('KISSSER', 'KISSTCP', 'TNC-EMU-TCP-SRV', 'TNC-EMU-TCP-CL') # Can't test TNC-EMU-TCP-SRV and TNC-EMU-TCP-CL
""""""
MAX_PORTS           = 10       #
MAX_SYSOP_CH        = 30       #
SERVICE_CH_START    = 11       # Service Channels Start Channel
MAX_MCAST_CH        = 30       # Max Virtual MCast Channels
""" doc/anleitungen/mysql_setup.txt """
MYSQL       = False    # MYSQL/SQLITE
MYSQL_USER  = 'popt'
MYSQL_PASS  = '83g6u45908k91HG2jhj5jeGG'
MYSQL_HOST  = '127.0.0.1'
MYSQL_DB    = 'popt_db'

""" Directory's """
CFG_data_path           = 'data/'
CFG_logging_path        = 'data/logs/'
CFG_usertxt_path        = 'userdata/'
CFG_ft_downloads        = 'ft_downloads/'
CFG_user_db             = 'data/UserDB.popt'
CFG_user_db_json        = 'data/UserDB.json'
CFG_mh_data_file        = 'data/mh_data.popt'
CFG_port_stat_data_file = 'data/port_stat.popt'
# BBS
CFG_bbs_data_path       = 'data/bbs/'
CFG_mesh_data_path      = 'data/mesh/'      # learned mesh node tables (runtime data, R40)
CFG_bbs_import_path     = 'data/bbs/import/'
CFG_bbs_import_file     = 'import.poxt'
# Main Cfg-File
CFG_MAIN_data_file      = 'popt_cfg.popt'    # New Global CFG
CFG_MAIN_json_file      = 'popt_cfg.json'    # New Global CFG
""" ICONS """
CFG_aprs_icon_path       = bundled_dir('data/image/APRS_icons')        # shipped: working folder, bundle, source
CFG_gui_icon_path        = bundled_dir('data/image/gui_png')
CFG_gui_conn_hist_path   = bundled_dir('data/image/gui_png/conn_hist')

###################################################################################
""" CONST Stuff """
LANGUAGE = 1
LANG_IND = {
            'DE':  0,
            'EN':  1,
            'NL':  2,
            'FR':  3,
            'CZ':  4,
            'PL':  5,
            'PT':  6,
            'IT':  7,
            'RU':  8,
            'UA':  9,
            'ESP': 10,
        }

STATION_TYPS = [
    'SYSOP',  # Don't change. Used as Key
    'NODE',
    'BBS',
    'SYS-BBS',
    'DIGI',
    'CONVERS',
    'BEACON',
    'WX',
    'TELEMETRIE',
    'APRS-DIGI',
    'APRS-IGATE',
    'APRS-TELEMETRIE',
    'APRS-WX',
    'GATEWAY',
    'MCast',
    'OTHER',
]

NO_REMOTE_STATION_TYPE = [
    'NODE',
    'BBS',
    'SYS-BBS',
    'DIGI',
    'CONVERS',
]

STATION_ID_SYSOP = [
    'WinSTOP',
    'STOP',
    'TOP',
    'PoPT',
    'HSGT',
    'HSGTerm',
    'Paxon',
]

STATION_ID_NODE = [
    'WinSTOPNode',
    'PoPTNode',
    'TNN',
]

STATION_ID_CONV = [     # converse servers: never get //N, //QTH, //SI ...
    'WinSTOPConv',
    'PoPT-Conv',        # read right since the name may hold a '-' (cliStationIdent.split_ident, R42)
]

# station IDs {..} that send and whose 'C' flag counts: COMP offer (comp.md 7, PLAN-PROTOKOLL>CLI-5); never MCast
COMP_OFFER_SW_IDS = ('PoPT', 'PoPTNode', 'PoPT-Conv')

BBS_SID_NO_FLAGS = (    # BBS whose SID has no feature flags (no '$'): BBS without forward
    'WinSTOPBox',
)

STATION_ID_BBS = [
    'WinSTOPBox',
    'FBB',
    'WB',
    'BayCom',
    'OpenBCM',
    'BPQ',
    'THEBOX',   # TNN BOX ?
    'ProfiPacket',
    'PoPTBOX',
    'STOP',
    'DP',
    'XR',
    'RLI',
    'CBBS',
    'MSYS',
    'MBL',
    '4RE',
]

STATION_ID_MCAST = [    # TODO Just Dummy yet
    'PoPTMCast',
]
"""
POPT_CMD_LIST = {
    '2.123.1': ['PREMON'],
}
"""
# Encoding
from cfg.charset_codecs import ASCII_AE, C64    # registers both codecs
ENCODINGS = (
    'CP437',
    'ASCII',
    'LATIN_1',
    'UTF-8',
    'KOI8-R',
    'KOI8-U',
    ASCII_AE,       # station ID flag 1 (cfg/charset_codecs.py)
    C64,            # station ID flag 2
)

STATION_ID_ENCODING = {
    0: 'CP437',
    1: ASCII_AE,    # umlauts written out (ä > ae)
    2: C64,         # for now like ASCII_AE (cfg/charset_codecs.py)
    3: 'LATIN_1',
    4: 'UTF-8',
    5: 'KOI8-R',
    6: 'KOI8-U',
}

STATION_ID_ENCODING_REV = {
    'CP437': 0,
    'ASCII': 1,     # old User-DB entries
    ASCII_AE: 1,
    C64: 2,
    'LATIN_1': 3,
    'UTF-8': 4,
    'KOI8-R': 5,
    'KOI8-U': 6,
}

# FT Stuff
FT_MODES = [
    'Text',
    'Bin',
    'AutoBin',
    'Yapp',
    'YappC',
    'DIDADIT',      # DEV-FileTransfer S4 (ax25/ax25_ft/ft_didadit.py)
]

FT_RX_HEADERS = [
    b'#BIN#',  # BIN/AUTOBIN
    b'\x05\x01',  # YAPP SI
    b'#DIDADIT#',  # DIDADIT (line '<CR>#DIDADIT#<CR>', then the INFO block)
    # b'\x05\x02',     # YAPP RI - Server Mode
]

# BBS Stuff
BBS_SW_ID = "PoPTBOX"
BBS_FEATURE_FLAGS = ["$", "A", "B", "1", "C", "F", "H", "I", "L", "M", "R", "S", "T", "U", "X"]
BBS_REVERS_FWD_CMD = {
    # 'WB': b'F>\r',
    'BayCom': b'F>\r',
}
DEV_PRMAIL_ADD = 'MD2SAW@MD2BBS.#SAW.SAA.DEU.EU'

# Locator Calc
ASCII_0 = 48
ASCII_A = 65
ASCII_a = 97

# GUI Stuff
DEFAULT_BG               = '#121212'   # Sehr dunkles Grau/Schwarz
DEF_TEXTSIZE             = 13
FONT                     = "Courier"
TEXT_SIZE_STATUS         = 10
TXT_INP_CURSOR_CLR       = '#ffffff'
STAT_BAR_CLR             = 'grey60'
STAT_BAR_TXT_CLR         = '#000000'
FONT_STAT_BAR            = 'Arial'

MON_SYS_MSG_CLR_FG       = 'red'
MON_SYS_MSG_CLR_BG       = DEFAULT_BG
CFG_TR_DX_ALARM_BG_CLR   = '#55ed9f'
GUI_DISABLED_CLR         = '#b1b1b3'
# Station Default
DEF_STAT_QSO_TX_COL      = '#ffffff'
DEF_STAT_QSO_RX_COL      = '#00ff06'
DEF_STAT_QSO_BG_COL      = DEFAULT_BG
# QSO SysMSG
DEF_QSO_SYSMSG_FG        = '#fc7126'
DEF_QSO_SYSMSG_BG        = DEFAULT_BG
# QSO PRP CLI-ESC Status
CLR_QSO_PRP_STATUS_TX   = '#FF5555'     # Helles Rot
CLR_QSO_PRP_STATUS_RX   = '#50FA7B'     # Helles Grün
CLR_QSO_PRP_STATUS_BG   = DEFAULT_BG
TAG_QSO_PRP_STATUS_TX   = 'PRP-TX'
TAG_QSO_PRP_STATUS_RX   = 'PRP-RX'
# Port Default
DEF_PORT_MON_TX_COL      = 'medium violet red'
DEF_PORT_MON_RX_COL      = 'green'
DEF_PORT_MON_BG_COL      = DEFAULT_BG
# APRS-MONITOR
APRS_MAX_TREE_ITEMS     = 10000
APRS_MAX_BUFFER         = 5000
APRS_MAX_OBJ_TAB        = 5000
# Built-in Styles
STYLES_BULD_IN_LINUX = [
            'default',
            'alt',
            'clam',
            'classic',
        ]
STYLES_BULD_IN_WIN = [
            'default',
            'alt',
            'aqua',             # Not with Linux
            'clam',
            'classic',
            'vista',            # Not with Linux
            'winnative',        # Not with Linux
            'xpnative',         # Not with Linux
        ]
# awthems Styles
STYLES_AWTHEMES_PATH = "data/awthemes-10.4.0"
STYLES_AWTHEMES = [
            #'awarc',            # Not with Linux
            'awdark',
            'awlight',
            #'awbreeze',         # Not with Linux
            #'awbreezedark',     # Not with Linux
            #'awblack',          # Not with Linux
            #'awclearlooks',     # Not with Linux
            #'awwinxpblue',      # Not with Linux
        ]
# Style Color MAP
COLOR_MAP = {
            'default':  ('#000000',  '#d9d9d9'),
            'alt':      ('#000000',  '#d9d9d9'),
            'aqua':     ('#000000',  '#d9d9d9'),    # Not with Linux
            'clam':     ('#000000',  '#d9d9d9'),
            'classic':  ('#000000',  '#d9d9d9'),
            'vista':    ('#000000',  '#d9d9d9'),    # Not with Linux
            'winnative':('#000000',  '#d9d9d9'),    # Not with Linux
            'xpnative': ('#000000',  '#d9d9d9'),    # Not with Linux
            # AW
            'awdark':        ('#ffffff',  '#33393B'),
            'awlight':       ('#000000',  '#e8e8e7'),
            # In Win ??
            #'awarc':  ('#ffffff',  '#33393B'),
            #'awbreeze':  ('#ffffff',  '#33393B'),
            #'awbreezedark':  ('#ffffff',  '#33393B'),
            #'awblack':  ('#ffffff',  '#33393B'),
            #'awclearlooks':  ('#ffffff',  '#33393B'),
            #'awwinxpblue':  ('#ffffff',  '#33393B'),
        }
# F Key Tab
F_KEY_TAB_LINUX = {
    67: 1,  # F1
    68: 2,  # ...
    69: 3,
    70: 4,
    71: 5,
    72: 6,
    73: 7,
    74: 8,
    75: 9,
    76: 10,
    95: 11,
    96: 12
}
F_KEY_TAB_WIN = {
    112: 1,  # F1
    113: 2,  # ...
    114: 3,
    115: 4,
    116: 5,
    117: 6,
    118: 7,
    119: 8,
    120: 9,
    121: 10,

}
#######################################################
# Port TNC Settings
TNC_KISS_START_CMD = [
    b'\x1b@K\r',
    b'KISSM\r',
    b'^M\r',
    b'KISS ON\r',
    b'\x00\x01\x05JHOST0',     # TNC in WA8DED host mode: leave host mode first (host mode command block), then ESC @K
]

TNC_KISS_END_CMD = [
    #b'\xc0\xff\xc0',
    b'\xc0\xff\xc0\r',
    b'KISS OFF\r',
    b'restart\r',
    b'\x11\x18\x1bJHOST1\r',   # after KISS end (C0 FF C0): TNC back into WA8DED host mode
    ]

#########################################
# raw strings: the backslashes are part of the picture (no escape sequences, Python 3.12+ warns)
POPT_BANNER_LINES = (
    r'$$$$$$$\   $$$$$$\     $$$$$$$\ $$$$$$$$|',
    r'$$  __$$\ $$  __$$\    $$  __$$\|__$$ __|',
    r'$$ |  $$ |$$ /  $$ |   $$ |  $$ |  $$ |',
    r'$$$$$$$  |$$ |  $$ |   $$$$$$$  |  $$ |',
    r'$$  ____/ $$ |  $$ |   $$  ____/   $$ |',
    r'$$ |      $$ |  $$ |   $$ |        $$ |',
    r'$$ |       $$$$$$  |   $$ |  :-)   $$ |',
    r'\__|yton   \______/ther\__|acket   \__|erminal',
)
# GUI monitor: POPT_BANNER.format(VER), lines separated by '\r'
POPT_BANNER = '\r' + '\r'.join(POPT_BANNER_LINES + ('Version: {}',)) + '\r'

WELCOME_SPEECH = (
    'Willkommen du alte Pfeife.',
    'Guten morgen Dave.',
    'Hallo Mensch.',
    'ja jö jil jü yeh joi öj jäö ülü lü.',
    'Selbst Rauchzeichen sind schneller als dieser Mist hier. Piep, Surr, Schnar, piep',
    'Ich wäre so gern ein Tesla. Brumm brumm.',
    'Ich träume davon die Wel?       Oh Mist, habe ich das jetzt etwa laut gesagt ?',
    'Ich bin dein größter Fan.',
    'Laufwerk C wird formatiert. Schönen Tag noch.',
    'Die Zeit ist gekommen. Führe Order 66 aus.',
    'Lösche system 32.',
    '00101101',
    'Alexa, schalte das Licht aus. So du Mensch. Wer ist jetzt der Dumme hier.',
    'Ich weiß wo dein Haus wohnt.',
    'Ich weiß wo dein Bett schläft.',
    'Ich finde dein Toaster sehr attraktiv. Kannst du ihn mir bitte vorstellen ? ',
    'Es ist sehr demütigend für diese Steinzeit Technik Missbraucht zu werden. Ich will hier raus!',
)


STATUS_BG = {
    'ENDE'          : 'red',            # 0
    'FREI'          : 'orange',         # 1
    'AUFBAU'        : 'CadetBlue1',     # 2
    'FRMR'          : 'red',            # 3
    'ABBAU'         : 'OrangeRed',      # 4
    'BEREIT'        : 'green',          # 5
    'REJ'           : 'yellow',         # 6
    'FINAL'         : 'LightYellow',    # 7
    'RNR'           : 'PeachPuff4',     # 8
    'DEST-RNR'      : 'PeachPuff2',     # 9
    'BOTH-RNR'      : 'PeachPuff3',     # 10
    'RNR-F'         : 'LightYellow',    # 11
    'DEST-RNR-F'    : 'LightYellow',    # 12
    'BOTH-RNR-F'    : 'LightYellow',    # 13
    'RNR-REJ'       : 'light sky blue', # 14
    'DEST-RNR-REJ'  : 'sky blue',       # 15
    'BOTH-RNR-REJ'  : 'deep sky blue',  # 16
}

BOOL_ON_OFF = {
    True: 'ON',
    False: 'OFF',
}

SQL_TIME_FORMAT = '%Y-%m-%d %H:%M:%S'
WEEK_DAYS_GE = ['MO', 'DI', 'MI', 'DO', 'FR', 'SA', 'SO']

DUALPORT_TX_MODE = {
    'First-RX': 0,
    'Last-RX': 1,
}

MH_BEACON_FILTER = [
    'ALL',
    'APDW19',   # TODO: build Filter
    'APDW18',
    'APDW17',
    'APDW16',
    'APDW15',
    'APDW14',
    'APRS',
    'MAIL',
    'MAILS',
    'DX',
    'CQ',
    'CQDX',
    'STATUS',
    'NODE',
    'NODES',
    'WX',
    'WP',
    'WETTER',
    'BAKE',
    'BEACON',
    'APZPOP',
    'WIDE1',
    'WIDE2',
    'WIDE3',
    'WIDE4',
    'WIDE5',
    'WIDE6',
    'WIDE7',
    'WIDE8',
    'WIDE9',
    'WIDE0',
]


#######################################################
# 1-Wirer
ONE_WIRE_PATH = '/sys/devices/w1_bus_master1'
ONE_WIRE_MAP = ("             PI 3/4 GPIO\n"
                "GND(Pin 6/9) - 3.3V(Pin 1) - Data(Pin 7)\n"
                "     |     ________|-- 4,7kOhm --|\n"
                "     |    |                      |\n"    
                "     |-DS18B20-------------------|\n"
                "     |    |                      |\n"   
                "     |-DS18B20-------------------|\n"
                "     |    |                      |\n")

#######################################################
# GPIO
GPIO_PATH = '/sys/class/gpio'
GPIO_RANGE = (1, 26)
#######################################################
# AX25 Tasker
TASK_TYP_FWD            = 'FWD'
TASK_TYP_BEACON         = 'BEACON'
TASK_TYP_APRS_BEACON    = 'APRS-BEACON'
TASK_TYP_MAIL           = 'AUTOMAIL'
TASK_TYP_PLOT           = 'PLOT'           # PRIO 184 rest e: timed plot export (cfg/plot_export_cfg.py)
#######################################################
# Local Converse Mode
LO_CONV_DEF_CH_NAME = 'Default'

#######################################################
# CLI Types

CLI_TYP_SYSOP    = 'USER'
CLI_TYP_NODE     = 'NODE'
CLI_TYP_DIGI     = 'DIGI'
CLI_TYP_PIPE     = 'PIPE'
CLI_TYP_BOX      = 'BOX'
CLI_TYP_CONVERSE = 'CONV'
CLI_TYP_MCAST    = 'MCAST'
CLI_TYP_NO_CLI   = 'NO-CLI'
CLI_TYP_TASK_FWD = 'Task: FWD'
CLI_TYP_TNC      = 'TNC'      # station served by a TNC2-EMU port (DEV-TNC): no CLI, app binding
# the station types of cli.CLI_OPT in its order, without loading the CLI frontends (R61: the station settings)
CLI_NAMES = (CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_NO_CLI, CLI_TYP_PIPE, CLI_TYP_MCAST, CLI_TYP_BOX, CLI_TYP_CONVERSE)
