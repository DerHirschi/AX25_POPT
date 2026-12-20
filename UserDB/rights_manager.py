# UserDB/rights_manager.py

from cfg.logger_config import logger
from cfg.popt_config import POPT_CFG
from cli.cli_const import CLI_DEF_CMD_SYSOP, CLI_DEF_CMD_NODE, CLI_DEF_CMD_BOX, CLI_DEF_CMD_MCAST, CLI_DEF_CMD_CONV, \
    CLI_DEF_CMD_BASIC
from cfg.constant import CLI_TYP_SYSOP, CLI_TYP_NODE, CLI_TYP_BOX, CLI_TYP_CONVERSE, CLI_TYP_MCAST
#from prp.prp_const import PRP_NACK, PRP_OPT_STATE_UPDATE  # Für NACK-Responses
PRP_NACK                = b'F'
PRP_OPT_STATE_UPDATE    = 26 # State Update > PRP Einstellungen/Zustände ändern
PRP_ADMIN_FNC           = 'prp_admin'  # PRP-Admin Funktion

CUSTOM_CLI_RIGHTS = 2      # version of the routing/IP commands merged into custom rights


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

        if call_str.upper() in [c.upper() for c in self._global_rights.get('block_list', [])]:
            logger.info(f"PoPT Rights: Remote blockiert (globale Blockliste): {call_str}")
            self._send_denied_response("Blocked by global blocklist")
            return False

        # User-spezifische Blockierung (gekapselt)
        if self._get_user_prop(call_str, 'blocked', False):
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
        level, custom = self._get_user_level(call_str)
        rights = custom or self._predefined_levels.get(level, self._predefined_levels['guest'])

        # == PRP Auth-Check
        is_logged_in = self._prp_root.prp_auth.is_authenticated(call_str)  # Auth-Check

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
            predefined = self._predefined_levels.get(level, self._predefined_levels['guest'])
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
    def get_allowed_cli_commands(self, call_str: str, cli_type: str, is_auth: bool):
        """Filtert CLI-Commands pro User/Level/CLI-Typ"""
        self._predefined_levels = POPT_CFG.right_level_tab
        level, custom = self._get_user_level(call_str)
        rights = custom or self._predefined_levels.get(level, self._predefined_levels['guest'])

        # == Generell kein Remote Access
        if not self.is_remote_access_allowed(call_str):
            return []

        if self._prp_root is None:
            is_logged_in = is_auth
        else:
            is_logged_in = self._prp_root.prp_auth.is_authenticated(call_str) or is_auth

        # Custom-Rechte mit vordefiniertem Level mergen (als Ergänzung)
        if custom:
            predefined = self._predefined_levels.get(level, self._predefined_levels['guest'])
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

    def is_cli_right(self, call_str: str, right: str, is_auth: bool) -> bool:
        """Funktions-Recht für CLI-Befehle (z. B. CLI_RIGHT_ROUTING_SYSOP), ohne PRP:
        Level/Custom-Rechte des Users, 'all' gilt als erlaubt."""
        if not self.is_remote_access_allowed(call_str):
            return False
        self._predefined_levels = POPT_CFG.right_level_tab
        level, custom = self._get_user_level(call_str)
        rights = custom or self._predefined_levels.get(level, self._predefined_levels['guest'])
        allowed = list(rights.get('no_login', []))
        if is_auth:
            allowed += list(rights.get('with_login', []))
        return right in allowed or 'all' in allowed

    # == Passwort-Management
    def get_auth_password(self, call_str: str):
        """Holt das gespeicherte Passwort aus User-DB (gekapselt)"""
        return self._get_user_prop(call_str, 'auth_password', None)

    def set_auth_password(self, call_str: str, password: str):
        """Speichert das Passwort in User-DB (gekapselt)"""
        entry = self._user_db.get_entry(call_str, add_new=True)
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
    def _get_user_level(self, call_str: str):
        """Holt Level oder custom Dict aus User-DB (gekapselt)"""
        entry = self._user_db.get_entry(call_str, add_new=False)
        if entry:
            rights = getattr(entry, 'rights', None)  # Neues Feld in DB
            if isinstance(rights, dict):
                merge_routing_cmds(rights)
                return 'custom', rights  # Benutzerdefiniert
            if isinstance(rights, str):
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


