# UserDB/rights_manager.py
import copy

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from fnc.ax25_fnc import call_tuple_fm_call_str
from cli.cli_const import CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_CONV, \
    CLI_DEF_CMD_BASIC
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_CONVERSE, CLI_TYP_MCAST
#from prp.prp_const import PRP_NACK, PRP_OPT_STATE_UPDATE  # Für NACK-Responses
PRP_NACK                = b'F'
PRP_OPT_STATE_UPDATE    = 26 # State Update > PRP Einstellungen/Zustände ändern
PRP_ADMIN_FNC           = 'prp_admin'  # PRP-Admin Funktion

CUSTOM_CLI_RIGHTS = 2      # version of the routing/IP commands merged into custom rights
# U17: levels the rights editor must not delete or rename (every fallback ends there)
PROTECTED_LEVELS = ('guest',)


GUEST_LEVEL = 'guest'


def fixed_rights_level(conn) -> str:
    """ L3: rights level bound to a connection instead of its call ('' = the call's rights).
    A telnet guest gets 'guest' (TelnetPort sets conn.fixed_rights_level); the level travels with
    the user over local links (core/routing/local_link.py) and sysop aliases. Fail-safe: a port
    that knows guests (is_guest_user) but cannot answer gives 'guest'. """
    level = getattr(conn, 'fixed_rights_level', '')
    if isinstance(level, str) and level:
        return level
    check = getattr(getattr(conn, 'own_port', None), 'is_guest_user', None)
    if not callable(check):
        return ''
    try:
        return GUEST_LEVEL if check(conn) is True else ''
    except Exception as ex:
        logger.error(f'PoPT Rights: guest check failed: {ex}')
        return GUEST_LEVEL


def _explicit_rights(entry):
    """ R17 M2: rights the sysop has set on this entry, else None (None, '' and {} = not set). """
    rights = getattr(entry, 'rights', None) if entry is not None else None
    if isinstance(rights, (str, dict)) and rights:
        return rights
    return None


def inherited_rights(user_db, call_str: str):
    """ What an entry gets without own rights: the base call's rights for an SSID entry, else the default
    level. -> (level name or 'custom', custom dict or None). Shown and compared by the rights tab. """
    base_call = _base_call_of(call_str)
    if base_call != str(call_str or '').upper():
        rights = _explicit_rights(user_db.get_entry(base_call, add_new=False))
        if isinstance(rights, dict):
            return 'custom', rights
        if rights:
            return rights, None
    return POPT_CFG.global_rights.get('default_level', 'basic'), None


def rights_to_store(chosen, shown_inherited=None):
    """ What the rights tab stores. shown_inherited: the inherited rights the tab showed for an entry without
    own rights (level name or custom dict), else None. Saved unchanged -> None ('not set', follows the base
    call / default level). R17b U-S1: any choice the sysop made is stored explicitly - also a level equal to
    the inherited one, so a later raise of the base call does not raise the SSID silently. """
    if shown_inherited is None:
        return chosen
    if isinstance(chosen, str) and isinstance(shown_inherited, str):
        return None if chosen == shown_inherited else chosen
    if isinstance(chosen, dict) and isinstance(shown_inherited, dict):
        same = all(set(chosen.get(k, [])) == set(shown_inherited.get(k, [])) for k in ('no_login', 'with_login'))
        return None if same else chosen
    return chosen


def blocked_reason(call_str: str, user_db=None, global_rights=None) -> str:
    """ Why a station is blocked: '' = not blocked, 'block_list' = global block list (the call or its base
    call), 'user_db' = blocked flag on the base call's entry or the call's own entry.
    No global PRP switch, no PRP answer - one check for PRP, telnet, BBS web and GUI login. """
    call = str(call_str or '').upper()
    if not call:
        return ''
    base_call = _base_call_of(call)
    if global_rights is None:
        global_rights = POPT_CFG.global_rights
    block_list = [str(c).upper() for c in (global_rights.get('block_list') or [])]
    if call in block_list or base_call in block_list:
        return 'block_list'
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    for key in (base_call, call):
        entry = user_db.get_entry(key, add_new=False)
        if entry and bool(getattr(entry, 'blocked', False)):
            return 'user_db'
    return ''


def is_blocked(call_str: str, user_db=None, global_rights=None) -> bool:
    """ True if the station must not get access (see blocked_reason). Defaults: USER_DB, POPT_CFG. """
    return bool(blocked_reason(call_str, user_db, global_rights))


# L20: sysop roles for the GUI / system web / later PRP-admin (DEV-Core §7.8, H6). A BBS web account
# (web_state, web_pw_hash) never gives one of them.
GUI_ROLES = ('admin', 'operator', 'viewer')
GUI_PW_MIN_LEN = 10
GUI_PW_ITERATIONS = 200000


def gui_role_of(call_str: str, user_db=None, global_rights=None) -> str:
    """ L20: the sysop role of a station, '' = none. Only gui_role of the base call's entry, only while it has
    its own secret gui_pw_hash, never for a blocked station. Not taken from web_pw_hash/web_state or rights. """
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    entry = user_db.get_entry(_base_call_of(call_str), add_new=False) if call_str else None
    if not entry:
        return ''
    role = getattr(entry, 'gui_role', '')
    if role not in GUI_ROLES or not getattr(entry, 'gui_pw_hash', None):
        return ''
    if blocked_reason(call_str, user_db, global_rights):
        return ''
    return role


def check_gui_login(call_str: str, password: str, user_db=None, global_rights=None) -> str:
    """ L20: login for a sysop role: the role if the password matches gui_pw_hash, else '' (same cost for an
    unknown call or a call without role). Never checks web_pw_hash, telnet or PRP passwords. """
    from ax25.ax25_ports.telnet.telnet_auth import verify_password, dummy_verify
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    role = gui_role_of(call_str, user_db, global_rights)
    if not role:
        dummy_verify(password)
        return ''
    entry = user_db.get_entry(_base_call_of(call_str), add_new=False)
    return role if verify_password(password, getattr(entry, 'gui_pw_hash', None)) else ''


def set_gui_access(call_str: str, role: str, password: str = None, user_db=None) -> str:
    """ L20, sysop only (local): sets gui_role and, if given, the own GUI password (hash) on the base call.
    role '' removes the role and the password. '' = ok, else an error key. """
    from ax25.ax25_ports.telnet.telnet_auth import check_password_rules, hash_password
    from fnc.str_fnc import conv_time_DE_str
    if role and role not in GUI_ROLES:
        return 'gui_err_role'
    if user_db is None:
        from UserDB.UserDBmain import USER_DB
        user_db = USER_DB
    entry = user_db.get_entry(_base_call_of(call_str), add_new=bool(role)) if call_str else None
    if not entry:
        return 'gui_err_call'
    if not role:
        entry.gui_role, entry.gui_pw_hash, entry.gui_pw_set = '', None, ''
    else:
        if password is not None:
            error = check_password_rules(password)
            if not error and len(password) < GUI_PW_MIN_LEN:
                error = 'gui_pw_short'
            if error:
                return error
            entry.gui_pw_hash = hash_password(password, GUI_PW_ITERATIONS)
            entry.gui_pw_set = conv_time_DE_str()
        entry.gui_role = role
    user_db.save_data()
    logger.info(f"PoPT Rights: GUI role of {_base_call_of(call_str)}: {role or '-'}"
                f"{' (new password)' if role and password is not None else ''}")
    return ''


def _base_call_of(call_str: str) -> str:
    return call_tuple_fm_call_str(str(call_str or ''))[0]


def level_edit_error(level: str, default_level: str, delete: bool) -> str:
    """ Why a level must not be renamed/deleted in the rights editor: string-tab key, '' = allowed. """
    if level in PROTECTED_LEVELS:
        return 'error_level_guest_protected'
    if delete and level == default_level:
        return 'error_delete_standard_level'
    return ''


def merge_routing_cmds(rights: dict) -> bool:
    """Once per custom right set (marker 'cli_rights', like routing['cli_rights'] for the
    levels): the routing display and IP commands, but only if the user has all commands of
    the old 'basic' level without login. Removing them later is respected. True = changed."""
    from cli.cli_const import CLI_DEF_CMD_ALL, CLI_ROUTING_CMDS, CLI_IP_CMDS
    if int(rights.get('cli_rights', 0) or 0) >= CUSTOM_CLI_RIGHTS:
        return False
    rights['cli_rights'] = CUSTOM_CLI_RIGHTS
    no_login = rights.get('no_login')
    if not isinstance(no_login, list):
        return True
    if 'all' not in no_login and not all(cmd in no_login for cmd in CLI_DEF_CMD_ALL
                                         if cmd not in CLI_ROUTING_CMDS + CLI_IP_CMDS):
        return True
    for cmd in CLI_ROUTING_CMDS + CLI_IP_CMDS:
        if cmd not in no_login:
            no_login.append(cmd)
    return True


class PRPRightsManager:
    """
    by Grok AI
    Zentrale Rechteverwaltung für PoPT.
    - Vordefinierte Levels (z. B. 'guest', 'basic') mit no_login/with_login-Rechten.
    - Benutzerdefinierte Levels (überschreiben in User-DB).
    - Kombiniert globale Config (POPT_CFG) mit User-DB.
    - Alle DB-Zugriffe gekapselt → später auf dict umstellbar.
    - Sendet Responses bei verbotenen Aktionen (z. B. NACK).
    - Speichert Auth-Passwort in User-DB-Rechten.
    """

    def __init__(self,
                 popt_handler,
                 prp_root=None,
                 ):
        self._prp_root = prp_root
        self._user_db  = popt_handler.userDB

        # Vordefinierte Levels (erweiterbar)
        self._predefined_levels = POPT_CFG.right_level_tab

        # L6: prp_admin is no longer written into every level (it was, guest included)
        self._drop_auto_prp_admin()

        # Globale Defaults aus POPT_CFG (erweitere dein POPT_CFG-Dict damit)
        self._global_rights     = POPT_CFG.global_rights

    def _drop_auto_prp_admin(self):
        """ L6 (DEV-Rechte, H6: admin functions only for the admin role): every start used to append
        prp_admin to with_login of ALL levels, guest included, and the config kept it. 'guest' never had it
        by default and is the fallback of every check - take the auto-grant back there. Other levels keep
        what they have (the sysop may have chosen it, the rights editor shows it). """
        guest = self._predefined_levels.get('guest') if isinstance(self._predefined_levels, dict) else None
        items = guest.get('with_login') if isinstance(guest, dict) else None
        if isinstance(items, list) and PRP_ADMIN_FNC in items:
            guest['with_login'] = [item for item in items if item != PRP_ADMIN_FNC]
            logger.info("PoPT Rights: prp_admin removed from level 'guest' (was granted automatically)")

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def is_remote_access_allowed(self, call_str: str):
        """Prüft generellen Remote-Zugriff (globale + block)"""
        if not self._global_rights.get('remote_access_allowed', True):
            logger.info(f"PoPT Rights: Global remote access disabled for {call_str}")
            #self._send_denied_response("Remote access globally disabled")
            return False

        # U8 / F6: the block list and the base call's flag also block all SSIDs (one check: blocked_reason)
        reason = blocked_reason(call_str, self._user_db, self._global_rights)
        if reason == 'block_list':
            logger.info(f"PoPT Rights: Remote blockiert (globale Blockliste): {call_str}")
            self._send_denied_response("Blocked by global blocklist")
            return False
        if reason:
            logger.info(f"PoPT Rights: Remote blockiert (User-DB): {call_str}")
            self._send_denied_response("Blocked in user database")
            return False

        return True

    def is_blocked(self, call_str: str) -> bool:
        return bool(blocked_reason(call_str, self._user_db, self._global_rights))

    def is_function_allowed(self, call_str: str, function: str):
        """Prüft eine spezifische Funktion (z. B. 'remote_monitor')"""
        if self._prp_root is None :
            return False

        # == Generell kein Remote Access
        if not self.is_remote_access_allowed(call_str):
            return False

        # == User level und Custom CMDs von UserDB holen
        # L3: a telnet guest (also behind a local link) has guest rights and no PRP login
        fixed = fixed_rights_level(getattr(self._prp_root, 'connection', None))
        if fixed:
            level, custom = fixed, None
        else:
            level, custom = self._get_user_level(call_str)
        rights = custom or self._level_rights(level)

        # == PRP Auth-Check
        is_logged_in = False if fixed else self._prp_root.prp_auth.is_authenticated(call_str)  # Auth-Check

        # == God mode (logged-in user hat Zugriff auf no_login UND with_login)
        if is_logged_in:
            if 'all' in rights.get('no_login', []) or 'all' in rights.get('with_login', []):
                return True
        else:
            if 'all' in rights.get('no_login', []):
                return True

        # == Rechte-Prüfung: eingeloggte User erben no_login + with_login
        def _check_rights(src):
            return function in src.get('no_login', []) or \
                   (is_logged_in and function in src.get('with_login', []))

        allowed = _check_rights(rights)
        if not allowed and custom:
            # Fallback: Custom-Rechte überschreiben vordefinierte nicht vollständig.
            # Wenn die Funktion im Custom-Dict fehlt, im vordefinierten Level suchen.
            predefined = self._level_rights(level)
            allowed = _check_rights(predefined)
        # L6: no automatic prp_admin for every logged-in station any more - the level has to grant it
        if not allowed:
            msg = f"Function <{function}> not allowed for your access level"
            self._send_denied_response(msg)
        return allowed

    # == CLI CMD's
    def get_allowed_cli_commands(self, call_str: str, cli_type: str, is_auth: bool, level: str = ''):
        """Filtert CLI-Commands pro User/Level/CLI-Typ.
        level: fixed rights level instead of the call's (L3: telnet guest -> 'guest'); then a PRP
        login of that call elsewhere does not count, only is_auth of this connection."""
        self._predefined_levels = POPT_CFG.right_level_tab
        fixed = bool(level)
        if fixed:
            custom = None
        else:
            level, custom = self._get_user_level(call_str)
        rights = custom or self._level_rights(level)

        # == Generell kein Remote Access
        if not self.is_remote_access_allowed(call_str):
            return []

        if self._prp_root is None or fixed:
            is_logged_in = is_auth
        else:
            is_logged_in = self._prp_root.prp_auth.is_authenticated(call_str) or is_auth

        # Custom-Rechte mit vordefiniertem Level mergen (als Ergänzung)
        if custom:
            # L22: merged into new lists - before, the level was written into the stored custom dict
            predefined = self._level_rights(level)
            merged = {}
            for k in ('no_login', 'with_login'):
                merged[k] = list(rights.get(k, []))
                for cmd in predefined.get(k, []):
                    if cmd not in merged[k]:
                        merged[k].append(cmd)
            rights = merged

        allowed = list(rights.get('no_login', []))
        if is_logged_in:
            login_rights = list(rights.get('with_login', []))
            for cmd in login_rights:
                if cmd not in allowed:
                    allowed.append(cmd)

        # CLI-Typ-spezifische Basis (aus deiner CLI-Liste)
        base_commands = self._get_base_cli_commands(cli_type)

        # Filtern: Nur erlaubte aus Base zurückgeben
        if 'all' in allowed:      # God Mode
            return base_commands  # Alle des CLI-Typs

        return [cmd for cmd in base_commands if cmd in allowed]

    def is_cli_right(self, call_str: str, right: str, is_auth: bool, level: str = '') -> bool:
        """Funktions-Recht für CLI-Befehle (z. B. CLI_RIGHT_ROUTING_SYSOP), ohne PRP:
        Level/Custom-Rechte des Users, 'all' gilt als erlaubt. level: see get_allowed_cli_commands."""
        if not self.is_remote_access_allowed(call_str):
            return False
        self._predefined_levels = POPT_CFG.right_level_tab
        if level:
            custom = None
        else:
            level, custom = self._get_user_level(call_str)
        rights = custom or self._level_rights(level)
        allowed = list(rights.get('no_login', []))
        if is_auth:
            allowed += list(rights.get('with_login', []))
        return right in allowed or 'all' in allowed

    # == Passwort-Management
    def get_auth_password(self, call_str: str):
        """Holt das gespeicherte Passwort aus User-DB (gekapselt)"""
        # U8 / F6: the login password belongs to the base call; an older one on the SSID entry still works
        base, entry = self._rights_entries(call_str)
        for src in (base, entry):
            value = getattr(src, 'auth_password', None) if src is not None else None
            if value:
                return value
        return None

    def set_auth_password(self, call_str: str, password: str):
        """Speichert das Passwort in User-DB (gekapselt)"""
        # R17: stored on the base call, where get_auth_password looks first (like set_telnet_access)
        entry = self._user_db.get_entry(self._base_call(call_str), add_new=True)
        if entry:
            setattr(entry, 'auth_password', password)  # Neues Feld
            self._user_db.save_data()  # Speichern
            logger.info(f"PoPT Rights: Passwort für {call_str} gesetzt")

    def set_prp_password(self, call_str: str, password: str) -> str:
        """ PRP login password for GUI and console tools: '' = stored, else an error text.
        Checks the rules (prp/prp_password.py, min. 8 characters). N43 f will store it hashed here. """
        from prp.prp_password import check_prp_password
        error = check_prp_password(password)
        if error:
            return error
        call_str = str(call_str).split('-')[0]
        if not self._user_db.get_entry(call_str, add_new=True):
            return f"no user DB entry for '{call_str}'"
        self.set_auth_password(call_str, password)
        return ''

    def clear_prp_password(self, call_str: str):
        """ Removes the PRP login password of call_str (base call) """
        entry = self._user_db.get_entry(str(call_str).split('-')[0], add_new=False)
        if entry and getattr(entry, 'auth_password', None):
            setattr(entry, 'auth_password', None)
            self._user_db.save_data()
            logger.info(f"PoPT Rights: PRP password of {call_str} removed")

    # == Telnet port access (passwords only as hash, see ax25/ax25_ports/telnet/telnet_auth.py)
    def get_telnet_state(self, call_str: str) -> dict:
        from ax25.ax25_ports.telnet.telnet_auth import access_state
        return access_state(self._user_db.get_entry(call_str.split('-')[0], add_new=False))

    def set_telnet_access(self, call_str: str, mode: str, password: str = None) -> str:
        """ Sysop: access mode (off/password/call), optional new password. '' = ok, else error key. """
        from ax25.ax25_ports.telnet.telnet_auth import set_access, apply_password
        from fnc.str_fnc import conv_time_DE_str
        entry = self._user_db.get_entry(call_str.split('-')[0], add_new=True)
        if not entry:
            return 'tn_err_call'
        if password:
            error = apply_password(entry, password, conv_time_DE_str())
            if error:
                return error
        set_access(entry, mode)
        self._user_db.save_data()
        logger.info(f"PoPT Rights: Telnet access for {call_str}: {mode}{' (new password)' if password else ''}")
        return ''

    def clear_telnet_password(self, call_str: str):
        from ax25.ax25_ports.telnet.telnet_auth import clear_password
        entry = self._user_db.get_entry(call_str.split('-')[0], add_new=False)
        if entry:
            clear_password(entry)
            self._user_db.save_data()
            logger.info(f"PoPT Rights: Telnet password of {call_str} removed")

    def get_sys_password(self, call_str: str):
        """ Client PW """
        """Holt das gespeicherte Passwort aus User-DB (gekapselt)"""
        return self._get_user_prop(call_str, 'sys_pw', None)

    # == PRP-Optionen
    def get_prp_handshake_always(self, call_str: str):
        """User-Override vor globaler PRP-Option."""
        user_value = self._get_user_prop(call_str, 'prp_handshake_always', None)
        if user_value is not None:
            return bool(user_value)
        return bool(POPT_CFG.prp_cfg.get('handshake_always', False))

    def get_prp_cli_esc_always(self, call_str: str):
        """User-Override vor globaler PRP-Option."""
        user_value = self._get_user_prop(call_str, 'prp_cli_esc_always', None)
        if user_value is not None:
            return bool(user_value)
        return bool(POPT_CFG.prp_cfg.get('cli_esc_always', True))

    def get_prp_auto_login(self, call_str: str):
        """PRP-Auto-Login ist ausschließlich User-spezifisch."""
        return bool(self._get_user_prop(call_str, 'prp_auto_login', False))

    def get_prp_handshake_timeout(self):
        """Handshake-Timeout in Sekunden (global, 60-3600)."""
        try:
            timeout = int(POPT_CFG.prp_cfg.get('handshake_timeout', 90))
        except (TypeError, ValueError):
            timeout = 90
        return max(60, min(timeout, 3600))

    # ===================================================================
    # Interne Helfer (gekapselt)
    # ===================================================================
    def _level_rights(self, level: str) -> dict:
        """ U17: rights of a level. A missing level falls back to 'guest'; if 'guest' is missing too
        (deleted/renamed in the editor), to no rights at all - never a KeyError for every station. """
        levels = self._predefined_levels if isinstance(self._predefined_levels, dict) else {}
        rights = levels.get(level)
        if isinstance(rights, dict):
            return rights
        guest = levels.get('guest')
        if isinstance(guest, dict):
            return guest
        warned = getattr(self, '_missing_level_warned', None)
        if warned is None:
            warned = self._missing_level_warned = set()
        if level not in warned:
            warned.add(level)
            logger.warning(f"PoPT Rights: rights level '{level}' and level 'guest' are missing - no rights")
        return {}

    @staticmethod
    def _base_call(call_str: str) -> str:
        return _base_call_of(call_str)

    def _rights_entries(self, call_str: str):
        """ U8 / F6: (entry of the base call, entry found for the call itself). Either may be None;
        without an own SSID entry both are the same object. """
        base = self._user_db.get_entry(self._base_call(call_str), add_new=False)
        entry = self._user_db.get_entry(call_str, add_new=False)
        return base or None, entry or None

    def _get_user_level(self, call_str: str):
        """Holt Level oder custom Dict aus User-DB (gekapselt).
        U8 / F6, R17 M2 variant (a): an entry with rights set by the sysop keeps them (an SSID may be
        restricted below or raised above the base call). An SSID entry without own rights gets the base
        call's - before it got the default level even when the sysop had restricted the base call."""
        base, entry = self._rights_entries(call_str)
        for src in (entry, base):
            rights = _explicit_rights(src)
            if isinstance(rights, dict):
                # L22: a copy - a check must not change the stored custom rights (the routing commands are
                # merged in for the check; the rights tab stores them with the marker when the sysop saves)
                rights = copy.deepcopy(rights)
                merge_routing_cmds(rights)
                return 'custom', rights  # Benutzerdefiniert
            if rights:
                return rights, None  # Vordefiniertes Level
        return self._global_rights.get('default_level', 'basic'), None

    def _get_user_prop(self, call_str: str, prop: str, default: any):
        """Gekapselter Zugriff auf User-DB-Props → später austauschbar"""
        entry = self._user_db.get_entry(call_str, add_new=False)
        return getattr(entry, prop, default) if entry else default

    @staticmethod
    def _get_base_cli_commands(cli_type: str):
        """Base-Commands pro CLI-Typ (aus deinen Beispielen)"""
        defaults = {
            CLI_TYP_NODE:      CLI_DEF_CMD_NODE,
            CLI_TYP_SYSOP:     CLI_DEF_CMD_SYSOP,
            CLI_TYP_BOX:       CLI_DEF_CMD_BOX,
            CLI_TYP_MCAST:     CLI_DEF_CMD_MCAST,
            CLI_TYP_CONVERSE:  CLI_DEF_CMD_CONV,
        }
        return defaults.get(cli_type, CLI_DEF_CMD_BASIC)

    def _send_denied_response(self, message: str):
        """Sendet eine NACK-Response oder Error-MSG via PRP (z. B. bei State-Update)"""
        if not self._prp_root:
            return
        # Rekursionsschutz VOR dem Log, um doppelte WARN-Einträge zu vermeiden
        if getattr(self, '_denied_recursion_guard', False):
            return
        self._denied_recursion_guard = True
        try:
            logger.warning(f"PoPT Rights: Access denied - {message}")
            # NACK senden bei State-Update
            if self._prp_root.prp_state_manager.pending_states.get(PRP_OPT_STATE_UPDATE):
                self._prp_root.prp_tx(PRP_OPT_STATE_UPDATE, tx_flag=False, data=PRP_NACK, prio=True)
            # Error-Text nur via CLI-ESC senden, wenn CLI-ESC aktiv ist
            if self._prp_root.prp_state_manager.own.get('cli_esc', False):
                error_payload = f" # Access denied: {message}\r\n".encode('utf-8')
                self._prp_root.prp_cli_esc.send_cli_data(error_payload)
        except Exception:
            pass
        finally:
            self._denied_recursion_guard = False


