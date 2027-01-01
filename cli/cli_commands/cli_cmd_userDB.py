import threading
import time
from datetime import datetime

from cfg.logger_config import logger
from cfg.constant import CLI_TYP_BOX
from cli.cli_help.registry import CliCmd
from cli.cli_units import fmt_distance
from cli.cli_modulBase import CliModulBase
from cli import cli_user_list
from cli import cli_user_collect
from cli import cli_udb_list
from cfg.constant import VER
from fnc.str_fnc import zeilenumbruch, conv_time_DE_str
from UserDB.UserDBmain import clean_user_field, plausible_locator

# fields a station sets itself that keep the whole text (blanks made single); the others store the first word
WHOLE_TEXT_FIELDS = frozenset(('QTH',))
RIGHT_UDB_GET = 'udb_get'          # function right of UDB GET (core/rights: userdb.get); ex works in no level
UDB_SEARCH_MAX = 10                # N206: wildcard searches a connection (everybody but SYS)
GUEST_NO_USERDB_TEXT = '\r # Guest: login first, the user database stays unchanged\r'


class CliCmdUserDB(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('USER',   1, 'cmd_user',           short='Users: connections (TNN), U + tables', area='node'),
        CliCmd('UDB',    3, 'cmd_udb',            short='User database: entry or search', area='user'),
        CliCmd('NAME',   1, 'cmd_set_name',       short_key='cmd_help_set_name', area='user'),
        CliCmd('QTH',    3, 'cmd_set_qth',        short_key='cmd_help_set_qth', area='user'),
        CliCmd('LOC',    3, 'cmd_set_loc',        short_key='cmd_help_set_loc', area='user'),
        CliCmd('ZIP',    3, 'cmd_set_zip',        short_key='cmd_help_set_zip', area='user'),
        CliCmd('PRMAIL', 2, 'cmd_set_pr_mail',    short_key='cmd_help_set_prmail', area='user'),
        CliCmd('EMAIL',  0, 'cmd_set_e_mail',     short_key='cmd_help_set_email', area='user'),
        CliCmd('WEB',    3, 'cmd_set_http',       short_key='cmd_help_set_http', area='user'),
        # WinSTOP remote commands (cli/cli_winstop.py): hidden, whole words only, same rights as NAME
        CliCmd('CITY',     0, 'cmd_set_qth',      short='WinSTOP: like QTH', help_key='si', area='user',
               hidden=True),
        CliCmd('LOCATOR',  0, 'cmd_set_loc',      short='WinSTOP: like LOC', help_key='si', area='user',
               hidden=True),
        CliCmd('SI',       0, 'cmd_winstop_si',   short='WinSTOP: send own name, QTH, locator', help_key='si',
               area='user', hidden=True),
        CliCmd('PERSONAL', 0, 'cmd_winstop_si',   short='WinSTOP: like SI', help_key='si', area='user',
               hidden=True),
        # private data of WinSTOP users: ignored, nothing stored, not in the command log
        CliCmd('TEL',      0, 'cmd_winstop_ignore', short='WinSTOP: ignored', help_key='si', area='user',
               hidden=True, log_args='none'),
        CliCmd('BIRTHDAY', 0, 'cmd_winstop_ignore', short='WinSTOP: ignored', help_key='si', area='user',
               hidden=True, log_args='none'),
        CliCmd('GEB',      0, 'cmd_winstop_ignore', short='WinSTOP: ignored', help_key='si', area='user',
               hidden=True, log_args='none'),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._udb_searches = 0              # N206: wildcard searches of this connection
        self._udb_jobs = []                 # UDB GET: built files waiting for the port thread (cron)
        self._udb_lock = threading.Lock()

    # ============================================
    # USER (TNN): connection list, user decision N20
    def _args(self) -> list:
        enc = self._get_encoding()
        return [p.decode(enc[0], 'ignore').strip() for p in self._parameter if p.strip()]

    def _sysop(self) -> bool:
        try:
            return bool(self._cliMain.is_sysop_login)                    # SYS only (L13)
        except Exception:
            return False

    def _head_info(self) -> dict:
        info = dict(call=self._my_call_str, version='PoPT ' + VER)
        try:
            start = self._popt_handler.get_stat_timer()
            info['uptime'] = (datetime.now() - start).total_seconds()
        except Exception:
            pass
        return info

    def cmd_user(self):
        args = self._args()
        sysop = self._sysop()
        rows = cli_user_collect.collect(self._popt_handler, own_conn=self._connection)
        lines = cli_user_list.user_list(rows, args, self._head_info(), sysop=sysop,
                                        short_only=self._cliMain.cli_name == CLI_TYP_BOX)
        sel = cli_user_list.parse_args(args)
        call = sel['call']
        if call and not any(ch in call for ch in '*?'):
            db = self._db_lines(call)
            if db:
                lines = lines[:1] + db + lines[1:]
        return '\r' + cli_user_list.to_text(lines) + '\r'

    # ============================================
    # UDB: User-DB entry (free list F7, DEV-UserDB) or search
    def _db_lines(self, call: str) -> list:
        """ USER <call> / UDB <call>: USER_DB.public_info (free list, DEV-UserDB R1, N10 F6/F7);
            a sysop gets sysop_info and one more line (never AXIP: over radio everybody reads it) """
        sysop = self._sysop()
        try:
            info = self._user_db.sysop_info(call) if sysop else self._user_db.public_info(call, hide_private=True)
        except Exception as ex:
            logger.debug(f'{self._logTag}UDB {call}: {ex}')
            return []
        if not info:
            return []
        info = self._with_net_seen(info, call, sysop)
        dist = info.get('distance')
        lines = cli_user_list.db_lines(info, fmt_distance(dist).replace(' ', '') if dist else '')
        if sysop:
            lines += cli_user_list.db_sysop_lines(info)
        return lines

    def _with_net_seen(self, info: dict, call: str, sysop: bool) -> dict:
        """ B21 (P63 round 3): 'Seen' from the network inventory (core.net_inventory.seen, the DB stays in the
            core). Over radio only "last seen" (skizze §2); the port only for the sysop. No inventory, DB or row:
            the line as before. """
        from core.net_inventory.seen import seen_summary
        try:
            store = self._popt_handler.get_database()
        except Exception as ex:         # no port handler or DB (yet)
            logger.debug(f'{self._logTag}UDB {call}: no inventory ({type(ex).__name__})')
            return info
        summary = seen_summary(store, call, sysop=sysop)
        if not summary or summary.get('last_seen') is None:
            return info
        info = dict(info)
        info['last_seen'] = summary['last_seen']
        info.pop('last_port', None)
        if sysop and summary.get('last_port') is not None:
            info['last_port'] = summary['last_port']
        return info

    def cmd_udb(self):
        args = self._args()
        if args and args[0].upper() in ('GET', 'PRIVAT'):
            return '\r # ' + self._udb_file_cmd(args[0].upper(), args[1:]) + '\r'
        if args and args[0].upper() == 'LIST':
            return self._udb_list(args[1:])
        if not args:
            return f"\r # User-DB: {len(self._user_db.db)} calls (UDB <call|prefix*>)\r"
        arg = args[0].upper()
        if arg.endswith('*') or len(arg) < 3:
            prefix = arg.rstrip('*')
            if not prefix:
                return f"\r # User-DB: {len(self._user_db.db)} calls (UDB <call|prefix*>)\r"
            sysop = self._sysop()
            if not sysop:                       # N206: at most UDB_SEARCH_MAX searches a connection, SYS free
                self._udb_searches += 1
                if self._udb_searches > UDB_SEARCH_MAX:
                    return '\r' + self._getTabStr_CLI('cli_udb_search_limit') + '\r'
            calls, total = self._user_db.search(prefix, 20, hide_private=not sysop)
            if not calls:
                return f"\r # {prefix}*: no entry\r"
            lines = [f'{prefix}*: {total} calls' + (', first 20' if total > len(calls) else '')]
            lines += zeilenumbruch(' '.join(calls)).replace('\r', '\n').split('\n')
            return '\r' + cli_user_list.to_text([ln for ln in lines if ln.strip()]) + '\r'
        lines = self._db_lines(arg)
        if not lines:
            return "\r" \
                   f"{self._getTabStr_CLI('cli_no_user_db_ent')}" \
                   "\r"
        return '\r' + cli_user_list.to_text(lines) + '\r'

    # ============================================
    # UDB LIST (R74, user wish): the calls of the user DB, SYS login only (data of third parties)
    def _udb_list(self, args) -> str:
        if not self._sysop():
            # E12.75 (R1, as E12.08 for TNLOG/SEC ...): without SYS (or SYS without the level) the answer of an
            # unknown command - 'sysop only' told that the command exists, and misled after a SYS without rights
            unknown = getattr(self._cliMain, '_unknown_cmd_text', None)
            try:
                if callable(unknown):
                    return unknown()
            except Exception as ex:         # noqa: BLE001 - the plain refusal below
                logger.warning(f'{self._logTag}UDB LIST: unknown command text failed ({type(ex).__name__})')
            return '\r' + self._getTabStr_CLI('cli_udb_list_sysop') + '\r'
        try:
            calls = list(self._user_db.db.keys())
        except Exception as ex:             # noqa: BLE001 - a list is no reason to break the CLI
            logger.warning(f'{self._logTag}UDB LIST: user DB not readable ({type(ex).__name__})')
            calls = []
        return cli_udb_list.udb_list(calls, args, self._getTabStr_CLI)

    # ============================================
    # UDB GET / UDB PRIVAT (PRIO 91 S3f, userdb_sync.md 3.3 case b; ax25/ax25_ft/ft_udb.py, DEV-FileTransfer)
    def _udb_proven_call(self) -> str:
        """ the base call of this connection if it is proven, else '' (fail closed). Not proven: a telnet guest,
            and (E12.76, handbook UDB PRIVAT 'bewiesenes Rufzeichen') a Telnet login with access 'nur Rufzeichen'
            (no password) - also behind a local link (NODE -> BBS) - unless the BBS password login passed here """
        try:
            if self._cliMain.call_unproven():
                return ''
            if getattr(self._cliMain, '_user_login_passed', False) is not True and self._telnet_without_password():
                return ''
        except Exception as ex:             # unknown: not proven
            logger.error(f"User-DB: proven call check failed: {ex!r}")
            return ''
        return str(self._to_call or '').strip().upper()

    def _telnet_without_password(self) -> bool:
        """ E12.76: the user came in over Telnet with a login mode without password ('call', 'guest'). The
            connection the user came in on (cliBOX._origin_conn follows local links; unknown origin: True) """
        from ax25.ax25_ports.telnet import telnet_auth
        origin_of = getattr(self._cliMain, '_origin_conn', None)
        conn = origin_of() if callable(origin_of) else self._connection
        if conn is None:
            return True
        mode = getattr(conn, 'telnet_login_mode', None)
        if not isinstance(mode, str) or not mode:
            return False                    # no Telnet login (radio, AXIP, local)
        return telnet_auth.normalize_access(mode) != telnet_auth.TN_ACCESS_PASSWORD

    def _udb_get_enabled(self) -> bool:
        """ the UDB GET switch (decision E8: off ex works) """
        from ax25.ax25_ft.ft_udb import udb_get_enabled
        return udb_get_enabled()

    def _udb_get_right(self, call: str) -> bool:
        """ the right udb_get through the one check of the CLI (sysop_right: fixed level of the port, remote lock,
            guest, unproven call; RECHTE>KOORDINATION-87); ex works in no level; any error: no """
        try:
            return self._cliMain.sysop_right(RIGHT_UDB_GET) is True
        except Exception as ex:
            logger.warning(f"User-DB: UDB GET rights check failed: {ex!r}")
            return False

    def _udb_privat_off_checked(self, call: str) -> str:
        """ E12.76, handbook UDB PRIVAT: OFF only after the BBS login and only if a BBS password is stored for the
            call. -> '' allowed, else the reply line. Any error: refused """
        try:
            ent = self._user_db.get_entry(str(call).split('-')[0], add_new=False)
            if not (ent is not None and getattr(ent, 'bbs_pw', '')):
                return 'UDB PRIVAT OFF needs a BBS password for your call: ask the sysop'
            if getattr(self._cliMain, '_user_login_passed', False) is not True:
                return 'Log in to the box first: a password is stored for your call'
            return ''
        except Exception as ex:
            logger.warning(f"User-DB: UDB PRIVAT login check failed: {ex!r}")
            return 'Log in to the box first: a password is stored for your call'

    def _udb_file_cmd(self, cmd: str, args) -> str:
        from ax25.ax25_ft import ft_udb
        call = self._udb_proven_call()
        if cmd == 'PRIVAT':
            if not call:
                return 'Login first: only a proven call may change its entry'
            word = args[0].upper() if args else 'ON'
            if word not in ('ON', 'OFF'):
                return 'Syntax: UDB PRIVAT [ON|OFF]'
            if word == 'ON':
                return ft_udb.set_private(self._user_db, call, True)
            refused = self._udb_privat_off_checked(call)
            if refused:
                return refused
            return ft_udb.set_private(self._user_db, call, False)
        if self._cliMain.cli_name != CLI_TYP_BOX or not self._udb_get_enabled():
            return 'UDB GET is not enabled here'
        if not call or not self._udb_get_right(call):
            return 'UDB GET: no right'
        from UserDB.sync.get_path import REFUSED, udb_get_allowed
        if not udb_get_allowed(self._connection):        # PRIO 122 S1: not over pure AX.25 / NET/ROM
            return REFUSED
        return ft_udb.fetch(self._connection, self._user_db, self._my_call_str, call, args,
                            bool(getattr(self._stat_identifier, 'didadit', False)), time.time(), self._udb_tell,
                            self._udb_deliver)

    def _udb_deliver(self, job: dict):
        """ the UDB GET worker hands over the built file (any thread): only queued, under the lock """
        with self._udb_lock:
            self._udb_jobs.append(job)

    def cron(self):
        """ from cliMain.cli_cron (the port thread of the connection): start the transfer of a built UDB GET file
            (SECURITY>KOORDINATION-340 SOLL 1: the worker never queues the transfer itself) """
        if not self._udb_jobs:
            return
        from ax25.ax25_ft import ft_udb
        with self._udb_lock:
            jobs = list(self._udb_jobs)
            self._udb_jobs.clear()
        for job in jobs:
            try:
                ft_udb.start_send(self._connection, job, self._udb_tell)
            except Exception as ex:
                from UserDB.sync import udb_file
                udb_file.GATE.end(job.get('call', ''))
                logger.warning(f"User-DB: UDB GET not started: {ex!r}")
                self._udb_tell(ft_udb.BUILD_FAILED)

    def _udb_tell(self, line: str):
        """ a line of the UDB GET worker for this user: only queued into the notice queue of the CLI (PRIO 79 C1,
            under its lock); cli_cron sends it from the port thread before the next prompt - the worker never
            writes into the TX buffer (KOORDINATION SOLL) """
        from cli.cli_main.cliMain import clean_notice
        cli = self._cliMain
        text = clean_notice(line)
        if text:
            with cli._notice_lock:
                cli._notices.append(text)

    # ============================================
    # Telnet guest (call not proven): may read, never change the user database of the claimed call
    # (matrix U3, review DEV-Security). Covers NAME/QTH/LOC/... and the lines #NAM# #QTH# #LOC#.
    def _guest_refused(self) -> str:
        if not self._parameter:
            return ''                       # only shows the stored value
        try:
            guest = self._cliMain.call_unproven()   # a passed BBS login proves the call (NIT-1)
        except Exception as ex:             # unknown: refuse, the value stays as it was
            logger.error(f"User-DB guest check failed: {ex!r}")
            guest = True
        return GUEST_NO_USERDB_TEXT if guest else ''

    # ============================================
    # NAME & STR CMD
    def cmd_set_name(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f" #\r Name: {self._user_db_ent.Name}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('Name')
            if not text:
                return self._field_unchanged('Name')
            self._user_db_ent.Name = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_name_set')}: {self._user_db_ent.Name}" \
                   "\r"

        logger.debug("User-DB: cmd_set_name without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # USERDB>CLI-16: text a station sends for its own field - printable, one line, view length
    def _field_text(self, attr: str, upper: bool = False) -> str:
        """ cleaned first parameter for a field of the station itself, '' = nothing to store. Only the first word
            is stored (handbook NAME/LOC/ZIP/EMAIL/PRMAIL/WEB, #NAM#/#LOC#; GCV-47: the blanks were removed, 'Max
            Mustermann' became 'MaxMustermann'). QTH and #QTH# keep the whole text, blanks made single (user
            decision 31.12., KOORDINATION>PRP-163: 'Bad Homburg') """
        enc = self._get_encoding()
        if attr in WHOLE_TEXT_FIELDS:      # the command line comes split at blanks, a control line in one piece
            raw = b' '.join(bytes(p) for p in self._parameter)
            text = ' '.join(raw.decode(enc[0], enc[1]).split())      # single blanks before the cut to length
            return ' '.join(clean_user_field(attr, text).split())
        words = clean_user_field(attr, self._parameter[0].decode(enc[0], enc[1])).split()
        text = words[0] if words else ''
        if upper:
            text = text.upper()
        if attr == 'LOC':
            text = plausible_locator(text)
        return text

    def _field_unchanged(self, attr: str) -> str:
        """ no usable text: nothing changes, the answer is the one without a parameter """
        value = getattr(self._user_db_ent, attr, '') if self._user_db_ent else ''
        label = {'Name': 'Name', 'QTH': 'QTH', 'LOC': 'Locator', 'ZIP': 'ZIP', 'PRmail': 'PR-Mail',
                 'Email': 'E-Mail', 'HTTP': 'WEB'}.get(attr, attr)
        return f"\r # {label}: {value}\r"

    # ============================================
    # User-DB sync (DEV-UserDB A3 S0): a field the station set itself has the source 'U'
    def _note_self_edit(self):
        note = getattr(self._user_db, 'note_local_edit', None)
        if not callable(note):
            return
        try:
            note(self._user_db_ent.call_str, 'U')
        except Exception as ex:     # never lose the stored value because of the source mark
            logger.error(f"User-DB note_local_edit failed: {ex!r}")

    # ============================================
    # WinSTOP: //SI answer, private fields ignored
    def cmd_winstop_si(self):
        return self._cliMain.winstop_si_answer()

    @staticmethod
    def cmd_winstop_ignore():
        return ''

    # ============================================
    # QTH  & STR CMD
    def cmd_set_qth(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f"\r # QTH: {self._user_db_ent.QTH}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('QTH')
            if not text:
                return self._field_unchanged('QTH')
            self._user_db_ent.QTH = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_qth_set')}: {self._user_db_ent.QTH}" \
                   "\r"

        logger.debug("User-DB: cli_qth_set without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # LOC  & STR CMD
    def cmd_set_loc(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                if self._user_db_ent.Distance:
                    return f"\r # Locator: {self._user_db_ent.LOC} > {fmt_distance(self._user_db_ent.Distance)}\r"
                return f"\r # Locator: {self._user_db_ent.LOC}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('LOC')
            if not text:
                return self._field_unchanged('LOC')
            self._user_db_ent.LOC = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            # self._connection.set_distance()
            self._user_db.set_distance(self._user_db_ent.call_str)
            if self._user_db_ent.Distance:
                return "\r" \
                       f"{self._getTabStr_CLI('cli_loc_set')}: {self._user_db_ent.LOC} > {fmt_distance(self._user_db_ent.Distance)}" \
                       "\r"
            return "\r" \
                   f"{self._getTabStr_CLI('cli_loc_set')}: {self._user_db_ent.LOC}" \
                   "\r"

        logger.debug("User-DB: cmd_set_loc without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # ZIP
    def cmd_set_zip(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f"\r # ZIP: {self._user_db_ent.ZIP}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('ZIP')
            if not text:
                return self._field_unchanged('ZIP')
            self._user_db_ent.ZIP = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_zip_set')}: {self._user_db_ent.ZIP}" \
                   "\r"

        logger.debug("User-DB: cmd_set_zip without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # PRMAIL
    def cmd_set_pr_mail(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f"\r # PR-Mail: {self._user_db_ent.PRmail}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('PRmail', upper=True)
            if not text:
                return self._field_unchanged('PRmail')
            self._user_db_ent.PRmail = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_prmail_set')}: {self._user_db_ent.PRmail}" \
                   "\r"

        logger.debug("User-DB: cmd_set_pr_mail without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # EMAIL
    def cmd_set_e_mail(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f"\r # E-Mail: {self._user_db_ent.Email}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('Email')
            if not text:
                return self._field_unchanged('Email')
            self._user_db_ent.Email = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_email_set')}: {self._user_db_ent.Email}" \
                   "\r"

        logger.debug("User-DB: cmd_set_e_mail without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

    # ============================================
    # WEB
    def cmd_set_http(self):
        refused = self._guest_refused()
        if refused:
            return refused
        if not self._parameter:
            if self._user_db_ent:
                return f"\r # WEB: {self._user_db_ent.HTTP}\r"
            return "\r # USER-DB Error !\r"
        if self._user_db_ent:
            text = self._field_text('HTTP')
            if not text:
                return self._field_unchanged('HTTP')
            self._user_db_ent.HTTP = text
            self._user_db_ent.last_edit = conv_time_DE_str()
            self._note_self_edit()
            return "\r" \
                   f"{self._getTabStr_CLI('cli_http_set')}: {self._user_db_ent.HTTP}" \
                   "\r"

        logger.debug("User-DB: cmd_set_http without an entry (a call the DB does not take)")
        return "\r # USER-DB Error !\r"

