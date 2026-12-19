"""
CLI adapter of the game system (games/).

Commands (all CLI types with the right 'GAME' or 'POKER'):
    GAME                  lobby: games + tables (or back to the own table)
    GAME <game> [AI [n]]  new table (AI = with computer player(s))
    GAME J <no>           join table      GAME W <no>  watch table
    GAME R                resume          GAME RULES <game>, GAME ?
    POKER                 shortcut: Texas Hold'em against the computer

At a table the CLI is in state 20: every input line goes to the game,
'//<cmd>' runs a normal CLI command. The game logic and all tables live in
games.game_manager.GAME_MANAGER (shared by all connections).
"""
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from games.game_manager import GAME_MANAGER
from games.registry import find_game, game_list
from games.game_base import lang_col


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
               subs=('RULES', 'JOIN'), deny=('MCAST',)),
        CliCmd('POKER', 3, 'cmd_poker', short="Poker (Texas Hold'em)", area='game', deny=('MCAST',)),
    )

    STATE_ID = 20

    HELP = (
        ('Spiele (GAME):\r'
         ' GAME                 Spiele und Tische anzeigen\r'
         ' GAME <spiel> [AI]    neuer Tisch (AI = gegen den Computer)\r'
         ' GAME J <nr>          mitspielen      GAME W <nr>  zusehen\r'
         ' GAME R               zurueck an den eigenen Tisch\r'
         ' GAME RULES <spiel>   Regeln\r'
         ' POKER                Texas Hold\'em gegen den Computer\r'
         'Am Tisch: ? = Hilfe, . = Brett, EXIT = verlassen, //<cmd> = CLI-Befehl\r'),
        ('Games (GAME):\r'
         ' GAME                 list games and tables\r'
         ' GAME <game> [AI]     new table (AI = against the computer)\r'
         ' GAME J <no>          join            GAME W <no>  watch\r'
         ' GAME R               back to your table\r'
         ' GAME RULES <game>    rules\r'
         ' POKER                Texas Hold\'em against the computer\r'
         'At a table: ? = help, . = board, EXIT = leave, //<cmd> = CLI command\r'),
    )

    def __init__(self, cli_main, manager=None):
        super().__init__(cli_main=cli_main)
        self._own_state_id = self.STATE_ID
        self._manager = manager or GAME_MANAGER
        self._link = _CliLink(self)
        self._in_game = False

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
            if self._cliMain.state_index == self._own_state_id:
                self._cliMain.change_cli_state(1)
                self._cliMain.send_prompt()

    def _enter_game(self):
        self._in_game = True
        mon = self._cliMain.CliMonitor
        if getattr(mon, '_is_running', False):     # (cleanup() also clears the TX buffer)
            mon.cleanup()
        self._cliMain.AprsChat.aprs_chat_cleanup()
        self._cliMain.change_cli_state(self._own_state_id)

    # ============================================================= commands
    def cmd_game(self):
        self._decode_param()
        args = [str(a).strip() for a in self._parameter if str(a).strip()]
        lang = self.player_lang
        if not args:
            if self._run(self._manager.resume):
                return ''
            return '\r' + self._manager.lobby_text(lang)
        sub = args[0].upper()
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

    # ============================================================== hooks
    def cron(self):
        self._manager.tick()

    def cleanup(self):
        """ connection gone or CLI switches away (QUIT, CONV, C ...): keep the seat for a while """
        if self._in_game:
            self._in_game = False
            self._manager.detach(self._link)
            if self._cliMain.state_index == self._own_state_id:
                self._cliMain.change_cli_state(1)
