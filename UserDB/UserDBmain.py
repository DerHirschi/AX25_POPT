"""
TODO: Cleanup/Again/Crap/Bullshit/Kurva
"""
# import datetime
import os
import pickle
import functools
import json
import re
import shutil
import threading
import time
from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG

from fnc.ax25_fnc import call_tuple_fm_call_str, validate_ax25Call, validate_aprs_call
from cfg.cfg_fnc import set_obj_att, cleanup_obj_dict, set_obj_att_fm_dict, write_file_atomic
from fnc.loc_fnc import locator_to_coordinates, locator_distance, coordinates_to_locator, clean_locator
from fnc.str_fnc import conv_time_for_sorting, conv_time_DE_str, str_to_datetime
from cfg.constant import CFG_user_db, MH_BEACON_FILTER, CFG_user_db_json, CFG_data_path

# Copy of UserDB.json as loaded at the last good start (report U1)
CFG_user_db_json_bak = CFG_user_db_json + '.bak'
# Client fields with a mutable default (module level: every class attribute is saved)
_CLIENT_MUTABLE_DEFAULTS = ('NODE', 'BBS', 'Other', 'routes', 'sys_pw_parm')

# Never copied to other entries by update_var_fm_dbentry (U16): secrets, rights, access.
# Meant for the later sync/export too (report §6.1) - not yet used there.
LOCAL_ONLY_FIELDS = frozenset((
    'rights', 'blocked', 'auth_password', 'sys_pw', 'sys_pw_parm', 'sys_pw_autologin', 'sys_pw_type',
    'bbs_pw', 'bbs_pw_type',
    'telnet_access', 'telnet_pw_hash', 'telnet_pw_set',
    'gui_role', 'gui_pw_hash', 'gui_pw_set', 'web_state', 'web_pw_hash', 'web_pw_set',
    'prp_handshake_always', 'prp_cli_esc_always', 'prp_auto_login', 'AXIP',
    'sys_profile', 'sys_profile_seen', 'game_invite',
))

# R1 / N10 F7: fields anyone may see (free list, not a block list): (key, Client attribute, max length).
# Personal fields belong to the base call (F6); the technical ones come from the exact entry.
PUBLIC_PERSONAL_FIELDS = (('name', 'Name', 20), ('qth', 'QTH', 40), ('loc', 'LOC', 8), ('zip', 'ZIP', 10),
                          ('land', 'Land', 30), ('home_bbs', 'PRmail', 40), ('http', 'HTTP', 40))
PUBLIC_TECH_FIELDS = (('typ', 'TYP', 15), ('software', 'Software', 30))
# Only for the sysop, never passwords, hashes or PRP secrets
SYSOP_FIELDS = (('email', 'Email', 40), ('info', 'Info', 200), ('sysop_call', 'Sysop_Call', 9),
                ('alias', 'Alias', 9), ('last_conn', 'last_conn', 25), ('last_edit', 'last_edit', 25),
                ('telnet_access', 'telnet_access', 10))
_LOCATOR_RE = re.compile(r'^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2}([A-X]{2})?)?)?$')


def _clean_text(value, max_len: int) -> str:
    """ Printable one-line text, '' for anything that is not plain text or number. """
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        return ''
    text = ''.join(ch if ch.isprintable() else ' ' for ch in str(value))
    return ' '.join(text.split())[:max_len]


GAME_INVITE_LEVELS = ('off', 'online', 'pn')     # PRIO 79
_PROFILE_ID_CHARS = frozenset('abcdefghijklmnopqrstuvwxyz0123456789.-')


def valid_profile_id(value) -> bool:
    """ PRIO 62: id of a system profile (file name of cfg/sysprofile/<id>.ini): a-z, 0-9, '.', '-',
        1-32 characters, starting with a letter or digit. """
    return (isinstance(value, str) and 0 < len(value) <= 32 and value[0] not in '.-'
            and all(ch in _PROFILE_ID_CHARS for ch in value))


def plausible_locator(loc) -> str:
    """ Maidenhead locator (4, 6, 8 or 10 chars) in upper case, or '' if not plausible. """
    if not isinstance(loc, str):
        return ''
    loc = loc.strip().upper()
    return loc if _LOCATOR_RE.match(loc) else ''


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
    sys_pw_parm                         = [5, 80, 'SYS']
    sys_pw_type                         = 'BAYCOM'          # login at the remote station: BAYCOM/MD5
    # BBS login of this user at our BOX (cli/cli_main/login_pw.py). Plain text: the BayCom position
    # and the MD5 challenge procedure need the password itself on both sides (OpenBCM, TNN, FBB).
    bbs_pw                              = ''
    bbs_pw_type                         = 'OFF'             # OFF/BAYCOM/MD5
    # PRIO 62 SP1: system profile of the remote software (UserDB/sysprofile_detect.py), local only.
    sys_profile                         = ''                # '' = detect, else profile id chosen by the sysop
    sys_profile_seen                    = ''                # last detection '<id> <version>' (display only)
    # PRIO 79 game lobby: invitations wanted? Only the user turns it on (GAME OPTIN), the sysop may only turn it off
    game_invite                         = 'off'             # off | online | pn (on the entry of the base call)
    rights: dict or str or None         = None              # Rechte Level / Custom Rechte
    auth_password: str or None          = None              # PW für Auth auf PoPT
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

    def __init__(self):
        # U4: mutable class defaults were shared by all entries without an own value
        # (an append on one entry changed every entry). Each instance gets its own copy.
        for name in _CLIENT_MUTABLE_DEFAULTS:
            setattr(self, name, list(getattr(Client, name)))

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
        self._logTag = "User-DB: "
        self._missing_profiles = set()          # PRIO 62: profile ids already warned about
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
            'sys_pw_type',
            'bbs_pw',
            'bbs_pw_type',
            'sys_profile',
            'sys_profile_seen',
            'game_invite',
            'rights',
            'auth_password',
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
            # !!!!!!!!!!!!!!!!!!!!!!!

            'boxopt_sidestop',
            'cli_sidestop',
            'Language',
            'Encoding',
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
        for k in list(db_load.keys()):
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
        self._apply_rights_task()
        logger.info("User-DB: Init complete")

    def _apply_rights_task(self):
        """ N54 (DEV-Rechte R2a): once after the config migration step 4 - known stations keep their rights.
        The file as it was before is kept as UserDB.json.pre_n54 - written once: a second run (task set again,
        e.g. by an older config copied back) must not replace the copy of the original with an N54 state. """
        from cfg.cfg_migrate import N54_USERDB_TASK
        from UserDB.rights_freeze import apply_n54_task
        glb = POPT_CFG.global_rights
        task = glb.get(N54_USERDB_TASK) if isinstance(glb, dict) else None
        if not task or self._save_blocked:
            return
        backup = CFG_user_db_json + '.pre_n54'
        if os.path.isfile(CFG_user_db_json) and not os.path.exists(backup):
            try:
                shutil.copy2(CFG_user_db_json, backup)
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
        new_glb = dict(glb)
        new_glb.pop(N54_USERDB_TASK, None)
        POPT_CFG.set_global_rights(new_glb)
        POPT_CFG.request_save()         # background writer, created on the first call (R28 S1, USERDB>CONFIG-1)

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
            write_file_atomic(CFG_user_db_json_bak, lambda file: file.write(raw), binary=True)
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
                f"User-DB: Falsche Version der DB Datei. Bitte {CFG_user_db} löschen und PoPT neu starten!")
            raise
        except Exception as ex:
            logger.error(f"User-DB: Error while loading the old format {CFG_user_db}: {ex}")
            return {}
        logger.warning(f"User-DB: {CFG_user_db_json} not found, loaded the old format {CFG_user_db}")
        if not isinstance(data, dict):
            logger.error(f"User-DB: {CFG_user_db} has no usable content")
            return {}
        return data

    @_locked
    def get_entry(self, call_str: str, add_new=True, with_ssid=False):
        if not hasattr(call_str, 'upper'):
            call_str = str(call_str)

        call_str = validate_aprs_call(call_str.upper())
        if not call_str:
            return None

        if call_str in self.db.keys():
            return self.db[call_str]
        elif with_ssid and add_new:
            return self._new_entry(call_str)

        call_tup = call_tuple_fm_call_str(call_str)
        if call_tup[0] in self.db.keys():
            return self.db[call_tup[0]]

        if add_new:
            # return self._new_entry(call_str)
            #return self._new_entry(call_tup[0]) # Ignore SSID
            return self._new_entry(call_str)

        return None


    @_locked
    def _new_entry(self, call_str):
        call_str = call_str.upper()
        if call_str in MH_BEACON_FILTER:
            return False
        if not validate_ax25Call(call_str):
            return False
        if call_str in self.db.keys():
            return self.db[call_str]
        call_tup = call_tuple_fm_call_str(call_str)
        # if call_tup[0] not in self.db.keys():
        # print('# User DB: New User added > ' + call_str)
        # U13: one line per heard station (thousands with APRS-IS) is DEBUG (LOG_LEITFADEN)
        logger.debug(f"User-DB: new entry {call_str}")
        self.db[call_str] = Client()
        self.db[call_str].call_str = str(call_str)
        self.db[call_str].Call = str(call_tup[0])
        self.db[call_str].SSID = int(call_tup[1])
        # U3: the class default was computed once at import (= program start for every entry)
        self.db[call_str].last_edit = conv_time_DE_str()
        return self.db[call_str]

    @_locked
    def del_entry(self, call_str: str):
        if call_str in self.db.keys():
            del self.db[call_str]
            return True
        return False

    def set_typ(self, call_str: str, typ: str, add_new=True, overwrite=False):
        ent = self.get_entry(call_str, add_new)
        if not ent:
            return
        if overwrite:
            ent.TYP = typ
        else:
            if not ent.TYP:
                ent.TYP = typ

    def get_typ(self, call_str: str):
        ent = self.get_entry(call_str, False)
        if not ent:
            return ''
        return ent.TYP

    def set_distance(self, entry_call: str):
        own_loc = POPT_CFG.get_guiCFG_locator()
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

    @_locked
    def get_sort_entr(self, flag_str: str, reverse: bool):
        # TODO Move to UserDBtreeview
        temp = {}
        self.db: {str: Client}
        for k in list(self.db.keys()):
            flag: Client = self.db[k]
            """ Update new Vars .. 
            if not hasattr(flag, 'Distance'):
                flag.Distance = 0
            """
            key: str = {
                'call': str(flag.call_str),
                'sysop': str(flag.Sysop_Call),
                'typ': str(flag.TYP),
                'loc': str(flag.LOC),
                'qth': str(flag.QTH),
                'dist': flag.Distance,
                'land': str(flag.Land),
                'last_conn': '---' if flag.last_conn is None else conv_time_for_sorting(flag.last_conn),
                # 'last_seen': conv_time_for_sorting(flag.last_seen), # TODO Get from MH
            }[flag_str]
            while key in temp.keys():
                if type(key) is not str:
                    break
                key += '1'
            temp[key] = self.db[k]

        temp_k = list(temp.keys())
        temp_k.sort()
        if not reverse:
            temp_k.reverse()
        temp_ret = {}
        for k in temp_k:
            temp_ret[k] = temp[k]
        return temp_ret

    def get_qth(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return ''
        return ent.QTH

    def get_distance(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return 0
        return float(ent.Distance)

    def get_locator(self, call_str):
        ent = self.get_entry(call_str, add_new=False)
        if not ent:
            return ''
        return str(ent.LOC)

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
        if not ent.TYP:
            ent.TYP = 'BBS'
        ent.PRmail = address

    @_locked
    def set_PRmail_address(self, address: str, overwrite = False):
        if not address:
            return
        call = address.split('@')[0].split('.')[0]
        ent = self.get_entry(call, True)
        if not ent:
            return
        if ent.PRmail and not overwrite:
            return
        if ent.TYP == 'BBS':
            bbs_address = address.split('@')[-1]
            if '.' in bbs_address:
                ent.PRmail  = bbs_address
            return
        if '@' in address:
            ent.PRmail = address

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
        return self.db.get(call, Client).PRmail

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
        own_loc = plausible_locator(POPT_CFG.get_guiCFG_locator())
        if own_loc and info.get('loc'):
            try:
                info['distance'] = round(float(locator_distance(own_loc, info['loc'])), 1)
            except (ValueError, TypeError, IndexError):
                pass
        return info

    @_locked
    def public_info(self, call: str):
        """ Public short info of a station for anyone (USER <call>, UDB <call>), or None if unknown.
        Only the free list F7; empty fields are left out. Never AXIP, e-mail, info, coordinates, rights,
        blocking, passwords or access data. 'distance' (km, 0.1) only with two plausible locators. """
        ent, base, call = self._view_entries(call)
        if ent is None:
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

    @_locked
    def search(self, prefix: str, limit: int = 20):
        """ (sorted calls starting with prefix, at most limit; number of all matches). A trailing '*' is ignored. """
        prefix = str(prefix or '').strip().upper().rstrip('*')
        calls = sorted(k for k, ent in self.db.items()
                       if k != 'ALL' and getattr(ent, 'call_str', '') != 'ALL' and str(k).startswith(prefix))
        return calls[:max(0, int(limit))], len(calls)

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
    def note_profile_seen(self, call_str: str, result) -> bool:
        """ Stores a detection (sysprofile_detect.DetectResult) for display. Never changes sys_profile,
            never creates an entry. True if the stored value changed. """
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
    def save_data(self):
        # print('Save Client DB')
        logger.info('User-DB: Save User-DB')
        if self._save_blocked:
            logger.warning(f"User-DB: not saved: {CFG_user_db_json} could not be read at start")
            return
        try:
            with self._save_lock:
                # U5: snapshot (as JSON text) under the lock, the slow write outside of it
                with self._lock:
                    for k, db_entry in self.db.items():
                        # U2: None = never connected; conv_time_DE_str(None) would store "now"
                        if db_entry.last_conn is not None and type(db_entry.last_conn) != str:
                            db_entry.last_conn = conv_time_DE_str(db_entry.last_conn)
                    data = json.dumps(cleanup_obj_dict(self.db))
                # atomic: a failing dump no longer truncates the user DB file
                write_file_atomic(CFG_user_db_json, lambda savefile: savefile.write(data), binary=False)
        except FileNotFoundError as e:
            # print("ERROR SAVE ClientDB: " + str(e))
            logger.error("User-DB: Save User-DB > " + str(e))
        except Exception as e:
            logger.error(f"User-DB: Save User-DB > {e}")


USER_DB = UserDB()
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
