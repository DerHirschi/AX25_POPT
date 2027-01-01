"""
The field lists and limits of the User-DB window's facade (UserDB/userdb_ui_port.py), pure (KOORDINATION>USERDB-72,
R58): the GUI imports them (gui/UserDB/userdb_access.py, telnet_access_model.py) without the core. Constants only,
no import (tests/test_import_allowed_pure.py).

    ENTRY_FIELDS     the fields userdb.entry answers (the plain copy of an entry; no password)
    SET_FIELDS       the fields userdb.entry_set takes: name -> (type(s), max length or None)
    TN_ACCESS_MODES  the telnet access modes of userdb.telnet_access_set, order of the window's combobox; the
                     values of ax25/ax25_ports/telnet/telnet_auth.py (tests/test_userdb_fields.py keeps them equal)
"""

CALL_MAX = 12
TEXT_MAX = 4000             # Info, CText
FIELD_MAX = 200             # one line fields
SYS_PW_MAX = 1000           # SYS password (a string the BAYCOM / MD5 login picks from)
CALLS_MAX = 5000            # calls per delete / list
CONN_HIST_ROWS_MAX = 250    # userdb.conn_history: the newest rows of a call (worst case below the job result cap)
SYMBOLS_MAX = 1000          # userdb.symbols: calls per question
OWN_CALL_BLOCK = 'userdb_own_call_block'     # entry_set job_done error: an own call is never blocked (E12.58)
SYMBOL_TEXT_MAX = 2         # one APRS symbol part (radio data)
CONN_HIST_SKIP_MAX = 10 ** 7  # userdb.conn_history skip (page start)
CONN_HIST_TEXT_MAX = 40     # one text field of a row (call, port type, time)
CONN_HIST_VIA_MAX = 8       # digipeaters of a row
# the plain row of userdb.conn_history (the window's columns plus the icon key)
CONN_HIST_FIELDS = ('ch_id', 'own_call', 'port_id', 'typ', 'image_typ', 'via', 'duration', 'tx_bytes_n',
                    'rx_bytes_n', 'tx_pack_n', 'rx_pack_n', 'time')
# the fields the window shows (read) - the plain copy of an entry; passwords are not among them
ENTRY_FIELDS = ('call_str', 'Name', 'QTH', 'LOC', 'Distance', 'PRmail', 'Email', 'HTTP', 'Encoding', 'Software',
                'ZIP', 'Land', 'TYP', 'pac_len', 'max_pac', 'last_edit', 'Connects', 'Language', 'Info', 'CText',
                'sys_pw_legacy_popt', 'sys_pw_autologin', 'sys_pw_parm', 'sys_pw_type', 'bbs_pw_type', 'AXIP',
                'Sysop_Call', 'sys_profile_seen', 'prp_handshake_always', 'prp_cli_esc_always', 'prp_auto_login',
                'comp_peer', 'rights', 'blocked', 'Lat', 'Lon', 'ansi')
# the fields the window writes: name -> (type(s), max length or None)
_STR, _INT, _BOOL = (str,), (int,), (bool,)
SET_FIELDS = {
    'Name': (_STR, FIELD_MAX), 'QTH': (_STR, FIELD_MAX), 'LOC': (_STR, 10), 'PRmail': (_STR, FIELD_MAX),
    'Email': (_STR, FIELD_MAX), 'HTTP': (_STR, FIELD_MAX), 'Encoding': (_STR, 40), 'ZIP': (_STR, 40),
    'Land': (_STR, FIELD_MAX), 'Language': (_INT, None), 'pac_len': (_INT, None), 'max_pac': (_INT, None),
    'CText': (_STR, TEXT_MAX), 'Info': (_STR, TEXT_MAX), 'sys_pw_parm': ((list,), 3),
    'sys_pw_autologin': (_BOOL, None), 'sys_pw_legacy_popt': (_BOOL, None), 'sys_pw_type': (_STR, 10),
    'TYP': (_STR, 15), 'Sysop_Call': (_STR, CALL_MAX), 'AXIP': ((list,), 2), 'sys_profile': (_STR, 64),
    'prp_handshake_always': ((bool, type(None)), None), 'prp_cli_esc_always': ((bool, type(None)), None),
    'prp_auto_login': (_BOOL, None), 'comp_peer': (_STR, 20), 'rights': ((str, dict, type(None)), None),
    'blocked': (_BOOL, None), 'ansi': (_STR, 4),
    # new passwords only (the window takes a new one or 'delete'): '' clears; never answered
    'sys_pw': (_STR, SYS_PW_MAX), 'bbs_pw': (_STR, None), 'bbs_pw_type': (_STR, 10),
}
# SECURITY>KOORDINATION-255 S2: one line fields (CLI output, answers to other stations) - control characters are
# removed (CR/LF, ESC sequences); Info and CText keep theirs (several lines, the sysop's own texts)
ONE_LINE_FIELDS = ('Name', 'QTH', 'LOC', 'PRmail', 'Email', 'HTTP', 'Encoding', 'ZIP', 'Land', 'TYP', 'Sysop_Call',
                   'sys_profile', 'comp_peer', 'sys_pw_type', 'bbs_pw_type')
# KOORDINATION>USERDB-139 / CORE>USERDB-19: does the station show ANSI (ESC sequences)? auto = by the SID flag A
# or the software it reported (the core decides; unknown values count as auto)
ANSI_MODES = ('auto', 'yes', 'no')
PAC_LEN_RANGE = (0, 256)        # the window's choice; 0 = the port's value (ax25Connection takes only != 0)
MAX_PAC_RANGE = (0, 7)

# the telnet access modes on the facade (= telnet_auth.TN_ACCESS_*)
TN_ACCESS_OFF = 'off'           # no telnet login (default)
TN_ACCESS_PASSWORD = 'password'  # call + password
TN_ACCESS_CALL = 'call'         # call only (no password, the sysop knows the risk)
TN_ACCESS_MODES = (TN_ACCESS_OFF, TN_ACCESS_PASSWORD, TN_ACCESS_CALL)


def normalize_access(mode) -> str:
    """ a known mode or TN_ACCESS_OFF (as telnet_auth.normalize_access) """
    return mode if mode in TN_ACCESS_MODES else TN_ACCESS_OFF
