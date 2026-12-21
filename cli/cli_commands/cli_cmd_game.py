"""
CLI adapter of the game system (games/).

Commands (all CLI types with the right 'GAME' or 'POKER'):
    GAME                  enter the lobby (CLI state 21), or back to the own table
    GAME L                games + tables, without entering the lobby
    GAME INV <call> <game>, GAME ACC [nr], GAME DEC [nr], GAME OPTIN [ON|PN|OFF]
    GAME <game> [AI [n]]  new table (AI = with computer player(s))
    GAME J <no>           join table      GAME W <no>  watch table
    GAME R                resume          GAME RULES <game>, GAME ?
    POKER                 shortcut: Texas Hold'em against the computer

At a table the CLI is in state 20, in the lobby in state 21: every input
line goes to the game/lobby, '//<cmd>' runs a normal CLI command. The game logic and all tables live in
games.game_manager.GAME_MANAGER (shared by all connections).
"""
import threading
import weakref

from cfg.logger_config import logger
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from games.game_manager import GAME_MANAGER
from games.registry import find_game, game_list
from games.game_base import lang_col
from games.lobby import TABLE, base_call

# live game modules of all CLIs (one per CLI): to find the CLI of a call for an online invitation
_CLIS = weakref.WeakSet()
_CLIS_LOCK = threading.Lock()


class _NoticeLink:
    """ outbox target of the GameManager: a line into another CLI through cli.offer_notice (DEV-CLI),
        sent after the manager lock is released """

    def __init__(self, cli_main, call, lang):
        self._cli = cli_main
        self.call = call
        self.lang = lang

    def send(self, text):
        fnc = getattr(self._cli, 'offer_notice', None)
        if fnc is not None and text:
            fnc(text.rstrip('\r'))

    def detached(self):
        pass


def _deliverable(cli_main) -> bool:
    """ would cli.offer_notice take a line now (or keep it for the next prompt)? Only a CLI with
        offer_notice; its own check _notice_target_ok (DEV-CLI) decides, if there is one. """
    if not callable(getattr(cli_main, 'offer_notice', None)):
        return False
    ok = getattr(cli_main, '_notice_target_ok', None)
    if not callable(ok):
        return True
    try:
        return bool(ok())
    except Exception as ex:
        logger.debug(f'Games: notice target check: {ex!r}')
        return False


def _find_cli(call):
    """ the first CLI of call (any SSID) that takes a notice now, else None """
    b = base_call(call)
    with _CLIS_LOCK:
        mods = list(_CLIS)
    for mod in mods:
        try:
            if base_call(mod.player_call) == b and _deliverable(mod.cli_main):
                return mod
        except AttributeError:
            continue
    return None


def _install_lobby_hooks(manager, cli_main):
    """ hooks of the lobby (games/ imports nothing from PoPT); once per manager """
    lobby = getattr(manager, 'lobby', None)
    if lobby is None or getattr(lobby, '_cli_hooks', False):
        return
    user_db = getattr(cli_main, 'userDB', None)
    popt = getattr(cli_main, 'popt_handler', None)

    def opt_in(call):
        fnc = getattr(user_db, 'get_game_invite', None)        # DEV-UserDB; missing -> 'off'
        return fnc(call) if callable(fnc) else 'off'

    def set_opt_in(call, level):
        fnc = getattr(user_db, 'set_game_invite', None)
        return bool(fnc(call, level, by_owner=True)) if callable(fnc) else False

    def notify_online(call, text_fnc):
        mod = _find_cli(call)
        if mod is None:
            return False
        manager._send(_NoticeLink(mod.cli_main, call, mod.player_lang), text_fnc(mod.player_lang) + '\r')
        return True

    def send_pn(call, subject, text):
        get_bbs = getattr(popt, 'get_bbs', None)
        bbs = get_bbs() if callable(get_bbs) else None
        fnc = getattr(bbs, 'queue_system_pn', None)              # DEV-BBS: local, never forwarded
        return bool(fnc(call, subject, text)) if callable(fnc) else False

    lobby.opt_in = opt_in
    lobby.set_opt_in = set_opt_in
    lobby.notify_online = notify_online
    lobby.send_pn = send_pn
    lobby._cli_hooks = True


class _CliLink:
    """ player link of one CLI connection for the GameManager """

    def __init__(self, cmd_mod):
        self._mod = cmd_mod

    @property
    def call(self):
        return self._mod.player_call

    @property
    def lang(self):
        return self._mod.player_lang

    def send(self, text):
        self._mod.game_send(text)

    def detached(self):
        self._mod.game_detached()


class CliCmdGame(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('GAME',  2, 'cmd_game',  short='Games: Poker, Chess, Checkers, Mill ...', area='game',
               subs=('RULES', 'JOIN', 'LOBBY', 'INV', 'OPTIN'), deny=('MCAST',)),
        CliCmd('POKER', 3, 'cmd_poker', short="Poker (Texas Hold'em)", area='game', deny=('MCAST',)),
    )

    STATE_ID = 20           # at a table
    LOBBY_STATE_ID = 21     # in the lobby (PRIO 79)

    HELP = (
        ('Spiele (GAME):\r'
         ' GAME                 in die Lobby (oder zurueck an den Tisch)\r'
         ' GAME L               Spiele und Tische anzeigen\r'
         ' GAME <spiel> [AI]    neuer Tisch (AI = gegen den Computer)\r'
         ' GAME J <nr>          mitspielen      GAME W <nr>  zusehen\r'
         ' GAME R               zurueck an den eigenen Tisch\r'
         ' GAME RULES <spiel>   Regeln\r'
         ' GAME INV <call> <spiel>  einladen, GAME ACC/DEC [nr] an-/ablehnen\r'
         ' GAME OPTIN [ON|PN|OFF]   Einladungen an mich (Standard OFF)\r'
         ' POKER                Texas Hold\'em gegen den Computer\r'
         'Am Tisch: ? = Hilfe, . = Brett, EXIT = verlassen, //<cmd> = CLI-Befehl\r'
         "Lobby: 'text = an alle, ? = Hilfe, EXIT = verlassen\r"),
        ('Games (GAME):\r'
         ' GAME                 enter the lobby (or back to your table)\r'
         ' GAME L               list games and tables\r'
         ' GAME <game> [AI]     new table (AI = against the computer)\r'
         ' GAME J <no>          join            GAME W <no>  watch\r'
         ' GAME R               back to your table\r'
         ' GAME RULES <game>    rules\r'
         ' GAME INV <call> <game>   invite, GAME ACC/DEC [no] accept/decline\r'
         ' GAME OPTIN [ON|PN|OFF]   invitations to me (default OFF)\r'
         ' POKER                Texas Hold\'em against the computer\r'
         'At a table: ? = help, . = board, EXIT = leave, //<cmd> = CLI command\r'
         "Lobby: 'text = to everybody, ? = help, EXIT = leave\r"),
    )

    def __init__(self, cli_main, manager=None):
        super().__init__(cli_main=cli_main)
        self._own_state_id = self.STATE_ID
        self._manager = manager or GAME_MANAGER
        self._link = _CliLink(self)
        self._mode = None           # None | 'table' | 'lobby'
        with _CLIS_LOCK:
            _CLIS.add(self)
        try:
            _install_lobby_hooks(self._manager, cli_main)
        except Exception as ex:     # the lobby works without them (opt-in 'off')
            logger.warning(f'Games: lobby hooks not set: {ex!r}')

    @property
    def _in_game(self):
        return self._mode is not None

    @_in_game.setter
    def _in_game(self, value):
        self._mode = 'table' if value else None

    @property
    def cli_main(self):
        return self._cliMain

    # ============================================================ link side
    @property
    def player_call(self):
        return self._to_call_str

    @property
    def player_lang(self):
        try:
            return int(self._cliMain.cli_lang)
        except (TypeError, ValueError, AttributeError):
            return 1

    def game_send(self, text):
        if text:
            self._cliMain.send_output(text, env_vars=False)

    def game_detached(self):
        if self._in_game:
            self._in_game = False
            if self._cliMain.state_index in (self._own_state_id, self.LOBBY_STATE_ID):
                self._cliMain.change_cli_state(1)
                self._cliMain.send_prompt()

    def _enter_game(self, mode='table'):
        self._mode = mode
        mon = self._cliMain.CliMonitor
        if getattr(mon, '_is_running', False):     # (cleanup() also clears the TX buffer)
            mon.cleanup()
        self._cliMain.AprsChat.aprs_chat_cleanup()
        self._cliMain.change_cli_state(self._own_state_id if mode == 'table' else self.LOBBY_STATE_ID)

    # ============================================================= commands
    def cmd_game(self):
        self._decode_param()
        args = [str(a).strip() for a in self._parameter if str(a).strip()]
        lang = self.player_lang
        if not args:
            if self._run(self._manager.resume):
                return ''
            return self._enter_lobby()
        sub = args[0].upper()
        if sub in ('INV', 'INVITE', 'EINLADEN'):
            self._run_lobby(self._manager.lobby.invite, args[1:])
            return ''
        if sub in ('ACC', 'ACCEPT'):
            self._run_lobby(self._manager.lobby.accept, args[1:])
            return ''
        if sub in ('DEC', 'DECLINE'):
            self._manager.lobby.decline(self._link, args[1:])
            return ''
        if sub == 'OPTIN':
            self._manager.lobby.optin(self._link, args[1:])
            return ''
        if sub in ('LOBBY', 'LO'):
            if self._run(self._manager.resume):
                return ''
            return self._enter_lobby()
        if sub in ('?', 'H', 'HELP'):
            return self._cliMain.help_page('GAME', fallback_en=False) or '\r' + self.HELP[lang_col(lang)]
        if sub in ('RULES', 'REGELN', 'R?'):
            gcls = find_game(args[1]) if len(args) > 1 else None
            if gcls is None:
                return '\r' + ' '.join(g.key for g in game_list()) + '\r'
            return '\r' + gcls.rules_text(lang) + '\r'
        if sub in ('L', 'LIST'):
            return '\r' + self._manager.lobby_text(lang)
        if sub in ('R', 'RESUME'):
            if self._run(self._manager.resume):
                return ''
            return '\r' + self._manager.lobby_text(lang)
        if sub in ('J', 'JOIN', 'W', 'WATCH'):
            try:
                tid = int(args[1])
            except (IndexError, ValueError):
                return '\r' + self.HELP[lang_col(lang)]
            if sub.startswith('J'):
                self._run(self._manager.join, tid)
            else:
                self._run(self._manager.watch, tid)
            return ''

        # new table
        ai = len(args) > 1 and args[1].upper() in ('AI', 'KI', 'BOT', 'CPU')
        ai_count = 1
        if ai and len(args) > 2:
            try:
                ai_count = int(args[2])
            except ValueError:
                ai_count = 1
        self._run(self._manager.create, sub, ai=ai, ai_count=ai_count)
        return ''

    def cmd_poker(self):
        """ old POKER command: Hold'em against the computer (or back to the table) """
        self._decode_param()
        args = [str(a).strip().upper() for a in self._parameter if str(a).strip()]
        if args and args[0] in ('?', 'H', 'HELP', 'HANDS', 'RULES'):
            return '\r' + find_game('POKER').rules_text(self.player_lang) + '\r'
        if self._run(self._manager.resume):
            return ''
        n = 1
        if args:
            try:
                n = max(1, min(5, int(args[-1])))
            except ValueError:
                n = 1
        self._run(self._manager.create, 'POKER', ai=True, ai_count=n)
        return ''

    def _enter_lobby(self):
        prev_state = self._cliMain.state_index
        self._enter_game('lobby')
        if self._manager.lobby.enter(self._link):
            self._cliMain.skip_prompt = True
            return ''
        # sits at a table after all (race): back to the table
        self._mode = None
        self._cliMain.change_cli_state(prev_state if prev_state not in (self._own_state_id,
                                                                        self.LOBBY_STATE_ID) else 1)
        if self._run(self._manager.resume):
            return ''
        return '\r' + self._manager.lobby_text(self.player_lang)

    def _run_lobby(self, fnc, args):
        """ INV/ACC from the command state: at a table afterwards, or still in the command state """
        prev_state = self._cliMain.state_index
        self._enter_game('table')
        ok = False
        try:
            ok = fnc(self._link, args) == TABLE
        finally:
            if not ok:
                self._mode = None
                if self._cliMain.state_index in (self._own_state_id, self.LOBBY_STATE_ID):
                    self._cliMain.change_cli_state(prev_state if prev_state not in (
                        self._own_state_id, self.LOBBY_STATE_ID) else 1)
        self._cliMain.skip_prompt = ok
        return ok

    def _run(self, fnc, *args, **kwargs):
        """ call a manager function with the CLI already in game mode (the manager
            sends its output itself). Back to the normal CLI if it failed. """
        prev_state = self._cliMain.state_index
        self._enter_game()
        ok = False
        try:
            ok = bool(fnc(self._link, *args, **kwargs))
        finally:
            if not ok:
                self._in_game = False
                if self._cliMain.state_index == self._own_state_id:
                    self._cliMain.change_cli_state(prev_state if prev_state != self._own_state_id else 1)
        self._cliMain.skip_prompt = ok
        return ok

    # ======================================================== CLI state 20
    def game_state(self):
        """ CLI state: input of a player at a table """
        if not self._raw_input:
            return ''
        text = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        lines = text.replace('\n', '\r').split('\r')
        for line in lines:
            line = line.strip()
            if not line:
                continue
            if line.startswith('//'):
                self._cliMain.set_input(line.encode(self._get_encoding()[0], 'ignore') + b'\r')
                ret = self._cliMain.exec_cmd()
                if ret:
                    self._cliMain.send_output(ret, env_vars=False)
                if self._cliMain.state_index != self._own_state_id:
                    return ''          # the command left the game mode (QUIT, C, CONV ...)
                continue
            self._manager.input(self._link, line)
            if not self._in_game:
                return ''
        return ''

    # ======================================================== CLI state 21
    def lobby_state(self):
        """ CLI state: input of a user in the lobby """
        if not self._raw_input:
            return ''
        text = self._raw_input.decode(self._get_encoding()[0], 'ignore')
        for line in text.replace('\n', '\r').split('\r'):
            line = line.strip()
            if not line:
                continue
            if line.startswith('//'):
                self._cliMain.set_input(line.encode(self._get_encoding()[0], 'ignore') + b'\r')
                ret = self._cliMain.exec_cmd()
                if ret:
                    self._cliMain.send_output(ret, env_vars=False)
                if self._cliMain.state_index != self.LOBBY_STATE_ID:
                    return ''          # the command left the lobby (QUIT, C, CONV, GAME ...)
                continue
            res = self._manager.lobby.input(self._link, line)
            if res == TABLE:
                self._mode = 'table'
                if self._cliMain.state_index == self.LOBBY_STATE_ID:
                    self._cliMain.change_cli_state(self._own_state_id)
                return ''
            if self._mode is None:
                return ''              # EXIT: game_detached() went back to the command state
        return ''

    # ============================================================== hooks
    def cron(self):
        self._manager.tick()

    def cleanup(self):
        """ connection gone or CLI switches away (QUIT, CONV, C ...): keep the seat for a while """
        if self._in_game:
            self._in_game = False
            self._manager.detach(self._link)
            if self._cliMain.state_index in (self._own_state_id, self.LOBBY_STATE_ID):
                self._cliMain.change_cli_state(1)
