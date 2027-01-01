"""
TODO: Cleanup/Again/Crap/Bullshit/Kurva

No state at import (KOORDINATION>USERDB-77, R59): the User-DB of the process is made at its first use -
get_user_db(), or the old name USER_DB through the module __getattr__ (PEP 562); the live config is imported
where it is used (_cfg(), the old name POPT_CFG stays readable). In every start path the first
"from UserDB.UserDBmain import USER_DB" (ax25aprs/aprs_dec.py) builds it at the same moment as the import did.
"""
# import datetime
import atexit
import os
import pickle
import functools
import json
import re
import shutil
import stat
import threading
import time
import logging
from datetime import datetime
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

from fnc.ax25_fnc import call_tuple_fm_call_str, validate_ax25Call, validate_aprs_call
from cfg.cfg_fnc import set_obj_att, cleanup_obj_dict, set_obj_att_fm_dict, write_file_atomic
from UserDB import userdb_meta as udb_meta
from fnc.loc_fnc import locator_to_coordinates, locator_distance, coordinates_to_locator, clean_locator
from fnc.str_fnc import conv_time_for_sorting, conv_time_DE_str, str_to_datetime
from cfg.constant import CFG_user_db, MH_BEACON_FILTER, CFG_user_db_json, CFG_data_path

def _cfg():
    """ the live config (cfg.popt_config.POPT_CFG), imported at the use: the import of this module loads no config.
        A test may set UserDBmain.POPT_CFG (mock.patch.object), that one counts then """
    cfg = globals().get('POPT_CFG')
    if cfg is None:
        from cfg.popt_config import POPT_CFG as cfg
    return cfg


HOLD_NEW_MAX = 1000               # calls held at once (hold_new), more -> refused
HOLD_NEW_TTL = 24 * 3600         # a hold without release falls away after this (seconds)

# Copy of UserDB.json as loaded at the last good start (report U1)
CFG_user_db_json_bak = CFG_user_db_json + '.bak'
# R68 (SECURITY>KOORDINATION-405 KANN, DEV-PRP F1): what the N169 migration must know after an older PoPT in
# between - that version drops prp_pw_sha256 on its save, a mark in the entry would not survive. Outside the user
# DB file, owner only like every file of it (the name is secured by its prefix):
#   revoked   base calls whose PRP password was removed: never migrated back from the SYS password
#   own       base call -> {'h': its own PRP secret (hex H), 's': H(SYS) when it was set}: restored while the SYS
#             password is unchanged. H is as secret as the PRP password (N169) - the same protection as UserDB.json.
# Never a clear-text password. A future backup or export of the user DB treats it like UserDB.json: never over
# the net, never into a clear-text export (SECURITY>RECHTE-39 KANN).
CFG_prp_keep_json = CFG_user_db_json + '.prp_keep'
KEEP_MAX = 10000            # calls per list (a user DB of this size is far beyond any station)
# B-0481: the user DB holds the PRP password (plain text until O15) - its file and every copy only for the owner,
# whatever the umask; files written before get it at load. Windows keeps its ACLs (chmod only sets read-only).
SECRET_FILE_MODE = 0o600


def secure_file_mode(path: str) -> bool:
    """ chmod path to SECRET_FILE_MODE if group/others have any right; True if changed. Never raises.
        A symlink is left alone: chmod would change its target, which may be any file (DEV-Security, B-0481). """
    if os.name == 'nt':
        return False
    try:
        st = os.lstat(path)
        if stat.S_ISREG(st.st_mode) and st.st_mode & 0o077:
            os.chmod(path, SECRET_FILE_MODE)
            return True
    except OSError:
        pass                    # gone or not ours: nothing to tighten, the caller goes on
    return False


def secure_userdb_files() -> int:
    """ B-0481, at load: UserDB.json, UserDB.popt and all copies next to them (.bak, .v1.bak, .pre_n54,
        .corrupt-*) to 0600. Returns how many were changed. """
    names = {CFG_user_db_json, CFG_user_db}
    for path in (CFG_user_db_json, CFG_user_db):
        directory, base = os.path.split(path)
        try:
            names.update(os.path.join(directory, n) for n in os.listdir(directory or '.')
                         if n.startswith(base + '.'))
        except OSError:
            pass                # no data directory yet: only the two names themselves
    changed = sum(1 for path in sorted(names) if os.path.isfile(path) and secure_file_mode(path))
    if changed:
        logger.warning(f"User-DB: {changed} file(s) of the user DB were readable by others, now owner only (0600)")
    return changed
WP_FIELD_KEYS = frozenset(('home_bbs', 'name', 'qth', 'zip'))     # PRIO 122 S4: the fields of a WP line

# Client fields with a mutable default (module level: every class attribute is saved)
_CLIENT_MUTABLE_DEFAULTS = ('NODE', 'BBS', 'Other', 'routes', 'sys_pw_parm')

# Never copied to other entries by update_var_fm_dbentry (U16): secrets, rights, access.
# Meant for the later sync/export too (report §6.1) - not yet used there.
LOCAL_ONLY_FIELDS = frozenset((
    'rights', 'blocked', 'auth_password', 'prp_pw_sha256', 'ftp_code_secret', 'ftp_code_set', 'prp_pw_len_ok', 'sys_pw', 'sys_pw_parm', 'sys_pw_autologin', 'sys_pw_type',
    'sys_pw_legacy_popt',
    'bbs_pw', 'bbs_pw_type',
    'telnet_access', 'telnet_pw_hash', 'telnet_pw_set',
    'gui_role', 'gui_pw_hash', 'gui_pw_set', 'web_state', 'web_pw_hash', 'web_pw_set',
    'mail_access', 'mail_pw', 'mail_pw_set',
    'prp_handshake_always', 'prp_cli_esc_always', 'prp_auto_login', 'AXIP',
    'sys_profile', 'sys_profile_seen', 'game_invite', 'comp_peer', 'ansi',
    'meta', 'rev', 'wp_rev',
    'ab_member', 'ab_fav', 'ab_note',
    'mail_hint',
    'udb_private',
))

# R1 / N10 F7: fields anyone may see (free list, not a block list): (key, Client attribute, max length).
# Personal fields belong to the base call (F6); the technical ones come from the exact entry.
PUBLIC_PERSONAL_FIELDS = (('name', 'Name', 20), ('qth', 'QTH', 40), ('loc', 'LOC', 10), ('zip', 'ZIP', 10),
                          ('land', 'Land', 30), ('home_bbs', 'PRmail', 64), ('http', 'HTTP', 80))
PUBLIC_TECH_FIELDS = (('typ', 'TYP', 15), ('software', 'Software', 30))
# Only for the sysop, never passwords, hashes or PRP secrets
SYSOP_FIELDS = (('email', 'Email', 40), ('info', 'Info', 200), ('sysop_call', 'Sysop_Call', 9),
                ('alias', 'Alias', 9), ('last_conn', 'last_conn', 25), ('last_edit', 'last_edit', 25),
                ('telnet_access', 'telnet_access', 10))
_LOCATOR_RE = re.compile(r'[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2}([A-X]{2})?)?)?')     # fullmatch: no '\n' (R73)


def _clean_text(value, max_len: int) -> str:
    """ Printable one-line text, '' for anything that is not plain text or number. """
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ''
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(value))
    return ' '.join(text.split())[:max_len]


AB_NOTE_MAX = 200           # PRIO 86 E7: note of an address book entry
GAME_INVITE_LEVELS = ('off', 'online', 'pn')     # PRIO 79
_PROFILE_ID_CHARS = frozenset('abcdefghijklmnopqrstuvwxyz0123456789.-')


# longest value of a field a station sets itself (CLI NAME/QTH/LOC/ZIP/PRMAIL/EMAIL/WEB, #NAM# lines)
SELF_SET_MAX = {attr: n for _key, attr, n in PUBLIC_PERSONAL_FIELDS + (SYSOP_FIELDS[0],)}


def clean_user_field(attr: str, value) -> str:
    """ Text a station sends for one of its own fields: printable only (no ESC, BEL, NUL ...), one line,
        cut to the length the views show (SELF_SET_MAX, 40 for an unknown field). '' for no text. """
    return _clean_text(value, SELF_SET_MAX.get(attr, 40))


def valid_profile_id(value) -> bool:
    """ PRIO 62: id of a system profile (file name of cfg/sysprofile/<id>.ini): a-z, 0-9, '.', '-',
        1-32 characters, starting with a letter or digit. """
    return (isinstance(value, str) and 0 < len(value) <= 32 and value[0] not in '.-'
            and all(ch in _PROFILE_ID_CHARS for ch in value))


def _objected(ent, base) -> bool:
    """ N206: the entry or its base call said UDB PRIVAT ON (the rule of UserDB/sync/udb_file) """
    return getattr(ent, 'udb_private', False) is True or getattr(base, 'udb_private', False) is True


def plausible_locator(loc) -> str:
    """ Maidenhead locator (4, 6, 8 or 10 chars) in upper case, or '' if not plausible. """
    if not isinstance(loc, str):
        return ''
    loc = loc.strip().upper()
    return loc if _LOCATOR_RE.fullmatch(loc) else ''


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
    encoding_src    = ''         # GCV-55: '' never set / 'sid' station ID / 'auto' found / 'manual' (fnc/charset_detect)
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
    ansi                                = 'auto'            # USERDB-139: shows ANSI? auto/yes/no (auto = SID flag A)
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

_CLASS_NAMES = {}


SAVE_SOON_DELAY = 0.5      # save_data_soon: default wait to merge requests (seconds)
SAVE_SOON_MAX = 1.0        # never later than this (KOORDINATION: rights changes on disk within 1 s)
SAVE_BATCH = 500           # save_data: entries per hold of the lock


STALE_TEMP_AGE = 60         # seconds: a temp file of write_file_atomic this old belongs to no running save


def remove_stale_temp_files(path: str = None, now: float = None) -> int:
    """ Bug hunt pi1 (kill while saving): every save killed in the middle left its temp file of write_file_atomic
        ('.UserDB.json.<random>.tmp', the whole user DB, 5-16 MB) in data/ for good. Removed at load; only files
        older than STALE_TEMP_AGE, so a save running elsewhere keeps its file. Returns the number removed. """
    path = path or CFG_user_db_json
    directory, base = os.path.dirname(path) or '.', os.path.basename(path)
    now = time.time() if now is None else now
    removed = 0
    try:
        names = os.listdir(directory)
    except OSError:
        return 0
    for name in names:
        if not (name.startswith('.' + base + '.') and name.endswith('.tmp')):
            continue
        full = os.path.join(directory, name)
        try:
            if now - os.path.getmtime(full) < STALE_TEMP_AGE:
                continue
            os.remove(full)
            removed += 1
        except OSError as ex:
            logger.warning(f"User-DB: stale temp file {name} not removed: {ex}")
    if removed:
        logger.info(f"User-DB: removed {removed} temp file(s) of interrupted saves")
    return removed


def load_prp_keep(broken=None) -> tuple:
    """ (revoked: set of base calls, own: {base: {'h', 's'}}) of CFG_prp_keep_json; empty without the file.
    Unreadable or broken: empty, with a WARNING (the migration then works as before this file); a list given as
    broken gets True then """
    from UserDB.prp_secret import secret_bytes
    try:
        with open(CFG_prp_keep_json, 'r', encoding='utf-8') as inp:
            data = json.load(inp)
    except FileNotFoundError:
        return set(), {}
    except (OSError, ValueError) as ex:
        logger.warning(f"User-DB: {CFG_prp_keep_json} not readable ({type(ex).__name__}): removed and own PRP "
                       f"passwords are not known to the N169 migration")
        if isinstance(broken, list):
            broken.append(True)
        return set(), {}
    if not isinstance(data, dict) or not isinstance(data.get('revoked', []), list) \
            or not isinstance(data.get('own', {}), dict):
        logger.warning(f"User-DB: {CFG_prp_keep_json} has an unknown layout, ignored")
        if isinstance(broken, list):
            broken.append(True)
        return set(), {}
    revoked = {c for c in data.get('revoked', []) if isinstance(c, str) and validate_ax25Call(c)}
    own = {}
    for call, rec in data.get('own', {}).items():
        if isinstance(call, str) and validate_ax25Call(call) and isinstance(rec, dict) \
                and secret_bytes(rec.get('h')) is not None and isinstance(rec.get('s'), str):
            own[call] = {'h': rec['h'], 's': rec['s']}
    return revoked, own


def _notice_prp_from_sys(calls, own_lost: bool):
    """ R68 (DEV-PRP F1, KOORDINATION): a security notice per base call whose PRP password the N169 migration set
    from the SYS password again - own_lost: an own one was known and is gone; else it may have been. Never raises,
    never a password or hash; once per call and day (key). """
    try:
        from core.security import get_security
        day = time.strftime('%Y%m%d', time.gmtime())
        for call in sorted(calls)[:50]:
            get_security().notice('userdb', 'prp_from_sys', text_key='sec_ntc_udb_prp_from_sys',
                                  args={'call': call}, severity='warn' if own_lost else 'info',
                                  ref=f'call:{call}', key=f'userdb|prp_from_sys|{call}|{day}')
    except Exception as ex:     # noqa: BLE001 - the WARNING in the log says it already
        logger.warning(f"User-DB: security notice N169 PRP failed ({type(ex).__name__})")


def store_prp_keep(revoked, own) -> bool:
    """ writes both lists (sorted, at most KEEP_MAX each); the file goes when both are empty. False on error """
    revoked = sorted({str(c) for c in revoked})[:KEEP_MAX]
    own = {k: own[k] for k in sorted(own)[:KEEP_MAX]}
    try:
        if not revoked and not own:
            if os.path.exists(CFG_prp_keep_json):
                os.remove(CFG_prp_keep_json)
            return True
        text = json.dumps({'v': 1, 'revoked': revoked, 'own': own})
        write_file_atomic(CFG_prp_keep_json, lambda file: file.write(text), binary=False, mode=SECRET_FILE_MODE)
        return True
    except Exception as ex:     # noqa: BLE001 - the PRP change itself is saved; this file only guards a downgrade
        logger.warning(f"User-DB: {CFG_prp_keep_json} not written ({type(ex).__name__})")
        return False


def save_soon(user_db):
    """ user_db.save_data_soon() of a real UserDB; stand-ins without it (tests, fakes) save at once as before """
    if callable(getattr(type(user_db), 'save_data_soon', None)):
        user_db.save_data_soon()
    else:
        user_db.save_data()


def _dumps_yielding(snapshot: dict, step: int = 500) -> str:
    """ The same text as json.dumps(snapshot) (default separators), dumped in parts of step entries with a pause
        between them, so other threads are not stopped for the whole dump (bug hunt 12 000 entries). """
    keys = list(snapshot)
    parts = []
    for i in range(0, len(keys), step):
        text = json.dumps({k: snapshot[k] for k in keys[i:i + step]})
        if len(text) > 2:
            parts.append(text[1:-1])
        time.sleep(0)
    return '{' + ', '.join(parts) + '}'


def _entry_snapshot(ent) -> dict:
    """ save_data: what cfg_fnc.convert_obj_to_dict gives (attributes without '__', not callable, sorted), only
    the values that differ from the class default (B19, 2.4 MB -> a fraction; SNAPSHOT_KEEP always), without
    dir() per entry (most of the lock time at 5 000 entries, KOORDINATION>USERDB-30); lists and dicts one level
    deeper are copied, so json.dumps can run outside the lock (writers replace or append to them: routes, meta,
    rights; update() puts new meta lists). """
    cls = type(ent)
    names = _CLASS_NAMES.get(cls)
    if names is None:
        names = _CLASS_NAMES[cls] = frozenset(n for n in dir(cls) if '__' not in n)
    out = {}
    for name in sorted(names.union(n for n in ent.__dict__ if '__' not in n)):
        value = getattr(ent, name)
        if callable(value):
            continue
        if name not in SNAPSHOT_KEEP and _is_class_default(cls, name, value):
            continue        # B19 (N10/F3): the load gives the class default back (Client() first)
        out[name] = dict(value) if isinstance(value, dict) else list(value) if isinstance(value, list) else value
    return out


# B19: always written, even with the class default - the load reads their presence: 'meta' (missing: an entry
# of the v1 file, repaired), prp_pw_sha256 (missing: from before N169, prp_secret.legacy_keys); the call fields
# keep a hand-read file readable; access and block flags: a class default of another version never changes a
# stored access silently; the times: an older version without them would stamp "now" (U2). A secret at its
# default (None/'': none set or revoked) is left out - nothing of it is on disk either way.
SNAPSHOT_KEEP = frozenset(('meta', 'prp_pw_sha256', 'call_str', 'Call', 'SSID', 'last_conn', 'last_edit',
                           'rights', 'blocked', 'telnet_access', 'gui_role', 'web_state', 'mail_access',
                           'udb_private', 'prp_auto_login', 'sys_pw_autologin',
                           # login method switches (SECURITY>USERDB-65 SOLL): a later default must never change
                           # the login method of a stored station silently
                           'sys_pw_type', 'bbs_pw_type', 'sys_pw_legacy_popt', 'prp_handshake_always',
                           'prp_cli_esc_always'))
_NO_DEFAULT = object()


def _is_class_default(cls, name: str, value) -> bool:
    """ value is the class default of name: same type and equal (False is not 0, 0 is not 0.0); names without a
    class default (set in __init__ only) never """
    default = getattr(cls, name, _NO_DEFAULT)
    if default is _NO_DEFAULT or callable(default):
        return False
    return type(value) is type(default) and value == default


def _locked(method):
    """ U5: runs the method under UserDB._lock. Port threads, the core tasker, PRP and the GUI
    add, delete and iterate entries at the same time; without the lock save_data() could fail with
    'dictionary changed size during iteration'. """
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        with self._lock:
            return method(self, *args, **kwargs)
    return wrapper


class UserDB:
    def __init__(self):
        # print("User-DB Init")
        self._lock = threading.RLock()          # self.db: add/delete/iterate (U5)
        self._save_lock = threading.Lock()      # one write at a time, newest snapshot last
        # save_data_soon (bug hunt 12 000 entries): writes from a background thread, requests merged
        self._soon_lock = threading.Lock()
        self._soon_pending = False
        self._soon_running = False
        self._soon_atexit = False
        self.save_soon_delay = SAVE_SOON_DELAY  # seconds, at most SAVE_SOON_MAX
        self._logTag = "User-DB: "
        self._missing_profiles = set()          # PRIO 62: profile ids already warned about
        self._hold_new = {}                     # call -> [count, ts]: no new entry (Telnet guests, SECURITY SOLL-1)
        self._hold_lock = threading.Lock()
        self._hold_clock = time.time
        logger.info("User-DB: Init")
        self.not_public_vars = [    # TODO public Vars or new CLI CMD / CLI-Tab
            'not_public_vars',
            'call_str',
            'is_new',
            'pac_len',
            'max_pac',
            'CText',
            'routes',
            'software_str',
            # !!!!!!!!!!!!!!!!!!!!!!!
            'sys_pw',
            'sys_pw_parm',
            'sys_pw_autologin',
            'sys_pw_legacy_popt',
            'sys_pw_type',
            'bbs_pw',
            'bbs_pw_type',
            'sys_profile',
            'sys_profile_seen',
            'game_invite',
            'comp_peer',
            'meta',
            'rev',
            'rights',
            'auth_password',
            'prp_pw_sha256',            # PRP login hash (DEV-Rechte N169): as secret as the password
            'ftp_code_secret',          # P145 F3: FTP one-time code secret
            'ftp_code_set',
            'prp_pw_len_ok',            # K-4: says something about the PRP password, stays local too
            'blocked',
            'telnet_access',
            'telnet_pw_hash',
            'telnet_pw_set',
            'gui_role',
            'gui_pw_hash',
            'gui_pw_set',
            'web_state',
            'web_pw_hash',
            'web_pw_set',
            'mail_access',
            'mail_pw',
            'mail_pw_set',
            'ab_member',
            'ab_fav',
            'ab_note',
            # !!!!!!!!!!!!!!!!!!!!!!!

            'boxopt_sidestop',
            'cli_sidestop',
            'Language',
            'Encoding',
            'encoding_src',
            'QRG1',
            'QRG2',
            'QRG3',
            'QRG4',
            'QRG5',
            'box_user_cfg',
            'bbs_newUser',
            'last_conn',

        ]
        self.db = {}
        self._save_blocked = False      # True: the user DB file could not be read, never overwrite it
        self._revoked_lock = threading.Lock()   # R68: CFG_prp_keep_json (read, change, write)
        db_load = self._load_db_file()

        default_client = Client()
        # default_client.is_new = False
        default_client.call_str = 'ALL'
        default_client.call = 'ALL'
        default_client.SSID = 0
        default_client.name = 'Beacon'
        default_client.typ = 'BEACON'
        self.db = {
            'ALL': default_client
        }
        broken = [k for k, v in db_load.items() if v is None or isinstance(v, (str, bytes, list, tuple, int, float))]
        if broken:
            # a damaged file: such an entry has no data, it would become an entry called NOCALL
            logger.warning(f"User-DB: {len(broken)} broken entr{'y' if len(broken) == 1 else 'ies'} dropped on load: "
                           f"{', '.join(str(k) for k in broken[:20])}{' ...' if len(broken) > 20 else ''}")
        for k in list(db_load.keys()):
            if k in broken:
                continue
            client_obj = Client()
            if type(db_load[k]) is dict:
                self.db[k] = set_obj_att_fm_dict(new_obj=client_obj, input_obj=db_load[k])
            else:
                self.db[k] = set_obj_att(new_obj=client_obj, input_obj=db_load[k])

            # "Repair old Data" TODO . CLEANUP
            if k != self.db[k].Call:
                if type(self.db[k].call_str) is str:
                    call_tup = call_tuple_fm_call_str(self.db[k].call_str)
                    self.db[k].Call = str(call_tup[0])
                    self.db[k].SSID = int(call_tup[1])
                else:
                    self.db[k].call_str = str(k)
                    self.db[k].Call = str(k)
                    self.db[k].SSID = 0
        ########################
        # Convert fm old USer-DB
        for k, db_entry in self.db.items():
            if type(db_entry.last_edit) != str:
                db_entry.last_edit = conv_time_DE_str(db_entry.last_edit)
            #if type(db_entry.last_conn) == str:
            #    db_entry.last_conn = str_to_datetime(db_entry.last_conn)
        self._rev = 0
        self.removed = 0                # entries deleted (del_entry) since the start
        from_v1 = any(isinstance(v, dict) and 'meta' not in v for v in db_load.values())
        if from_v1:
            self._repair_never_connected()
        self._migrate_meta(from_v1)
        self._apply_rights_task()
        from UserDB.prp_secret import legacy_keys
        self._migrate_prp_secrets(legacy_keys(db_load))
        self.prp_keep_sync()            # R68 (DEV-PRP F1): own PRP passwords of entries saved before this file
        logger.info("User-DB: Init complete")

    def _migrate_prp_secrets(self, legacy=None):
        """ N169 (doc/protokolle/prp.md 3.2a, DEV-Rechte): once - the PRP secret of an entry from before N169 is
        H(auth_password); auth_password stays as the SYS password. legacy: the keys whose loaded entry has no
        prp_pw_sha256 key at all (from before N169); only those - an entry saved since N169 keeps its null
        (removed PRP password, or SYS set alone) over every restart (KOORDINATION>RECHTE-49). Saved at once, so a later SYS change never
        moves the PRP secret. Log lines with the calls and an audit line per call if the engine runs already;
        never a password or hash. No copy with clear text. """
        if not legacy:
            return
        if self._save_blocked:
            # SECURITY>RECHTE-32 KANN 1: no PRP login this session (fail closed) - say why
            logger.warning("User-DB: N169 migration skipped: user DB not saved (blocked), no PRP login until it is")
            return
        from UserDB.prp_secret import base_of, migrate, restore_own
        broken = []
        revoked, own = load_prp_keep(broken)
        kept_off = sorted(k for k in legacy if base_of(k) in revoked and k in self.db)
        with self._lock:
            restored, stale = restore_own(self.db, legacy, own)
            done = migrate(self.db, only=legacy, revoked=revoked)
        if restored:
            # R68 (DEV-PRP F1): an older PoPT in between dropped the own PRP password, the SYS password is unchanged
            logger.warning(f"User-DB: N169 migration again (an older PoPT in between?): the own PRP password of "
                           f"{len(restored)} entr{'y' if len(restored) == 1 else 'ies'} restored: "
                           f"{', '.join(restored[:50])}{' ...' if len(restored) > 50 else ''}")
        if stale:
            logger.warning(f"User-DB: N169 migration again: the SYS password of {', '.join(stale[:50])}"
                           f"{' ...' if len(stale) > 50 else ''} was changed by an older PoPT - its own PRP password "
                           f"is gone, PRP uses the SYS password again (set an own one with --for prp)")
        if stale:
            _notice_prp_from_sys(stale, own_lost=True)
        if broken and done:
            # without the file nobody can tell an entry an older PoPT wrote from one of before N169
            _notice_prp_from_sys([k for k in done if base_of(k) == k], own_lost=False)
        if restored and not done:
            self.save_data()
        if kept_off:
            # R68 (SECURITY>KOORDINATION-405 KANN): an older PoPT in between dropped prp_pw_sha256 - the PRP
            # password removed since N169 stays removed, it never comes back from the SYS password
            logger.warning(f"User-DB: N169 migration again (an older PoPT in between?): the PRP password of "
                           f"{len(kept_off)} entr{'y' if len(kept_off) == 1 else 'ies'} was removed before and is not "
                           f"taken over from the SYS password: {', '.join(kept_off[:50])}"
                           f"{' ...' if len(kept_off) > 50 else ''}")
        if not done:
            return
        logger.info(f"User-DB: N169 PRP secret stored as hash for {len(done)} entr"
                       f"{'y' if len(done) == 1 else 'ies'}, the SYS password stays")
        logger.info(f"User-DB: N169 migrated: {', '.join(done[:50])}{' ...' if len(done) > 50 else ''}")
        if getattr(self, '_from_backup', False):
            # SECURITY>RECHTE-33 KANN: a backup from before N169 - a PRP password removed since then is back
            logger.info("User-DB: N169 migration from the backup file: a PRP password removed after that backup "
                        "is set again (as the SYS password) - please check in the rights tab")
        self.save_data()
        try:
            from core.security import get_security
            for key in done:
                get_security().audit('rights', 'prp_pw_migrated', call=key, by='upgrade')
        except Exception as ex:     # noqa: BLE001 - no audit engine yet (start): the log line above stays
            logger.info(f"User-DB: N169 audit lines not written ({type(ex).__name__})")

    def _repair_never_connected(self):
        """ Upgrade from a v1 file (2.127.11 and older): their save wrote 'now' into last_conn of every entry
            that never connected (U2), so a heard-only station showed the last save as its last connect. Both are
            set together on a connect (ax25Connection), so Connects 0 with a last_conn means never connected. """
        fixed = 0
        for key, ent in self.db.items():
            connects = getattr(ent, 'Connects', 0)
            if key != 'ALL' and isinstance(ent.last_conn, str) and isinstance(connects, int) \
                    and not isinstance(connects, bool) and connects == 0:
                ent.last_conn = None
                fixed += 1
        if fixed:
            logger.info(f"User-DB: last connect of {fixed} never connected entries cleared (old save, U2)")

    def _apply_rights_task(self):
        """ N54 (DEV-Rechte R2a): once after the config migration step 4 - known stations keep their rights.
        The file as it was before is kept as UserDB.json.pre_n54 - written once: a second run (task set again,
        e.g. by an older config copied back) must not replace the copy of the original with an N54 state. """
        from cfg.cfg_migrate import N54_USERDB_TASK
        from UserDB.rights_freeze import apply_n54_task
        glb = _cfg().global_rights
        task = glb.get(N54_USERDB_TASK) if isinstance(glb, dict) else None
        if not task or self._save_blocked:
            return
        backup = CFG_user_db_json + '.pre_n54'
        if os.path.isfile(CFG_user_db_json) and not os.path.exists(backup):
            try:
                shutil.copy2(CFG_user_db_json, backup)
                secure_file_mode(backup)
            except OSError as ex:
                logger.error(f"User-DB: N54 rights: no copy of the user DB, not changed: {ex}")
                return
        with self._lock:
            report = apply_n54_task(self.db, task)
        logger.warning(f"User-DB: N54 rights (task {task}): "
                       + '; '.join(f"{kind} {len(calls)}" for kind, calls in report.items()))
        for kind, calls in report.items():
            if calls:
                logger.info(f"User-DB: N54 rights {kind}: {', '.join(calls)}")
        self.save_data()
        self._write_rights_report(task, report)
        self._rights_notice(task, glb.get('default_level', ''))
        new_glb = dict(glb)
        new_glb.pop(N54_USERDB_TASK, None)
        _cfg().set_global_rights(new_glb)
        _cfg().request_save()         # background writer, created on the first call (R28 S1, USERDB>CONFIG-1)

    def age_wx(self, seen, days: int, now: float = None, own_bases=frozenset()) -> int:
        """ B18 (audit N10/F2): remove pure APRS-WX entries not seen for days (UserDB/wx_age). seen: {CALL:
        last_seen} of the network inventory, None without it (nothing ages). The first removal ever keeps the
        file as it was before as UserDB.json.pre_b18 (written once, mode 600) and logs a WARNING with the number;
        no copy, no removal. Returns the number removed. """
        from UserDB import wx_age
        days = wx_age.age_days(days)
        if seen is None or not days or self._save_blocked:
            return 0
        now = time.time() if now is None else now
        with self._lock:
            keys = wx_age.stale_wx(self.db, Client, seen, days, now, frozenset(own_bases))
        if not keys:
            return 0
        backup = CFG_user_db_json + '.pre_b18'
        first = not os.path.exists(backup)
        if first and os.path.isfile(CFG_user_db_json):
            try:
                shutil.copy2(CFG_user_db_json, backup)
                secure_file_mode(backup)
            except OSError as ex:
                logger.error(f"User-DB: WX aging: no copy of the user DB, nothing removed: {ex}")
                return 0
        removed = 0
        with self._lock:
            for key in keys:
                ent = self.db.get(key)
                if ent is not None and wx_age.is_pure_wx(ent, Client, frozenset(own_bases)) and self.del_entry(key):
                    removed += 1
        if not removed:
            return 0
        if first:
            logger.warning(f"User-DB: WX aging, first cleanup: {removed} APRS-WX entries without own data, "
                           f"not seen for {days} days, removed (copy before: {backup})")
        else:
            logger.info(f"User-DB: WX aging: {removed} APRS-WX entries not seen for {days} days removed")
        try:
            from core.security import get_security
            get_security().audit('userdb', 'wx_aged', count=removed, days=days, first=first)
        except Exception as ex:     # no audit (tests, early start): the log line above stays
            logger.debug(f"User-DB: WX aging not audited: {type(ex).__name__}")
        save_soon(self)
        return removed

    @staticmethod
    def _rights_notice(task: dict, new_default: str):
        """ U-3 (Lücken-Audit R42 Teil 6, KOORDINATION>RECHTE-22): the N54 rights change after the upgrade as a
        notice in the monitor, not only in the log (DEV-Rechte). U-1: a closed node (old default 'guest') says
        that it stays closed. Never breaks the load. """
        try:
            from cfg import cfg_notices
            old_default = str(task.get('old_default_level', '') or '?')
            report = os.path.join(CFG_data_path, 'rights_n54_report.txt')
            cfg_notices.add('rights_note_n54_upgrade', old_default, new_default or '?', report)
            if old_default == 'guest' and new_default == 'minimal':
                cfg_notices.add('rights_note_n54_closed')
        except Exception as ex:
            logger.warning(f"User-DB: N54 rights notice not shown: {ex!r}")

    @staticmethod
    def _write_rights_report(task: dict, report: dict):
        """ N54 / R2a-1: data/rights_n54_report.txt - which calls the rights pass changed (local file only). """
        titles = dict(
            frozen='Old default level written explicitly (known stations keep their rights)',
            to_minimal="Set to 'guest' by the sysop -> level 'minimal' (old guest commands)",
            prp_to_admin="PRP password, level basic/extended -> level 'admin' (keeps PRP admin, R2a-1; please check)",
            prp_dropped="PRP password, other level or custom rights -> unchanged, PRP admin ends (R-M1)",
        )
        lines = [f"PoPT rights migration N54 - {conv_time_DE_str()}", f"task: {task}", '']
        for kind, calls in report.items():
            lines.append(f"{titles.get(kind, kind)}: {len(calls)}")
            lines.extend(f"  {call}" for call in calls)
            lines.append('')
        try:
            write_file_atomic(os.path.join(CFG_data_path, 'rights_n54_report.txt'),
                              lambda f: f.write('\n'.join(lines)), binary=False)
        except Exception as ex:
            logger.error(f"User-DB: N54 rights report not written: {ex}")

    ##########################################
    # Load (report U1/U13): a broken UserDB.json must never lead to an empty DB that the next
    # autosave writes over the only copy of the data.
    def _load_db_file(self) -> dict:
        logger.info(f"User-DB: loading UserDB fm {CFG_user_db_json}")
        secure_userdb_files()
        remove_stale_temp_files()
        self._from_backup = False       # N169 (SECURITY>RECHTE-33 KANN): the migration says so for a backup
        try:
            with open(CFG_user_db_json, 'rb') as inp:
                raw = inp.read()
        except FileNotFoundError:
            return self._load_old_pickle()
        except OSError as ex:
            # exists but cannot be read: start empty and do not save over it
            self._save_blocked = True
            logger.error(f"User-DB: Can't read {CFG_user_db_json} ({ex}). "
                         f"Starting with an empty User-DB, saving is disabled until the next start.")
            return {}
        if not raw.strip():
            # an empty file (e.g. written over after an empty start) must not cost the backup
            backup = self._read_backup()
            if backup:
                logger.warning(f"User-DB: {CFG_user_db_json} is empty. "
                               f"Loaded the backup {CFG_user_db_json_bak} of the last good start instead.")
                self._from_backup = True
                return backup
            logger.info(f"User-DB: {CFG_user_db_json} is empty, starting with an empty User-DB")
            return {}
        data = self._parse_json(raw)
        if data is not None:
            if data or not self._read_backup():
                # an empty DB never replaces a backup that still holds entries
                self._write_backup(raw)
            return data
        # broken file: keep a copy of it, then try the backup of the last good start
        kept = self._keep_broken_file()
        if not kept:
            self._save_blocked = True
        backup = self._read_backup()
        if backup is not None:
            logger.warning(f"User-DB: {CFG_user_db_json} is broken (copy: {kept or 'none'}). "
                           f"Loaded the backup {CFG_user_db_json_bak} of the last good start instead.")
            self._from_backup = True
            return backup
        logger.error(f"User-DB: {CFG_user_db_json} is broken (copy: {kept or 'none'}) and no usable backup "
                     f"exists. Starting with an empty User-DB.")
        return {}

    @staticmethod
    def _parse_json(raw: bytes):
        """ dict, or None if the content is not a valid user DB """
        try:
            data = json.loads(raw)
        except (ValueError, UnicodeDecodeError):     # JSONDecodeError is a ValueError
            return None
        if not isinstance(data, dict):
            return None
        return data

    @staticmethod
    def _write_backup(raw: bytes):
        """ Copy of the file as loaded at this start (= last known good state). """
        try:
            write_file_atomic(CFG_user_db_json_bak, lambda file: file.write(raw), binary=True,
                              mode=SECRET_FILE_MODE)
        except Exception as ex:
            logger.warning(f"User-DB: Can't write backup {CFG_user_db_json_bak}: {ex}")

    @staticmethod
    def _read_backup():
        try:
            with open(CFG_user_db_json_bak, 'rb') as inp:
                return UserDB._parse_json(inp.read())
        except OSError:
            return None

    @staticmethod
    def _keep_broken_file() -> str:
        """ Copies the broken file to <name>.corrupt-<time> (never overwrites). '' on failure. """
        target = f"{CFG_user_db_json}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}"
        n = 1
        while os.path.exists(target):
            target = f"{CFG_user_db_json}.corrupt-{time.strftime('%Y%m%d-%H%M%S')}-{n}"
            n += 1
        try:
            shutil.copy2(CFG_user_db_json, target)
            secure_file_mode(target)
        except OSError as ex:
            logger.error(f"User-DB: Can't copy the broken {CFG_user_db_json} to {target}: {ex}")
            return ''
        return target

    @staticmethod
    def _load_old_pickle() -> dict:
        """ Old format (UserDB.popt), only read if there is no UserDB.json. """
        try:
            with open(CFG_user_db, 'rb') as inp:
                data = pickle.load(inp)
        except FileNotFoundError:
            logger.info(f"User-DB: {CFG_user_db_json} not found. Creating new User-DB")
            return {}
        except ImportError:
            logger.error(
                f"User-DB: Falsche Version der DB Datei. Bitte {CFG_user_db} umbenennen (z. B. in "
                f"{CFG_user_db}.alt, nicht löschen) und PoPT neu starten!")
            raise
        except Exception as ex:
            logger.error(f"User-DB: Error while loading the old format {CFG_user_db}: {ex}")
            return {}
        logger.warning(f"User-DB: {CFG_user_db_json} not found, loaded the old format {CFG_user_db}")
        if not isinstance(data, dict):
            logger.error(f"User-DB: {CFG_user_db} has no usable content")
            return {}
        return data

    def _keep_lock(self):
        lock = getattr(self, '_revoked_lock', None)
        if lock is None:
            lock = self._revoked_lock = threading.Lock()
        return lock

    def note_prp_revoked(self, base: str, revoked: bool) -> bool:
        """ R68: base's PRP password removed (revoked=True): never migrated back from the SYS password; False:
        taken off that list (a PRP password set again). In CFG_prp_keep_json. False if the file was not written """
        if getattr(self, '_save_blocked', False):
            return False
        with self._keep_lock():
            calls, own = load_prp_keep()
            new_calls = (calls | {base}) if revoked else (calls - {base})
            new_own = {k: v for k, v in own.items() if k != base} if revoked else own
            if new_calls == calls and new_own == own:
                return True
            return store_prp_keep(new_calls, new_own)

    def prp_keep_sync(self, bases=None) -> bool:
        """ R68 (DEV-PRP F1): CFG_prp_keep_json follows the entries - an own PRP password (not the SYS one) of a
        base call is kept with H(SYS) of now; one equal to the SYS password, or a PRP password set again, leaves
        the lists. bases: these base calls (after a password change), None: every entry (at load). """
        if getattr(self, '_save_blocked', False):
            return False
        from UserDB.prp_secret import keep_record
        with self._keep_lock():
            calls, own = load_prp_keep()
            new_calls, new_own = set(calls), dict(own)
            keys = list(self.db) if bases is None else [b for b in bases if b in self.db]
            for key in keys:
                if '-' in str(key):
                    continue
                entry = self.db.get(key)
                rec = keep_record(entry)
                if rec is not None:
                    new_own[key] = rec
                    new_calls.discard(key)
                else:
                    new_own.pop(key, None)
                    if getattr(entry, 'prp_pw_sha256', None):
                        new_calls.discard(key)
            if new_calls == calls and new_own == own:
                return True
            return store_prp_keep(new_calls, new_own)

    @_locked
    def get_entry(self, call_str: str, add_new=True, with_ssid=False):
        """ The entry of call_str (or of its base call). add_new: creates one if there is none. For a held call
            (hold_new) without an entry add_new gives a volatile entry instead (see _volatile_entry): never in
            self.db, never saved. None when there is no entry (never False, ax25Connection checks for None). """
        if not hasattr(call_str, 'upper'):
            call_str = str(call_str)

        call_str = validate_aprs_call(call_str.upper())
        if not call_str:
            return None

        if call_str in self.db.keys():
            return self.db[call_str]
        elif with_ssid and add_new:
            return self._volatile_entry(call_str) if self._is_held(call_str) else (self._new_entry(call_str) or None)

        call_tup = call_tuple_fm_call_str(call_str)
        if call_tup[0] in self.db.keys():
            return self.db[call_tup[0]]

        if add_new:
            return self._volatile_entry(call_str) if self._is_held(call_str) else (self._new_entry(call_str) or None)

        return None

    ##########################################
    # Härte-Review R40 SOLL-1 (DEV-Security, DEV-Telnet): a Telnet guest login must not create a lasting entry
    # for every invented call. While a call is held get_entry() creates nothing; existing entries stay as they are.
    def hold_new(self, call_str: str) -> bool:
        """ Counts one hold for call_str (two guest sessions with the same call each hold once). False when the
            call is invalid or HOLD_NEW_MAX calls are already held: then the caller refuses the guest (fail closed). """
        call = validate_aprs_call(str(call_str).upper()) if call_str else ''
        if not call or not validate_ax25Call(call):     # nothing to hold: such a call never gets an entry
            return False
        with self._hold_lock:
            self._expire_holds()
            hold = self._hold_new.get(call)
            if hold is None:
                if len(self._hold_new) >= HOLD_NEW_MAX:
                    return False
                hold = self._hold_new[call] = [0, 0.0]
            hold[0] += 1
            hold[1] = self._hold_clock()
            return True

    def release_new(self, call_str: str):
        """ Takes back one hold_new(); at 0 the call is free again. Unknown calls are ignored. """
        call = validate_aprs_call(str(call_str).upper()) if call_str else ''
        with self._hold_lock:
            hold = self._hold_new.get(call)
            if hold is None:
                return
            hold[0] -= 1
            if hold[0] <= 0:
                del self._hold_new[call]

    def _is_held(self, call: str) -> bool:
        """ Held: the call itself or its base call (a hold on MD1ABC also covers MD1ABC-1, SECURITY>USERDB-11). """
        with self._hold_lock:
            self._expire_holds()
            return call in self._hold_new or call.split('-', 1)[0] in self._hold_new

    def _expire_holds(self):
        """ Safety net (a missing release after a crash): holds older than HOLD_NEW_TTL fall away. Lock held. """
        limit = self._hold_clock() - HOLD_NEW_TTL
        old = [c for c, (_n, ts) in self._hold_new.items() if ts < limit]
        for call in old:
            del self._hold_new[call]
        if old:
            log_throttled(logger, logging.WARNING, ('userdb_hold_expired',),
                          f"User-DB: {len(old)} hold(s) for new entries expired without release")

    @staticmethod
    def _build_client(call_str: str):
        """ A fresh entry with default values only (no rights, no password type), or None for a beacon or
            invalid call. Not stored anywhere. """
        if call_str in MH_BEACON_FILTER or not validate_ax25Call(call_str):
            return None
        call_tup = call_tuple_fm_call_str(call_str)
        ent = Client()
        ent.call_str = str(call_str)
        ent.Call = str(call_tup[0])
        ent.SSID = int(call_tup[1])
        # U3: the class default was computed once at import (= program start for every entry)
        ent.last_edit = conv_time_DE_str()
        return ent

    @_locked
    def _new_entry(self, call_str):
        call_str = call_str.upper()
        if call_str in self.db.keys():
            return self.db[call_str]
        ent = self._build_client(call_str)
        if ent is None:
            return False
        # U13: one line per heard station (thousands with APRS-IS) is DEBUG (LOG_LEITFADEN)
        logger.debug(f"User-DB: new entry {call_str}")
        self.db[call_str] = ent
        return ent

    def _volatile_entry(self, call_str: str):
        """ SECURITY>USERDB-13 / TELNET>USERDB-2: a held call (Telnet guest) without an entry gets a new object
            with default values for every get_entry(add_new=True), so every caller (CLI, connection) works as
            before. It is never put into self.db, so never saved, exported or sent by PRP, and changing it later
            (language, name) does not reach the DB. No cache: two guests with the same call get separate objects.
            Marked ent.volatile = True. """
        ent = self._build_client(call_str.upper())
        if ent is not None:
            ent.volatile = True
        return ent

    @_locked
    def del_entry(self, call_str: str):
        if call_str in self.db.keys():
            del self.db[call_str]
            self.removed += 1           # R75 (SECURITY>USERDB-43): the facade's kept page order is old now
            return True
        return False

    def set_typ(self, call_str: str, typ: str, add_new=True, overwrite=False, source: str = 'A'):
        """ Learned station type (APRS, MH digis; source A by default). overwrite only within the rank rule:
            a type the sysop set (M) or the station gave itself (U) stays. """
        ent = self.get_entry(call_str, add_new)
        if not ent:
            return
        if overwrite or not ent.TYP:
            self.update(ent.call_str, {'typ': typ}, source)

    def get_typ(self, call_str: str):
        ent = self.get_entry(call_str, False)
        if not ent:
            return ''
        return ent.TYP

    def set_distance(self, entry_call: str):
        own_loc = _cfg().get_guiCFG_locator()
        if not own_loc:
            return False
        ent = self.get_entry(entry_call, False)
        if not ent:
            return False
        if not ent.LOC:
            ent.Distance = -1
            return False
        ent.LOC = clean_locator(ent.LOC)
        ent.Distance = locator_distance(own_loc, ent.LOC)
        return True

    def set_distance_for_all(self):
        for k in list(self.db.keys()):
            self.set_distance(k)

    @_locked
    def get_keys_by_typ(self, typ='SYSOP'):
        ret = []
        for k in list(self.db.keys()):
            if self.db[k].TYP == typ:
                ret.append(k)
        return ret

    @_locked
    def get_keys_by_sysop(self, sysop: str):
        ret = {
            'NODE': [],
            'BBS': [],
        }
        for k in self.db.keys():
            if sysop == self.db[k].Sysop_Call:
                if self.db[k].TYP in ret.keys():
                    ret[self.db[k].TYP].append(k)
                else:
                    ret[self.db[k].TYP] = [k]
        return ret

    @_locked
    def update_var_fm_dbentry(self, fm_key: str, to_key: str):
        if fm_key not in self.db.keys():
            return
        if to_key not in self.db.keys():
            return
        # new_obj = Client(to_key)
        # print(self.db[to_key])
        for att in list(dir(self.db[to_key])):
            # U16: rights, block, passwords and access data of the sysop never go to his node/BBS entries
            if '__' not in att and att not in LOCAL_ONLY_FIELDS:
                if not getattr(self.db[to_key], att) and att not in [
                    'software_str',
                    'Software',
                    'routes',
                    'Alias',
                    'TYP',
                    'NODE',
                    'BBS',
                    'Other',
                    'Sysop_Call',
                    'Connects',
                    'CText',
                    'last_edit',
                    'last_seen',
                    'Encoding',
                    'encoding_src',
                    'sys_pw',
                    'sys_pw_parm',
                    'sys_pw_type',
                    'bbs_pw',
                    'bbs_pw_type',
                    'Distance',
                ]:
                    setattr(self.db[to_key], att, getattr(self.db[fm_key], att))
                """
                else:
                    setattr(self.db[to_key], att, getattr(self.db[to_key], att))
                """
        if self.db[to_key].TYP != 'SYSOP':
            if self.db[to_key].Name and self.db[to_key].TYP:
                self.db[to_key].Name = f"{self.db[to_key].TYP}-{self.db[to_key].Name}"
            elif self.db[to_key].TYP:
                self.db[to_key].Name = f"{self.db[to_key].TYP}-{self.db[to_key].call_str}"

        # self.db[to_key] = new_obj

    @staticmethod
    def _sort_key(ent, flag_str: str):
        """ sort value of one entry for get_sort_entr(): numbers for 'dist', text 'yymmddHHMMSS' for 'last_conn'
            ('' when never connected or unreadable, so it sorts like the old '---' below every date) """
        if flag_str == 'dist':
            try:
                return float(ent.Distance)
            except (TypeError, ValueError):
                return -1.0
        if flag_str == 'last_conn':
            last = ent.last_conn
            if last is None:
                return ''
            if isinstance(last, str):
                try:
                    return datetime.strptime(last, '%d.%m.%y %H:%M:%S').strftime('%y%m%d%H%M%S')
                except ValueError:
                    return ''
            sort_str = conv_time_for_sorting(last)
            return '' if sort_str == '---' else sort_str
        attr = {'call': 'call_str', 'sysop': 'Sysop_Call', 'typ': 'TYP', 'loc': 'LOC', 'qth': 'QTH',
                'land': 'Land'}[flag_str]
        return str(getattr(ent, attr, ''))

    @_locked
    def get_sort_entr(self, flag_str: str, reverse: bool):
        """ {key: entry} ordered by flag_str (call, sysop, typ, loc, qth, dist, land, last_conn); equal values
            ordered by key. reverse False = descending (as before). Every entry is kept: the old version
            dropped entries with equal distance and saw every last_conn as '---' (stored as text). """
        # TODO Move to UserDBtreeview
        items = sorted(((self._sort_key(ent, flag_str), str(k)), k) for k, ent in self.db.items())
        if not reverse:
            items.reverse()
        return {k: self.db[k] for _sort, k in items}

    def get_qth(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return ''
        return ent.QTH or self._personal(call_str, 'QTH')

    def get_distance(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return 0
        return float(ent.Distance)

    def get_locator(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return ''
        return str(ent.LOC or self._personal(call_str, 'LOC') or '')

    def get_location(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return 0, 0, ''
        if all((ent.Lat, ent.Lon, ent.LOC)) :
            return ent.Lat, ent.Lon, ent.LOC
        if ent.LOC and not any((ent.Lat, ent.Lon)):
            ent.Lat, ent.Lon = locator_to_coordinates(ent.LOC)
            return ent.Lat, ent.Lon, ent.LOC
        if any((ent.Lat, ent.Lon)) and not ent.LOC:
            ent.LOC = coordinates_to_locator(ent.Lat, ent.Lon)
            return ent.Lat, ent.Lon, ent.LOC
        return 0, 0, ''

    def set_location_fm_locator(self, call_str: str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return False
        if not ent.LOC:
            return False
        ent.Lat, ent.Lon = locator_to_coordinates(ent.LOC)
        return True

    @_locked
    def get_AXIP(self, call_str):
        ret = self.db.get(call_str, None)
        if ret:
            return ret.AXIP
        call = call_tuple_fm_call_str(call_str)[0]
        ret = self.db.get(call, None)
        if ret:
            return ret.AXIP
        return '', 0

    @_locked
    def set_AXIP(self, call_str: str, axip: tuple, new_user=False):
        if not all((call_str, axip)):
            return False
        if not axip[0]:
            return False
        if not self.db.get(call_str, None):
            if not new_user:
                return False
            self._new_entry(call_str)
        self.db[call_str].AXIP = tuple(axip)
        return True

    @_locked
    def set_PRmail_BBS_address(self, address: str, ):
        call_str = address.split('.')[0]
        if not call_str:
            return
        ent = self.get_entry(call_str, True)
        if not ent:
            return
        # learned from forward R: lines (source R): never over a home BBS the sysop set (A3 S0)
        changes = {'home_bbs': address}
        if not ent.TYP:
            changes['typ'] = 'BBS'
        self.update(ent.call_str, changes, 'R', create=True)

    @_locked
    def set_PRmail_address(self, address: str, overwrite = False):
        if not address:
            return
        call = address.split('@')[0].split('.')[0]
        ent = self.get_entry(call, True)
        if not ent:
            return
        if self.get_PRmail(ent.call_str) and not overwrite:
            return
        # learned from the From: line (source F), within the rank rule (A3 S0)
        if ent.TYP == 'BBS':
            bbs_address = address.split('@')[-1]
            if '.' in bbs_address:
                self.update(ent.call_str, {'home_bbs': bbs_address}, 'F', create=True)
            return
        if '@' in address:
            # personal field: on the base call, made if missing (SECURITY>USERDB-1 MUSS-1)
            self.update(ent.call_str, {'home_bbs': address}, 'F', create=True)

    @_locked
    def get_all_PRmail(self):
        ret = []
        for k in list(self.db.keys()):
            if self.db[k].TYP == 'SYSOP':
                if self.db[k].PRmail:
                    ret.append(self.db[k].PRmail)
        return ret

    @_locked
    def get_PRmail(self, call: str):
        """ Home BBS of the exact entry, else of the base call (A3 S0: personal fields are kept on the base call;
            entries with SSID keep their old value). """
        return self._personal(call, 'PRmail')

    def _personal(self, call, att: str):
        """ Value of a personal field: the exact entry if it has one, else the base call entry. """
        call = str(call or '').upper()
        value = getattr(self.db.get(call, Client), att, '')
        if value or '-' not in call:
            return value
        return getattr(self.db.get(call_tuple_fm_call_str(call)[0], Client), att, '')

    ##########################################
    # Rechte
    @_locked
    def rename_right_level(self, old_level_name: str, new_level_name: str) -> list:
        """ Sets every entry with the old level to the new one; returns the changed calls (U18). """
        changed = []
        for call, db_entry in self.db.items():
            db_entry: Client
            if isinstance(db_entry.rights, str):
                if db_entry.rights == old_level_name:
                    db_entry.rights = new_level_name
                    changed.append(call)
        return sorted(changed)

    @_locked
    def clear_right_level(self, level_name: str) -> list:
        """ A deleted rights level: its entries get 'not set' (base call's rights or the default level).
        Before, they kept the name and a new level of the same name gave them its rights. -> changed calls """
        changed = []
        for call, ent in self.db.items():
            if isinstance(getattr(ent, 'rights', None), str) and ent.rights == level_name:
                ent.rights = None
                changed.append(call)
        if changed:
            logger.info(f"UserDB: rights level '{level_name}' deleted, {len(changed)} entries set to default")
        return sorted(changed)

    @_locked
    def get_calls_by_right_level(self, level_name: str) -> list:
        """ Calls whose entry has this rights level (U18: shown before a level is deleted). """
        return sorted(call for call, ent in self.db.items()
                      if isinstance(getattr(ent, 'rights', None), str) and ent.rights == level_name)

    ##########################################
    # ============================================
    # R1 / N10 F7: views for the CLI (USER <call>, UDB), Tk-free
    def _view_entries(self, call):
        """ (exact or found entry, base entry or None, shown call) for a call; (None, None, '') if unknown. """
        call = validate_aprs_call(str(call or '').strip().upper())
        if not call or call == 'ALL':
            return None, None, ''
        base_call = call_tuple_fm_call_str(call)[0]
        ent = self.db.get(call) or self.db.get(base_call)
        if ent is None or getattr(ent, 'call_str', '') == 'ALL':
            return None, None, ''
        base = self.db.get(base_call)
        return ent, base, call

    @staticmethod
    def _public_dict(call: str, ent, base) -> dict:
        info = {'call': call}
        for key, att, max_len in PUBLIC_PERSONAL_FIELDS:
            value = ''
            for src in (base, ent):         # F6: the base call first, then the entry itself
                if src is not None:
                    value = _clean_text(getattr(src, att, ''), max_len)
                    if value:
                        break
            if key == 'loc':
                value = plausible_locator(value)
            elif key == 'home_bbs':
                value = value.upper()
            if value:
                info[key] = value
        for key, att, max_len in PUBLIC_TECH_FIELDS:
            value = ''
            for src in (ent, base):         # technical data: the exact entry first
                if src is not None:
                    value = _clean_text(getattr(src, att, ''), max_len)
                    if value:
                        break
            if value:
                info[key] = value
        own_loc = plausible_locator(_cfg().get_guiCFG_locator())
        if own_loc and info.get('loc'):
            try:
                info['distance'] = round(float(locator_distance(own_loc, info['loc'])), 1)
            except (ValueError, TypeError, IndexError):
                pass
        return info

    @_locked
    def public_info(self, call: str, hide_private: bool = False):
        """ Public short info of a station for anyone (USER <call>, UDB <call>), or None if unknown.
        Only the free list F7; empty fields are left out. Never AXIP, e-mail, info, coordinates, rights,
        blocking, passwords or access data. 'distance' (km, 0.1) only with two plausible locators.
        hide_private (N206, everybody but SYS): an entry that objected (UDB PRIVAT ON) counts as unknown. """
        ent, base, call = self._view_entries(call)
        if ent is None or (hide_private and _objected(ent, base)):
            return None
        return self._public_dict(call, ent, base)

    @_locked
    def sysop_info(self, call: str):
        """ public_info plus the data only the sysop may see, or None if unknown.
        Never sys_pw, auth_password, telnet_pw_hash or other secrets. """
        ent, base, call = self._view_entries(call)
        if ent is None:
            return None
        info = self._public_dict(call, ent, base)
        info['entry'] = str(getattr(ent, 'call_str', '') or '')
        for key, att, max_len in SYSOP_FIELDS:
            value = _clean_text(getattr(ent, att, ''), max_len)
            if value:
                info[key] = value
        rights = getattr(ent, 'rights', None)
        if isinstance(rights, str) and rights:
            info['rights_level'] = _clean_text(rights, 20)
        elif isinstance(rights, dict) and rights:
            info['rights_level'] = 'custom'
        if getattr(ent, 'blocked', False):
            info['blocked'] = True
        connects = getattr(ent, 'Connects', 0)
        if isinstance(connects, int) and not isinstance(connects, bool) and connects > 0:
            info['connects'] = connects
        for key, att in (('lat', 'Lat'), ('lon', 'Lon')):
            value = getattr(ent, att, 0)
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value:
                info[key] = value
        for key, att in (('node', 'NODE'), ('bbs', 'BBS')):
            value = getattr(ent, att, [])
            if isinstance(value, list) and value:
                info[key] = [_clean_text(v, 9) for v in value if _clean_text(v, 9)]
        axip = getattr(ent, 'AXIP', None)
        if isinstance(axip, (tuple, list)) and len(axip) == 2 and axip[0]:
            info['axip'] = f"{_clean_text(axip[0], 40)}:{_clean_text(axip[1], 5)}"
        return info

    # P145 F3 (FILETRANSFER>USERDB-5/6): the FTP one-time code secret of a base call (UserDB/ftp_code)
    def ftp_code_make(self, call, by: str = '') -> bytes:
        from UserDB.ftp_code import ftp_code_make
        with self._lock:
            return ftp_code_make(self, call, by=by)

    def ftp_code_delete(self, call, by: str = '') -> None:
        from UserDB.ftp_code import ftp_code_delete
        with self._lock:
            return ftp_code_delete(self, call, by=by)

    def ftp_code_state(self, call) -> dict:
        from UserDB.ftp_code import ftp_code_state
        return ftp_code_state(self, call)

    def ftp_code_secret_of(self, base_call):
        from UserDB.ftp_code import ftp_code_secret_of
        return ftp_code_secret_of(self, base_call)

    @_locked
    def search(self, prefix: str, limit: int = 20, hide_private: bool = False):
        """ (sorted calls starting with prefix, at most limit; number of all matches). A trailing '*' is ignored.
        hide_private (N206): entries that objected (UDB PRIVAT ON, on the entry or its base call) are left out. """
        prefix = str(prefix or '').strip().upper().rstrip('*')
        calls = sorted(k for k, ent in self.db.items()
                       if k != 'ALL' and getattr(ent, 'call_str', '') != 'ALL' and str(k).startswith(prefix)
                       and not (hide_private and _objected(ent, self.db.get(str(k).split('-')[0]))))
        return calls[:max(0, int(limit))], len(calls)

    ##########################################
    # PRIO 86 E7: address book of the message center (fields ab_*, UserDB/addressbook.py)
    @_locked
    def get_addressbook_calls(self) -> list:
        """ sorted calls of the entries in the address book """
        return sorted(k for k, ent in self.db.items() if k != 'ALL' and getattr(ent, 'ab_member', False))

    @_locked
    def set_addressbook(self, call_str: str, member=None, fav=None, note=None) -> bool:
        """ Sysop change of the address book marks on the base call entry (made if missing, AX.25 calls only).
            member False takes the entry out of the address book (favourite and note go too) - the User-DB entry
            stays. None leaves a value as it is. False if call_str is no valid call. """
        base = call_tuple_fm_call_str(str(call_str or '').upper())[0] if call_str else ''
        if not base or not validate_ax25Call(base):
            return False
        ent = self.db.get(base)
        if ent is None:
            if not member:
                return False
            ent = self._new_entry(base) or self.db.get(base)
            if ent is None:
                return False
        if member is not None:
            ent.ab_member = bool(member)
            if not member:
                ent.ab_fav, ent.ab_note = False, ''
        if fav is not None and ent.ab_member:
            ent.ab_fav = bool(fav)
        if note is not None and ent.ab_member:
            ent.ab_note = _clean_text(note, AB_NOTE_MAX)
        self.save_data_soon()
        return True

    @_locked
    def get_database(self):
        return dict(self.db)

    ##########################################
    # PRIO 62 SP1: system profile of a remote station
    def get_sys_profile(self, call_str: str) -> str:
        """ Profile id the sysop chose for this station, '' = detect. """
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return ''
        value = getattr(ent, 'sys_profile', '')
        return value if valid_profile_id(value) else ''

    @_locked
    def set_sys_profile(self, call_str: str, profile_id: str) -> bool:
        """ Sysop choice (GUI); '' goes back to detection. Only for an existing entry. """
        if profile_id and not valid_profile_id(profile_id):
            return False
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return False
        ent.sys_profile = profile_id or ''
        return True

    @_locked
    def note_profile_seen(self, call_str: str, result, own_conn: bool = False) -> bool:
        """ Stores a detection (sysprofile_detect.DetectResult) for display. Never changes sys_profile,
            never creates an entry. True if the stored value changed.
            own_conn=True only from the caller that built the connection itself (not for incoming ones): then the
            detection also goes to the network inventory (T1, if it runs; SECURITY>USERDB-5 SOLL-1).
            Rule (DEV-Security): what was seen never decides login, password type or rights; only the sysop's
            choice sys_profile does (test_net_inventory_profiles.SeenNeverDecidesTest). """
        if own_conn is True and valid_profile_id(getattr(result, 'profile_id', '')):
            # T1 (R40): every detection of an own connection also goes to the network inventory (only when it
            # runs: the feed is off otherwise); catalogue values only, see core/net_inventory/profiles.py
            from core.net_inventory.profiles import FEED
            FEED.offer(call_str, result.profile_id, getattr(result, 'version', ''), time.time())
        ent = self.get_entry(call_str, add_new=False)
        if not ent or not valid_profile_id(getattr(result, 'profile_id', '')):
            return False
        seen = result.seen_text()
        if getattr(ent, 'sys_profile_seen', '') == seen:
            return False
        ent.sys_profile_seen = seen
        return True

    def resolve_profile(self, call_str: str, profiles, inp):
        """ Profile for a connection to call_str: the sysop's choice decides alone (if that profile
            exists), else detection. Returns a sysprofile_detect.DetectResult. """
        from UserDB.sysprofile_detect import DetectResult, best_known, detect
        profiles = tuple(profiles or ())
        chosen = self.get_sys_profile(call_str)
        if chosen:
            if best_known(profiles, chosen) is not None:
                return DetectResult(chosen, '', 0, ('sysop',))
            if chosen not in self._missing_profiles:
                self._missing_profiles.add(chosen)
                logger.warning(f"User-DB: system profile '{chosen}' of {call_str} not found, detecting")
        return detect(profiles, inp)

    def login_profile_id(self, call_str: str, inp=None, default: str = 'bpq') -> str:
        """ B6 (Lücken-Audit R42): id of the profile whose login forms (cli/cli_main/login_profile.login_values)
            apply to a connection to call_str. The sysop's choice decides; else detection over inp (a
            sysprofile_detect.DetectInput of this connection); nothing found (generic) -> default, the behaviour
            before the profiles (bpq). Never raises. """
        try:
            from core.sysprofile import load_profiles
            from UserDB.sysprofile_detect import GENERIC_ID, DetectInput
            res = self.resolve_profile(call_str, load_profiles(), inp if inp is not None else DetectInput())
            pid = getattr(res, 'profile_id', '')
            return pid if valid_profile_id(pid) and pid != GENERIC_ID else default
        except Exception as ex:     # a profile problem never stops a login: the old behaviour
            logger.error(f"User-DB: system profile for {call_str} not resolved: {ex!r}")
            return default

    ##########################################
    # A3 S0: model v2 - source and time per public field (UserDB/userdb_meta.py)
    def _migrate_meta(self, from_v1: bool):
        """ At load: clean stored meta, record values without meta (N2: M or I), number the entries.
            Before the first v2 save of a v1 file a copy UserDB.json.v1.bak is kept (written once). """
        if from_v1 and not self._save_blocked and os.path.isfile(CFG_user_db_json):
            backup = CFG_user_db_json + '.v1.bak'
            if not os.path.exists(backup):
                try:
                    shutil.copy2(CFG_user_db_json, backup)
                    secure_file_mode(backup)
                    logger.info(f"User-DB: model v2, copy of the old file kept as {backup}")
                except OSError as ex:
                    logger.warning(f"User-DB: model v2: no copy of the old file ({ex})")
        ts = udb_meta.now()
        with self._lock:
            revs = [r for r in (getattr(e, 'rev', 0) for e in self.db.values())
                    if isinstance(r, int) and not isinstance(r, bool)]
            self._rev = max(revs + [0])
            for key in sorted(self.db):
                ent = self.db[key]
                if key == 'ALL' or getattr(ent, 'call_str', '') == 'ALL':
                    continue
                ent.meta = {k: v for k, v in udb_meta.clean_meta(getattr(ent, 'meta', None)).items()
                            if not udb_meta.tombstone_expired(v, ts)}
                if not isinstance(getattr(ent, 'rev', 0), int) or isinstance(ent.rev, bool) or ent.rev < 0:
                    ent.rev = 0
                self._record_drift(ent, ts, migrate=True)

    def _record_drift(self, ent, ts: int, source: str = 'I', migrate: bool = False) -> list:
        """ Values changed without update() (old writers, older PoPT): record them with source
            (migrate: udb_meta.migrated_source). A value emptied that way loses its meta. Lock held. """
        seen = tuple(getattr(ent, att, '') for att, _max in udb_meta.FIELDS.values())
        if not migrate and ent.__dict__.get('_meta__seen') == seen:
            return []                   # nothing changed since the last look (cache, never saved: '__')
        changed = []
        for key, (att, _max) in udb_meta.FIELDS.items():
            value = getattr(ent, att, '')
            value = '' if value is None or (isinstance(value, str) and not value.strip()) else value
            cur = ent.meta.get(key)
            crc = udb_meta.value_crc(value)
            if cur is not None and cur[4] == crc:
                continue
            if value == '':
                if cur is not None and not migrate and source in ('M', 'U'):
                    # rule 5a: cleared here by the sysop or the station itself - the clearing travels
                    ent.meta[key] = [ts, source, '', 0, udb_meta.EMPTY_CRC]
                    changed.append(key)
                elif ent.meta.pop(key, None) is not None:
                    changed.append(key)
                continue
            src = udb_meta.migrated_source(ent, key) if migrate else source
            ent.meta[key] = [ts, src, '', 0, crc]
            changed.append(key)
        if changed:
            self._rev += 1
            ent.rev = self._rev
            if source in ('M', 'U') and not migrate and set(changed) & WP_FIELD_KEYS:
                ent.wp_rev = self._rev      # PRIO 122 S4 (GUI editor, CLI self entry)
        ent.__dict__['_meta__seen'] = seen
        return changed

    def _meta_target(self, call: str, key: str, create: bool):
        """ Entry that holds key for call: personal fields on the base call (F6), technical ones on the exact
            entry if it exists, else the base call. """
        call = str(call or '').upper().strip()
        if not validate_ax25Call(call):
            return None
        base = call_tuple_fm_call_str(call)[0]
        if key not in udb_meta.PERSONAL_KEYS and call in self.db:
            return self.db[call]
        ent = self.db.get(base)
        if ent is None and create:
            ent = self._new_entry(base) or None
        return ent

    @_locked
    def update(self, call, changes: dict, source: str, ts=None, origin: str = '', hops: int = 0, cap=None,
               create: bool = False, keep_tombstone: bool = False, own: str = '') -> list:
        """ The one write path for public fields with source (model v2). changes: {key: value} with keys of
            userdb_meta.FIELDS; '' deletes. source: rank letter, capped by cap (sync: the partner's cap).
            Returns the keys actually changed; values that do not pass the check or lose by rank are left.
            create: a missing base call entry may be made (AX.25-valid calls only).
            keep_tombstone (sync, merge.TOMB): a '' for a field that is already empty is kept as tombstone when it
            wins (userdb_meta.keeps_tombstone), so the clearing travels on; it is not counted in the result.
            own (sync): the base call of this station for the tie rule (userdb_meta.wins). """
        if source not in udb_meta.RANKS or not isinstance(changes, dict):
            return []
        src = udb_meta.capped(source, cap)
        ts = udb_meta.now() if ts is None else int(ts)
        origin = str(origin or '').upper()[:udb_meta.ORIGIN_MAX]
        own = str(own or '').upper()
        hops = hops if isinstance(hops, int) and not isinstance(hops, bool) and hops >= 0 else 0
        done = []
        for key, raw in changes.items():
            value = udb_meta.check_value(key, raw)
            if value is None:
                continue
            ent = self._meta_target(call, key, create and value != '')
            if ent is None:
                continue
            if not isinstance(getattr(ent, 'meta', None), dict) or 'meta' not in ent.__dict__:
                ent.meta = {}
            self._record_drift(ent, udb_meta.now())
            att = udb_meta.FIELDS[key][0]
            cur = ent.meta.get(key)
            if udb_meta.tombstone_expired(cur):
                ent.meta.pop(key, None)
                cur = None
            if value == '' and not getattr(ent, att, '') and keep_tombstone:
                if udb_meta.keeps_tombstone(cur, src, ts, origin):
                    ent.meta[key] = [ts, src, origin, hops, udb_meta.EMPTY_CRC]
                    self._rev += 1
                    ent.rev = self._rev
                continue
            same = value == getattr(ent, att, '')
            if same:
                # same value from a better source: only the source gets better (never for '')
                if value == '' or cur is None or udb_meta.rank(src) >= udb_meta.rank(cur[1]) \
                        or not udb_meta.wins(cur, src, ts, origin, False, own):
                    continue
            elif not udb_meta.wins(cur, src, ts, origin, value == '', own):
                continue
            setattr(ent, att, value)
            # the drift snapshot was taken before this value: drop it, else an editor clearing that brings the
            # field back to the old snapshot is never seen (note_local_edit -> [])
            ent.__dict__.pop('_meta__seen', None)
            # '': rule 5a, the clearing is kept as a tombstone (meta with empty value) and passed on
            ent.meta[key] = [ts, src, origin, hops, udb_meta.value_crc(value)]
            self._rev += 1
            ent.rev = self._rev
            if src in ('M', 'U') and key in WP_FIELD_KEYS and not (same and cur[1] in ('M', 'U')):
                # PRIO 122 S4: only a change by the user / the sysop makes a WP line; the sysop setting the value
                # the user gave already changes nothing a WP line carries (KOORDINATION>BBS-264: FBB sends only
                # what changed). A learned value the sysop takes over is new in WP: it makes a line.
                ent.wp_rev = self._rev
            if src in ('M', 'U'):           # learned values are no edit of the entry (SECURITY>USERDB-1 NIT)
                ent.last_edit = conv_time_DE_str()
            done.append(key)
        return done

    @_locked
    def note_local_edit(self, call_str: str, source: str = 'M') -> list:
        """ After a direct edit (GUI editor: 'M', CLI self entry: 'U'): the public fields that changed get
            this source. Unchanged fields keep theirs. """
        if source not in udb_meta.RANKS:
            return []
        ent = self.db.get(str(call_str or '').upper())
        if ent is None:
            return []
        if 'meta' not in ent.__dict__ or not isinstance(ent.meta, dict):
            ent.meta = {}
        return self._record_drift(ent, udb_meta.now(), source)

    @_locked
    def get_meta(self, call_str: str) -> dict:
        """ {key: {'ts', 'src', 'origin', 'hops'}} of one entry (copy), {} if unknown. """
        ent = self.db.get(str(call_str or '').upper())
        if ent is None:
            return {}
        return {k: {'ts': v[0], 'src': v[1], 'origin': v[2], 'hops': v[3]}
                for k, v in udb_meta.clean_meta(getattr(ent, 'meta', None)).items() if not udb_meta.is_tombstone(v)}

    @_locked
    def changed_since(self, rev: int) -> list:
        """ Entry keys with a public change after rev, oldest change first (delta of the sync). """
        ts = udb_meta.now()
        for key, ent in self.db.items():
            if key != 'ALL' and getattr(ent, 'call_str', '') != 'ALL' and 'meta' in ent.__dict__:
                self._record_drift(ent, ts)
        rows = [(getattr(e, 'rev', 0), k) for k, e in self.db.items()
                if k != 'ALL' and isinstance(getattr(e, 'rev', 0), int) and getattr(e, 'rev', 0) > rev]
        return [k for _r, k in sorted(rows)]

    @property
    def save_blocked(self) -> bool:
        """ L5: the user DB file could not be read at start; nothing is saved until the next start """
        return bool(self._save_blocked)

    @property
    def current_rev(self) -> int:
        return self._rev

    @_locked
    def export_changes(self, since_rev: int, limit: int) -> tuple:
        """ A3 S1 delta: ([(call, rev, {key: (value, ts, src, origin, hops)})], more, rev_to) for the entries
            changed after since_rev, oldest change first, at most limit entries; rev_to = rev of the last entry
            looked at (the receiver's next cursor). Only public fields with source (userdb_meta.FIELDS): with a
            value, or cleared (rule 5a, value '', until the tombstone expires); nothing of LOCAL_ONLY_FIELDS. """
        rows = []
        keys = self.changed_since(since_rev)[:max(int(limit), 0) + 1]
        more = len(keys) > limit
        keys = keys[:limit]
        rev_to = getattr(self.db[keys[-1]], 'rev', since_rev) if keys else since_rev
        for key in keys:
            ent = self.db.get(key)
            if ent is None or not validate_ax25Call(key):
                continue
            fields = {}
            now = udb_meta.now()
            for fkey, item in udb_meta.clean_meta(getattr(ent, 'meta', None)).items():
                value = getattr(ent, udb_meta.FIELDS[fkey][0], '')
                if isinstance(value, str) and value.strip():
                    fields[fkey] = (value, item[0], item[1], item[2], item[3])
                elif udb_meta.is_tombstone(item) and not udb_meta.tombstone_expired(item, now):
                    fields[fkey] = ('', item[0], item[1], item[2], item[3])
            rows.append((key, ent.rev, fields))
        return rows, more, rev_to

    @_locked
    def peek_field(self, call: str, key: str) -> tuple:
        """ A3 S1 preview: (value, meta item or None, entry exists) of the entry that holds key for call -
            the same entry update() would write. Changes nothing. """
        ent = self._meta_target(call, key, False)
        if ent is None:
            return '', None, False
        value = getattr(ent, udb_meta.FIELDS[key][0], '') if key in udb_meta.FIELDS else ''
        meta = udb_meta.clean_meta(getattr(ent, 'meta', None)).get(key)
        return ('' if value is None else value), meta, True

    ##########################################
    # PRIO 79: game invitations (opt-in of the user himself)
    def get_game_invite(self, call_str) -> str:
        """ 'off' | 'online' | 'pn' of the base call; 'off' for an unknown station, bad value or error. """
        try:
            ent = self.db.get(call_tuple_fm_call_str(str(call_str).upper())[0])
            value = getattr(ent, 'game_invite', 'off') if ent is not None else 'off'
        except Exception:   # fail-closed by design (PLAN-AUTOMATION>USERDB-1): any doubt means no invitations
            return 'off'
        return value if value in GAME_INVITE_LEVELS else 'off'

    @_locked
    def set_game_invite(self, call_str, level, by_owner: bool = False) -> bool:
        """ Only the user turns it on (by_owner=True: GAME OPTIN in his own session); anyone else only 'off'.
            Never creates an entry. """
        if level not in GAME_INVITE_LEVELS or (level != 'off' and by_owner is not True):
            return False
        try:
            ent = self.db.get(call_tuple_fm_call_str(str(call_str).upper())[0])
        except Exception:   # unusable call: nothing is set, the caller sees False (fail-closed)
            return False
        if ent is None:
            return False
        ent.game_invite = level
        return True

    ##########################################
    def save_data_soon(self):
        """ Save within save_soon_delay seconds (at most SAVE_SOON_MAX = 1 s) from a background thread; requests
            meanwhile are merged into one write. For single sysop changes from the GUI (rights, passwords, telnet
            access): save_data in the GUI thread held it 1.1-1.8 s per click at 12 000 entries. The end of PoPT
            saves synchronously (save_data, atexit flush_soon); errors are logged as with save_data. """
        with self._soon_lock:
            self._soon_pending = True
            if not self._soon_atexit:
                self._soon_atexit = True
                atexit.register(self.flush_soon)
            if self._soon_running:
                return
            self._soon_running = True
        threading.Thread(target=self._soon_worker, name='UserDBSaveSoon', daemon=True).start()

    def _soon_delay(self) -> float:
        try:
            return min(SAVE_SOON_MAX, max(0.0, float(self.save_soon_delay)))
        except (TypeError, ValueError):
            return SAVE_SOON_DELAY

    def _soon_worker(self):
        while True:
            time.sleep(self._soon_delay())
            with self._soon_lock:
                if not self._soon_pending:
                    self._soon_running = False
                    return
                self._soon_pending = False
            try:
                self.save_data()
            except Exception as ex:     # save_data logs its own errors; never lose the worker state
                logger.error(f"User-DB: background save failed: {ex}")

    def flush_soon(self):
        """ End of PoPT (atexit): a requested save_data_soon not written yet, or one the worker is writing right
            now, is written now. SECURITY>USERDB-20 MUSS 1: the worker clears 'pending' before it writes - the
            daemon thread would be ended in the middle of that write. save_data waits for a running write
            (_save_lock) and then writes the newest state itself. """
        with self._soon_lock:
            busy = self._soon_pending or self._soon_running
        if busy:
            self.save_data()

    def save_data(self):
        # print('Save Client DB')
        logger.info('User-DB: Save User-DB')
        soon_lock = getattr(self, '_soon_lock', None)     # absent in stand-ins built without __init__ (tests)
        if soon_lock is not None:
            with soon_lock:
                self._soon_pending = False  # this write covers every change requested so far
        if self._save_blocked:
            logger.warning(f"User-DB: not saved: {CFG_user_db_json} could not be read at start")
            return False
        try:
            with self._save_lock:
                # U5: snapshot under the lock; json.dumps and the write outside of it (KOORDINATION>USERDB-30:
                # dumps under the lock held port threads and the GUI 0.7 s at 5 000 entries, every autosave).
                # Big DBs (bug hunt 12 000 entries: readers waited 0.9 s): the snapshot is taken in batches with
                # the lock free in between, and dumped entry by entry so other threads get the GIL meanwhile
                # (the C encoder of json keeps it for a whole dump).
                with self._lock:
                    keys = list(self.db.keys())
                ts = udb_meta.now()
                snapshot = {}
                for i in range(0, len(keys), SAVE_BATCH):
                    with self._lock:
                        for k in keys[i:i + SAVE_BATCH]:
                            db_entry = self.db.get(k)
                            if db_entry is None:
                                continue            # deleted meanwhile
                            if k != 'ALL' and 'meta' in db_entry.__dict__:
                                self._record_drift(db_entry, ts)    # A3 S0: values changed by old writers
                            # U2: None = never connected; conv_time_DE_str(None) would store "now"
                            if db_entry.last_conn is not None and type(db_entry.last_conn) != str:
                                db_entry.last_conn = conv_time_DE_str(db_entry.last_conn)
                            snapshot[k] = _entry_snapshot(db_entry)
                    time.sleep(0)                   # let waiting threads in
                try:
                    data = _dumps_yielding(snapshot)
                except (RuntimeError, ValueError):
                    # a value deeper than the snapshot copies changed while dumping: once more, under the lock
                    with self._lock:
                        data = json.dumps(cleanup_obj_dict(self.db))
                # atomic: a failing dump no longer truncates the user DB file
                write_file_atomic(CFG_user_db_json, lambda savefile: savefile.write(data), binary=False,
                                  mode=SECRET_FILE_MODE)
        except FileNotFoundError as e:
            # print("ERROR SAVE ClientDB: " + str(e))
            logger.error("User-DB: Save User-DB > " + str(e))
            return False
        except Exception as e:
            logger.error(f"User-DB: Save User-DB > {e}")
            return False
        return True                         # written (callers that must know: UDB PRIVAT, Security-334 SOLL 2)


# the User-DB of the process, made at its first use (R59 USERDB-77): 'db', the 'lock' of the first build, 'building'
# (the thread making it). A dict made at import, the lock only at the first use: no state at import
_HOLD = {}


def get_user_db() -> UserDB:
    """ the User-DB of the process; the first call makes it (loads the file) - exactly once, also when threads ask at
        the same time. Asked again by the thread that is making it (from its own __init__): AttributeError, as the
        import of the half loaded module refused it before (a from-import turns it into ImportError) """
    db = _HOLD.get('db')
    if db is not None:
        return db
    me = threading.get_ident()
    if _HOLD.get('building') == me:
        raise AttributeError("UserDB.UserDBmain.USER_DB: asked while it is being made")
    with _HOLD.setdefault('lock', threading.Lock()):
        db = _HOLD.get('db')
        if db is None:
            _HOLD['building'] = me
            try:
                db = UserDB()
            finally:
                _HOLD.pop('building', None)
            _HOLD['db'] = db
    return db


def __getattr__(name: str):
    """ PEP 562: the old names, made or imported at the first use - USER_DB (get_user_db) and POPT_CFG """
    if name == 'USER_DB':
        return get_user_db()
    if name == 'POPT_CFG':
        from cfg.popt_config import POPT_CFG
        return POPT_CFG
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
# USER_DB.get_all_PRmail()
"""
class AXIPClientDB(object):

    def cli_cmd_out(self):
        out = ''
        out += '\r                       < AXIP - Clients >\r\r'
        out += '-Call-----IP:Port---------------Timeout------------------\r'
        for ke in self.clients.keys():
            out += '{:9} {:21} {:8}\r'.format(
                ke,
                self.clients[ke]['addr'][0] + ':' + str(self.clients[ke]['addr'][1]),
                round(time.time() - self.clients[ke]['lastsee'])
            )
        out += '\r'
        return out

"""
