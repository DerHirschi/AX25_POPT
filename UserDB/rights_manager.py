# UserDB/rights_manager.py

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


def rights_to_store(user_db, call_str: str, chosen):
    """ R17 M2: the rights tab stores 'not set' (None) when the chosen level is what the entry inherits
    anyway, so a saved default level never overrides a later change of the base call or default. """
    if isinstance(chosen, str):
        level, custom = inherited_rights(user_db, call_str)
        if custom is None and chosen == level:
            return None
    return chosen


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

        # prp_admin in alle Levels mergen (auch für bestehende Configs)
        self._ensure_prp_admin_rights()

        # Globale Defaults aus POPT_CFG (erweitere dein POPT_CFG-Dict damit)
        self._global_rights     = POPT_CFG.global_rights

    def _ensure_prp_admin_rights(self):
        """Stellt sicher dass prp_admin in with_login aller Levels vorhanden ist"""
        for level, rights in self._predefined_levels.items():
            if not isinstance(rights, dict):
                continue
            items = rights.get('with_login')
            if isinstance(items, list) and PRP_ADMIN_FNC not in items:
                items.append(PRP_ADMIN_FNC)

    # ===================================================================
    # Öffentliche API
    # ===================================================================
    def is_remote_access_allowed(self, call_str: str):
        """Prüft generellen Remote-Zugriff (globale + block)"""
        if not self._global_rights.get('remote_access_allowed', True):
            logger.info(f"PoPT Rights: Global remote access disabled for {call_str}")
            #self._send_denied_response("Remote access globally disabled")
            return False

        # U8 / F6: an entry of the block list also blocks all SSIDs of that call
        block_list = [str(c).upper() for c in self._global_rights.get('block_list', [])]
        if call_str.upper() in block_list or self._base_call(call_str) in block_list:
            logger.info(f"PoPT Rights: Remote blockiert (globale Blockliste): {call_str}")
            self._send_denied_response("Blocked by global blocklist")
            return False

        # User-spezifische Blockierung (gekapselt); U8: the base call's flag counts for every SSID
        if self._is_blocked_in_db(call_str):
            logger.info(f"PoPT Rights: Remote blockiert (User-DB): {call_str}")
            self._send_denied_response("Blocked in user database")
            return False

        return True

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
        if not allowed:
            # == Automatischer Admin-Zugriff für eingeloggte User
            if function == PRP_ADMIN_FNC and is_logged_in:
                allowed = True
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
            predefined = self._level_rights(level)
            for k in ('no_login', 'with_login'):
                if k not in rights:
                    rights[k] = []
                for cmd in predefined.get(k, []):
                    if cmd not in rights[k]:
                        rights[k].append(cmd)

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

    def _is_blocked_in_db(self, call_str: str) -> bool:
        base, entry = self._rights_entries(call_str)
        return any(bool(getattr(src, 'blocked', False)) for src in (base, entry) if src is not None)

    def _get_user_level(self, call_str: str):
        """Holt Level oder custom Dict aus User-DB (gekapselt).
        U8 / F6, R17 M2 variant (a): an entry with rights set by the sysop keeps them (an SSID may be
        restricted below or raised above the base call). An SSID entry without own rights gets the base
        call's - before it got the default level even when the sysop had restricted the base call."""
        base, entry = self._rights_entries(call_str)
        for src in (entry, base):
            rights = _explicit_rights(src)
            if isinstance(rights, dict):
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


