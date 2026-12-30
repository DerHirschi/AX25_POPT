""" Frozen copy (test fixture) of the user DB load of PoPT 2.127.99 (R80, commit ed934cb3e): the Client class as
it was, and the load steps of UserDB.__init__ of that version: Client() + set_obj_att_fm_dict per entry
(cfg/obj_attr.py of then). Never import the live UserDBmain here: the point is the old code. Copied verbatim,
not to be edited (B19 downgrade test, KOORDINATION). """
# flake8: noqa
from datetime import datetime                    # imports of UserDBmain 2.127.99 the class uses
from fnc.str_fnc import conv_time_DE_str

_CLIENT_MUTABLE_DEFAULTS = ('NODE', 'BBS', 'Other', 'routes', 'sys_pw_parm')


class Client(object):
    # def __init__(self, call):
    call_str = 'NOCALL'
    Call = 'NOCALL'
    SSID = 0
    Alias = ''
    TYP = ''

    Name = ''
    Land = ''
    ZIP = ''
    QTH = ''
    LOC = ''
    Lat = 0
    Lon = 0
    Distance = 0
    PRmail = ''
    Email = ''
    HTTP = ''
    Info = ''

    NODE = []
    BBS = []
    Other = []
    Sysop_Call = ''

    #via_NODE_HF = ''
    #via_NODE_AXIP = ''
    AXIP = '', 0
    QRG1 = ''  # 27.235FM-1200-AD/AI/FX
    QRG2 = ''
    QRG3 = ''
    QRG4 = ''
    QRG5 = ''
    Software = ''

    last_edit = conv_time_DE_str()
    # last_seen = datetime.datetime.now() # TODO Get from MH
    last_conn       = None
    Connects        = 0
    # GUI OPT
    Encoding        = 'CP437'    # 'UTF-8'
    pac_len         = 0
    max_pac         = 0
    CText           = ''
    routes          = []

    # CLI
    cli_sidestop    = 20
    Language        = -1
    bbs_newUser     = True
    # BOX
    # box_user_cfg = {}
    # == Private !!!
    software_str                        = ''
    sys_pw                              = ''                # PW für Remote Station
    sys_pw_autologin                    = False
    # U-2 (CLI>USERDB-15, SECURITY>CLI-26): auto login may answer the old PoPT 2.127.11 prompt without a call
    # (only together with sys_pw_autologin; the CLI checks the rest). Local only, never copied or exported.
    sys_pw_legacy_popt                  = False
    sys_pw_parm                         = [5, 80, 'SYS']
    sys_pw_type                         = 'BAYCOM'          # login at the remote station: BAYCOM/MD5
    # BBS login of this user at our BOX (cli/cli_main/login_pw.py). Plain text: the BayCom position
    # and the MD5 challenge procedure need the password itself on both sides (OpenBCM, TNN, FBB).
    bbs_pw                              = ''
    bbs_pw_type                         = 'OFF'             # OFF/BAYCOM/MD5
    # PRIO 62 SP1: system profile of the remote software (UserDB/sysprofile_detect.py), local only.
    sys_profile                         = ''                # '' = detect, else profile id chosen by the sysop
    sys_profile_seen                    = ''                # last detection '<id> <version>' (display only; never
    #                                                         decides login, password type or rights, SECURITY)
    # PRIO 79 game lobby: invitations wanted? Only the user turns it on (GAME OPTIN), the sysop may only turn it off
    game_invite                         = 'off'             # off | online | pn (on the entry of the base call)
    # COMP (DEV-FileTransfer ax25_comp/conn_comp.allow_peer): may this station switch COMP on? '' = global
    # setting ft_cfg comp_allow_peer, 'on' / 'off' override it for this station; any other value counts as ''
    comp_peer                           = ''
    # A3 S0 model v2 (UserDB/userdb_meta.py): source and time per public field, local change number
    # PRIO 86 E7 address book of the message center (UserDB/addressbook.py): on the base call, local only
    ab_member                           = False             # in the address book
    ab_fav                              = False             # favourite (shown first)
    ab_note                             = ''                # sysop's note, at most AB_NOTE_MAX
    # PRIO 90 mail footer (UserDB/userdb_mail_hint.py): last footer seen in a mail of this BBS, unconfirmed,
    # {sw, f, cs, a, ts, src: 'mail'}; display only, never rights, profile, peer_params. Local only
    mail_hint                           = {}
    # PRIO 91 UDS1 case (b) (UserDB/sync/udb_file.py): the station objected with UDB PRIVAT - never in a UDB GET file
    udb_private                         = False
    meta                                = {}                # {key: [ts, src, origin, hops, crc]}
    rev                                 = 0
    rights: dict or str or None         = None              # Rechte Level / Custom Rechte
    auth_password: str or None          = None              # SYS password (clear text; N169: SYS only)
    prp_pw_sha256: str or None          = None              # N169: PRP secret, hex SHA256(pw) (UserDB/prp_secret)
    ftp_code_secret: str or None        = None              # P145 F3: FTP one-time code secret, 40 hex (UserDB/ftp_code)
    ftp_code_set: str or None           = None              # P145 F3: when it was made, ISO UTC
    AXIP_reported                       = ''                # PRIO 122 S2: UDS1 A, 'host:port' the station published
    heard_reported                      = ''                # PRIO 122 S3a: UDS1 G, YYMMDD a partner last heard it
    wp_rev                              = 0                 # PRIO 122 S4: rev of the last U/M change of a WP field
    prp_pw_len_ok: bool or None         = None              # K-4: the PRP password had >= 10 characters; None unknown
    blocked                             = False             # Allow remote Access
    prp_handshake_always: bool or None  = None              # None = globale PRP-Option
    prp_cli_esc_always: bool or None    = None              # None = globale PRP-Option
    prp_auto_login                      = False             # Automatischer PRP-Login
    # Telnet port (ax25/ax25_ports/telnet): access mode off/password/call, password only as hash
    telnet_access                       = ''                # '' = never set by the sysop (guest possible)
    telnet_pw_hash: str or None         = None
    telnet_pw_set                       = ''                # date the sysop set the password
    # GUI/web login (DEV-Core §7.8, DEV-Web W1): local only, never synchronised, exported or copied
    gui_role                            = ''                # '' = none | admin | operator | viewer
    web_state                           = ''                # '' = no web account | pending/limited/full/off
    web_pw_hash: str or None            = None              # PBKDF2 hash, format like telnet_pw_hash
    web_pw_set                          = ''                # date the password was set
    gui_pw_hash: str or None            = None              # L20: own secret of gui_role (never web_pw_hash)
    gui_pw_set                          = ''                # date the GUI password was set
    # mail servers (POP3, later NNTP/SMTP; doc/protokolle/bbs_pop3.md 6.9): UserDB/mail_access.py, local only
    mail_access                         = False             # an old DB without it: no mail access
    mail_pw                             = ''                # PBKDF2 hash, format like telnet_pw_hash
    mail_pw_set                         = ''                # date the mail password was set

    def __init__(self):
        # U4: mutable class defaults were shared by all entries without an own value
        # (an append on one entry changed every entry). Each instance gets its own copy.
        for name in _CLIENT_MUTABLE_DEFAULTS:
            setattr(self, name, list(getattr(Client, name)))
        self.meta = {}
        self.mail_hint = {}


def set_obj_att_fm_dict(new_obj: object, input_obj: dict):
    for att in list(input_obj.keys()):
        if hasattr(new_obj, att):
            if '__' not in att and not callable(getattr(new_obj, att)):
                setattr(new_obj, att, input_obj[att])
    return new_obj


def load_2127_99(db_load: dict) -> dict:
    """ the entry loop of UserDB.__init__ in 2.127.99 (broken entries dropped, the call repair left out: the
    test files have matching keys) """
    out = {}
    for k, v in db_load.items():
        if v is None or isinstance(v, (str, bytes, list, tuple, int, float)):
            continue
        out[k] = set_obj_att_fm_dict(new_obj=Client(), input_obj=v)
    return out
