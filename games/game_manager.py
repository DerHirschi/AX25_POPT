"""
Server side of the game system: tables, seats, spectators, timeouts, resume.

One GameManager (module singleton GAME_MANAGER) is shared by all CLI
connections. All state changes happen under one lock; the messages collected
meanwhile are sent after the lock is released (no output while locked, so a
slow or broken connection can never block another player).

A player is represented by a "link" object (CLI adapter or test fake):
    link.call            str  callsign incl. SSID (identity, one table per call)
    link.lang            int  CLI language index (0 = German)
    link.send(text)      deliver text ('\r' line ends)
    link.detached()      the manager released the player (table closed/left)
"""
import threading
import time

from games.game_base import ALL, VIEW, GameError, parse_words, render
from games.lobby import Lobby, chat_text
from games.registry import find_game, game_list

WAIT  = 'wait'
RUN   = 'run'
OVER  = 'over'

TXT = {
    'lobby_games':   ('Spiele: {0}', 'Games: {0}'),
    'lobby_none':    ('Keine offenen Tische.', 'No open tables.'),
    'lobby_tables':  ('Tische:', 'Tables:'),
    'lobby_hint':    ('GAME <spiel> [AI] = neu, J <nr> = mitspielen, W <nr> = zusehen, ? = Hilfe',
                      'GAME <game> [AI] = new, J <no> = join, W <no> = watch, ? = help'),
    'st_wait':       ('wartet', 'waiting'),
    'st_run':        ('laeuft', 'running'),
    'st_over':       ('beendet', 'finished'),
    'no_game':       ('Unbekanntes Spiel: {0}', 'Unknown game: {0}'),
    'too_many_tables': ('Alle {0} Tische sind belegt, bitte spaeter.', 'All {0} tables are in use, please try later.'),
    'no_table':      ('Tisch {0} gibt es nicht.', 'There is no table {0}.'),
    'table_full':    ('Tisch {0} ist voll oder laeuft schon.', 'Table {0} is full or already running.'),
    'already':       ('Du sitzt schon an Tisch {0}. EXIT dort zuerst.', 'You are at table {0} already. EXIT there first.'),
    'created':       ('Tisch {0}: {1}. Warte auf Mitspieler ({2}-{3}). START, AI, EXIT, ?',
                      'Table {0}: {1}. Waiting for players ({2}-{3}). START, AI, EXIT, ?'),
    'joined':        ('{0} setzt sich an Tisch {1} ({2}/{3}).', '{0} joins table {1} ({2}/{3}).'),
    'watching':      ('Du siehst Tisch {0} zu ({1}). EXIT = Ende', 'Watching table {0} ({1}). EXIT = end'),
    'watcher':       ('{0} sieht zu.', '{0} is watching.'),
    'started':       ('=== {0}: {1} ===', '=== {0}: {1} ==='),
    'need_players':  ('Zu wenig Spieler ({0}/{1}).', 'Not enough players ({0}/{1}).'),
    'only_owner':    ('Nur {0} kann starten.', 'Only {0} can start.'),
    'no_ai':         ('Fuer dieses Spiel gibt es keinen Computergegner.', 'No computer player for this game.'),
    'wait_cmds':     ('Warte auf Mitspieler ({0}/{1}). START, AI, EXIT', 'Waiting for players ({0}/{1}). START, AI, EXIT'),
    'left':          ('{0} hat den Tisch verlassen.', '{0} left the table.'),
    'you_left':      ('Tisch {0} verlassen.', 'Left table {0}.'),
    'closed':        ('Tisch {0} geschlossen.', 'Table {0} closed.'),
    'lost_conn':     ('{0}: Verbindung weg, wartet {1} Min.', '{0}: link lost, waiting {1} min.'),
    'back':          ('{0} ist zurueck.', '{0} is back.'),
    'resumed':       ('Weiter an Tisch {0} ({1}).', 'Back at table {0} ({1}).'),
    'remind':        ('Erinnerung: Du bist am Zug (noch {0} Min).', 'Reminder: your move ({0} min left).'),
    'spectator':     ('Du bist Zuschauer.', 'You are a spectator.'),
    'over_hint':     ('NEW = Revanche, EXIT = Ende', 'NEW = rematch, EXIT = end'),
    'rematch_vote':  ('{0} will Revanche (NEW).', '{0} wants a rematch (NEW).'),
    'no_rematch':    ('Keine Revanche moeglich, ein Spieler fehlt.', 'No rematch, a player is missing.'),
    'auto_on':       ('Brett nach jedem Zug: AN', 'Board after every move: ON'),
    'auto_off':      ('Brett nur nach Gegnerzug (. = Brett)', 'Board only after the opponent moved (. = board)'),
    'who_line':      ('{0}{1} {2}', '{0}{1} {2}'),
    'gone':          ('(Verbindung weg)', '(link lost)'),
    'chat':          ('{0}> {1}', '{0}> {1}'),
    'internal':      ('Interner Fehler, Tisch {0} wird geschlossen.', 'Internal error, closing table {0}.'),
    'help':          (
        'Befehle am Tisch:\r'
        ' .        Brett/Tisch anzeigen   AUTO  Brett auch nach eigenem Zug\r'
        ' ?        Hilfe                  RULES Regeln\r'
        ' WHO      Spieler                \'text Nachricht an den Tisch\r'
        '                                 \'\'text an die Lobby\r'
        ' EXIT     Tisch verlassen (laufendes Spiel = aufgeben)\r'
        ' //<cmd>  normaler CLI-Befehl',
        'Table commands:\r'
        ' .        show board/table       AUTO  board after own move too\r'
        ' ?        help                   RULES rules\r'
        ' WHO      players                \'text message to the table\r'
        '                                 \'\'text to the lobby\r'
        ' EXIT     leave table (running game = resign)\r'
        ' //<cmd>  normal CLI command'),
}


def _t(key, lang, *args):
    return render(TXT, key, args, lang)


class Seat:
    def __init__(self, name, link=None, ai=False, auto=False):
        self.name       = name
        self.link       = link
        self.ai         = ai
        self.auto       = auto
        self.gone_since = None      # link lost at (time)
        self.left       = False     # left the table for good
        self.rematch    = False


class Table:
    def __init__(self, tid, gcls, owner, now):
        self.id         = tid
        self.gcls       = gcls
        self.owner      = owner
        self.seats      = []
        self.watchers   = {}        # call -> link
        self.state      = WAIT
        self.game       = None
        self.t_state    = now       # time of the last state change
        self.t_turn     = now       # time the current turn started
        self.turn_key   = None
        self.reminded   = False
        self.reserved   = None      # PRIO 79: base call this table is kept for (invitation)

    def human_seats(self):
        return [s for s in self.seats if not s.ai and not s.left]

    def seat_of(self, call):
        for i, s in enumerate(self.seats):
            if s.name == call and not s.ai and not s.left:
                return i
        return None


class GameManager:
    GRACE        = 10 * 60      # keep the seat of a lost link
    WAIT_TIMEOUT = 30 * 60      # table without enough players
    OVER_KEEP    = 5 * 60       # finished table, rematch possible
    TICK         = 1.0
    MAX_TABLES   = 50
    MAX_AI_STEPS = 500

    def __init__(self, clock=None, rng_factory=None, logger=None):
        self._lock      = threading.RLock()
        self._depth     = 0
        self._outbox    = []
        self._clock     = clock or time.time
        self._rng       = rng_factory
        self._log       = logger
        self.tables     = {}        # id -> Table
        self._where     = {}        # call -> table id (player or watcher)
        self._last_tick = 0.0
        self.lobby      = Lobby(self)   # PRIO 79: presence, picture, comings and goings

    # ================================================================ locking
    def _enter(self):
        self._lock.acquire()
        self._depth += 1

    def _exit(self):
        self._depth -= 1
        out = []
        if self._depth == 0:
            out, self._outbox = self._outbox, []
        self._lock.release()
        for link, text, detach in out:
            try:
                if text:
                    link.send(text)
                if detach:
                    link.detached()
            except Exception as ex:     # a broken link must not stop the others
                self._log_err(f'send to {getattr(link, "call", "?")} failed: {ex}')

    def _log_err(self, msg):
        if self._log is not None:
            self._log.error('Games: ' + msg)

    def _send(self, link, text, detach=False):
        if link is None:
            return
        for i, (lk, txt, det) in enumerate(self._outbox):
            if lk is link and not det:
                self._outbox[i] = (lk, txt + text, detach)
                return
        self._outbox.append((link, text, detach))

    def _say(self, link, key, *args):
        self._send(link, _t(key, link.lang, *args) + '\r')

    def _say_t(self, link, table, key, *args):
        """ like _say, with the text table of another module (lobby) """
        self._send(link, render(table, key, args, link.lang) + '\r')

    # =============================================================== queries
    def table_of(self, call):
        with self._lock:
            tid = self._where.get(call)
            return self.tables.get(tid)

    def lobby_text(self, lang):
        with self._lock:
            lines = [_t('lobby_games', lang, ' '.join(g.key for g in game_list()))]
            if not self.tables:
                lines.append(_t('lobby_none', lang))
            else:
                lines.append(_t('lobby_tables', lang))
                for tid in sorted(self.tables):
                    tb = self.tables[tid]
                    names = ','.join(s.name for s in tb.seats if not s.left)
                    st = {WAIT: 'st_wait', RUN: 'st_run', OVER: 'st_over'}[tb.state]
                    lines.append(f'{tid:>3} {tb.gcls.key:<7}{_t(st, lang):<8}'
                                 f'{len([s for s in tb.seats if not s.left])}/{tb.gcls.max_players} {names}')
            lines.append(_t('lobby_hint', lang))
            return '\r'.join(lines) + '\r'

    # ================================================================= lobby
    def create(self, link, game_key, ai=False, ai_count=1):
        self._enter()
        try:
            gcls = find_game(game_key)
            if gcls is None:
                self._say(link, 'no_game', game_key)
                return False
            if not self._free(link):
                return False
            if len(self.tables) >= self.MAX_TABLES:
                self._tick_locked(force=True)
                if len(self.tables) >= self.MAX_TABLES:    # S12: still full after cleaning up: no 51st table
                    self._say(link, 'too_many_tables', self.MAX_TABLES)
                    return False
            tid = 1
            while tid in self.tables:
                tid += 1
            now = self._clock()
            tb = Table(tid, gcls, link.call, now)
            self.tables[tid] = tb
            tb.seats.append(Seat(link.call, link, auto=gcls.auto_default))
            self._where[link.call] = tid
            if ai and gcls.has_ai:
                for _ in range(max(1, min(ai_count, gcls.max_players - 1))):
                    self._add_ai(tb)
            if len(tb.seats) >= gcls.max_players or \
                    (len(tb.seats) >= gcls.min_players and (ai or gcls.min_players == 1)):
                self._start(tb)
            else:
                self._say(link, 'created', tid, gcls.name(link.lang), gcls.min_players, gcls.max_players)
            return True
        finally:
            self._exit()

    def join(self, link, tid):
        self._enter()
        try:
            tb = self.tables.get(tid)
            if tb is None:
                self._say(link, 'no_table', tid)
                return False
            # own lost seat at this table?
            if tb.seat_of(link.call) is not None:
                return self._resume_locked(link)
            if not self._free(link):
                return False
            if tb.state != WAIT or len(tb.seats) >= tb.gcls.max_players:
                self._say(link, 'table_full', tid)
                return False
            reserved = getattr(tb, 'reserved', None)       # PRIO 79: kept for an invited call
            if reserved and link.call.split('-')[0].upper() != reserved:
                self._say(link, 'table_full', tid)
                return False
            tb.seats.append(Seat(link.call, link, auto=tb.gcls.auto_default))
            self._where[link.call] = tid
            n = len(tb.seats)
            for s in tb.seats:
                if s.link is not None:
                    self._say(s.link, 'joined', link.call, tid, n, tb.gcls.max_players)
            if n >= tb.gcls.max_players:
                self._start(tb)
            return True
        finally:
            self._exit()

    def watch(self, link, tid):
        self._enter()
        try:
            tb = self.tables.get(tid)
            if tb is None:
                self._say(link, 'no_table', tid)
                return False
            if not self._free(link):
                return False
            tb.watchers[link.call] = link
            self._where[link.call] = tid
            self._say(link, 'watching', tid, tb.gcls.name(link.lang))
            for lk in self._links(tb, exclude=link):
                self._say(lk, 'watcher', link.call)
            if tb.game is not None:
                self._send(link, tb.game.view(None, link.lang) + '\r')
            return True
        finally:
            self._exit()

    def resume(self, link):
        """ reconnect to a held seat (or a still open table). -> True if at a table """
        self._enter()
        try:
            return self._resume_locked(link)
        finally:
            self._exit()

    def _resume_locked(self, link):
        tb = self.tables.get(self._where.get(link.call))
        if tb is None:
            return False
        if link.call in tb.watchers:
            tb.watchers[link.call] = link
            return True
        idx = tb.seat_of(link.call)
        if idx is None:
            return False
        seat = tb.seats[idx]
        old = seat.link
        seat.link = link
        seat.gone_since = None
        if old is not None and old is not link:
            self._send(old, '', detach=True)
        self._say(link, 'resumed', tb.id, tb.gcls.name(link.lang))
        for lk in self._links(tb, exclude=link):
            self._say(lk, 'back', link.call)
        if tb.game is not None:
            self._send(link, tb.game.view(idx, link.lang) + '\r')
            st = tb.game.status(idx, link.lang)
            if st:
                self._send(link, st + '\r')
        elif tb.state == WAIT:
            self._say(link, 'wait_cmds', len(tb.seats), tb.gcls.max_players)
        return True

    def _free(self, link):
        tid = self._where.get(link.call)
        if tid is None or tid not in self.tables:
            self._where.pop(link.call, None)
            return True
        self._say(link, 'already', tid)
        return False

    def _add_ai(self, tb):
        n = len([s for s in tb.seats if s.ai]) + 1
        name = 'DEALER' if tb.gcls.key == 'POKER' and tb.gcls.max_players > 2 and n == 1 else f'BOT{n}'
        tb.seats.append(Seat(name, None, ai=True))

    # ================================================================ in game
    def input(self, link, line):
        """ one input line of a player/spectator in game mode """
        tb = None
        self._enter()
        try:
            tb = self.tables.get(self._where.get(link.call))
            if tb is None:
                self._send(link, '', detach=True)
                return
            line = line.strip()
            if not line:
                return
            idx = tb.seat_of(link.call)
            if idx is not None and tb.seats[idx].link is not link:
                # same call on a second connection takes the seat over
                self._resume_locked(link)
            cmd, args = parse_words(line)
            lang = link.lang
            # ---- common commands
            if line.startswith("''"):                 # PRIO 79: chat to the lobby
                self.lobby.chat_locked(link, line[2:])
                return
            if line.startswith("'") or cmd == 'SAY':
                text = line[1:].strip() if line.startswith("'") else ' '.join(args)
                # S13: no control characters (BEL, ESC ...) to the other players, as in the lobby chat
                text = chat_text(text) if text else ''
                if text:
                    for lk in self._links(tb, exclude=link):
                        self._say(lk, 'chat', link.call, text[:200])
                return
            if cmd in ('?', 'H', 'HELP'):
                txt = _t('help', lang)
                if tb.gcls is not None:
                    txt += '\r' + tb.gcls.help_text(lang)
                self._send(link, txt + '\r')
                return
            if cmd in ('RULES', 'REGELN'):
                self._send(link, tb.gcls.rules_text(lang) + '\r')
                return
            if cmd in ('EXIT', 'LEAVE', 'QUIT', 'BYE'):
                self._leave_locked(tb, link)
                return
            if cmd == 'WHO':
                self._send(link, self._who(tb, lang))
                return
            if idx is None:                         # spectator
                if cmd in ('.', 'BOARD', 'TABLE') and tb.game is not None:
                    self._send(link, tb.game.view(None, lang) + '\r')
                else:
                    self._say(link, 'spectator')
                return
            seat = tb.seats[idx]
            if cmd in ('.', 'BOARD', 'TABLE'):
                if tb.game is not None:
                    self._send(link, tb.game.view(idx, lang) + '\r')
                else:
                    self._say(link, 'wait_cmds', len(tb.seats), tb.gcls.max_players)
                return
            if cmd == 'AUTO':
                seat.auto = not seat.auto
                self._say(link, 'auto_on' if seat.auto else 'auto_off')
                return
            # ---- waiting room
            if tb.state == WAIT:
                if cmd == 'START':
                    if link.call != tb.owner:
                        self._say(link, 'only_owner', tb.owner)
                    elif len(tb.seats) < tb.gcls.min_players:
                        self._say(link, 'need_players', len(tb.seats), tb.gcls.min_players)
                    else:
                        self._start(tb)
                    return
                if cmd == 'AI':
                    if not tb.gcls.has_ai:
                        self._say(link, 'no_ai')
                    elif len(tb.seats) >= tb.gcls.max_players:
                        self._say(link, 'table_full', tb.id)
                    else:
                        self._add_ai(tb)
                        for lk in self._links(tb):
                            self._say(lk, 'joined', tb.seats[-1].name, tb.id, len(tb.seats), tb.gcls.max_players)
                        if len(tb.seats) >= tb.gcls.max_players:
                            self._start(tb)
                    return
                self._say(link, 'wait_cmds', len(tb.seats), tb.gcls.max_players)
                return
            # ---- finished
            if tb.state == OVER:
                if cmd in ('NEW', 'AGAIN', 'NEU'):
                    self._rematch_vote(tb, idx)
                else:
                    self._say(link, 'over_hint')
                return
            # ---- game move
            game = tb.game
            try:
                out = game.action(idx, line)
            except GameError as e:
                self._send(link, render(game.TXT, e.key, e.fmt_args, lang) + '\r')
                return
            self._deliver(tb, out)
            self._after_step(tb, changed=True)
        except Exception as ex:
            self._crash(tb, ex)
        finally:
            self._exit()

    def leave(self, link):
        self._enter()
        try:
            tb = self.tables.get(self._where.get(link.call))
            if tb is None:
                self._where.pop(link.call, None)
                self._send(link, '', detach=True)
                return
            self._leave_locked(tb, link)
        finally:
            self._exit()

    def detach(self, link):
        """ the connection of link is gone (disconnect, QUIT, CONV, C ...) """
        self._enter()
        try:
            self.lobby.drop(link)
            tb = self.tables.get(self._where.get(link.call))
            if tb is None:
                return
            if tb.watchers.get(link.call) is link:
                del tb.watchers[link.call]
                self._where.pop(link.call, None)
                return
            idx = tb.seat_of(link.call)
            if idx is None or tb.seats[idx].link is not link:
                return
            seat = tb.seats[idx]
            if tb.state == WAIT:
                self._leave_locked(tb, link, notify_self=False)
                return
            if tb.state == OVER:
                self._leave_locked(tb, link, notify_self=False)
                return
            seat.link = None
            seat.gone_since = self._clock()
            for lk in self._links(tb):
                self._say(lk, 'lost_conn', seat.name, int(self.GRACE // 60))
        finally:
            self._exit()

    def _leave_locked(self, tb, link, notify_self=True):
        call = link.call
        if call in tb.watchers:
            del tb.watchers[call]
            self._where.pop(call, None)
            if notify_self:
                self._say(link, 'you_left', tb.id)
            self._send(link, '', detach=True)
            return
        idx = tb.seat_of(call)
        if idx is None:
            self._where.pop(call, None)
            self._send(link, '', detach=True)
            return
        seat = tb.seats[idx]
        if notify_self:
            self._say(link, 'you_left', tb.id)
        self._send(link, '', detach=True)
        self._where.pop(call, None)
        seat.link = None
        if tb.state == WAIT:
            del tb.seats[idx]
            if tb.owner == call and tb.human_seats():
                tb.owner = tb.human_seats()[0].name
        else:
            seat.left = True
        for lk in self._links(tb):
            self._say(lk, 'left', call)
        if tb.state == RUN:
            self._deliver(tb, tb.game.leave(idx))
            self._after_step(tb, changed=True)
        if not [s for s in tb.seats if not s.ai and not s.left]:
            self._close(tb)

    # ================================================================ engine
    def _start(self, tb):
        names = [s.name for s in tb.seats]
        rng = self._rng() if self._rng else None
        tb.game = tb.gcls(names, rng=rng)
        tb.state = RUN
        tb.t_state = self._clock()
        for s in tb.seats:
            s.rematch = False
        for lk in self._links(tb):
            self._say(lk, 'started', tb.gcls.name(lk.lang), ' - '.join(names))
        out = tb.game.start()
        # the start picture once for everybody (players see their own secrets)
        if tb.gcls.start_view:
            for i, s in enumerate(tb.seats):
                if s.link is not None and not s.ai:
                    self._send(s.link, tb.game.view(i, s.link.lang) + '\r')
            for lk in tb.watchers.values():
                self._send(lk, tb.game.view(None, lk.lang) + '\r')
        self._deliver(tb, out)
        self._after_step(tb, changed=False)

    def _after_step(self, tb, changed):
        """ AI moves, boards, game end

        After a move the board goes to every player who is now on turn (when the
        turn came from someone else), to AUTO players after every move and to
        all players when the game ends.
        """
        before = set(tb.turn_key or ())
        if changed:
            tb.turn_key = None          # every move restarts the move timer
        ai_moved = False
        steps = 0
        while tb.state == RUN and not tb.game.over and steps < self.MAX_AI_STEPS:
            ai_idx = [i for i in tb.game.turn() if tb.seats[i].ai or tb.seats[i].left]
            if not ai_idx:
                break
            for i in ai_idx:
                steps += 1
                if tb.seats[i].left:
                    out = tb.game.leave(i)
                else:
                    try:
                        out = tb.game.action(i, tb.game.ai_command(i))
                    except GameError as e:
                        self._log_err(f'AI move rejected ({tb.gcls.key}): {e.key} {e.fmt_args}')
                        out = tb.game.leave(i)
                self._deliver(tb, out)
                changed = ai_moved = True
                if tb.game.over:
                    break
        if changed and tb.state == RUN:
            now_on = set() if tb.game.over else set(tb.game.turn())
            for i, s in enumerate(tb.seats):
                if s.link is None or s.left:
                    continue
                if (s.auto or tb.game.over
                        or (i in now_on and (ai_moved or i not in before))):
                    self._send(s.link, tb.game.view(i, s.link.lang) + '\r')
        if tb.state == RUN and tb.game.over:
            tb.state = OVER
            tb.t_state = self._clock()
            for s in tb.seats:
                if s.link is not None and not s.left:
                    self._say(s.link, 'over_hint')
        self._mark_turn(tb)

    def _mark_turn(self, tb):
        key = None
        if tb.state == RUN and tb.game is not None:
            key = tuple(tb.game.turn())
        if key != tb.turn_key:
            tb.turn_key = key
            tb.t_turn = self._clock()
            tb.reminded = False

    def _deliver(self, tb, out):
        if not out:
            return
        game = tb.game
        for target, key, args in out.msgs:
            if target == ALL:
                links = self._links(tb)
            elif isinstance(target, tuple):
                ex = target[1]
                links = [s.link for i, s in enumerate(tb.seats) if i != ex and s.link is not None]
                links += list(tb.watchers.values())
            else:
                s = tb.seats[target]
                links = [s.link] if s.link is not None else []
            for lk in links:
                if key == VIEW:
                    seat = tb.seat_of(lk.call)
                    self._send(lk, game.view(seat, lk.lang) + '\r')
                else:
                    self._send(lk, render(game.TXT, key, args, lk.lang) + '\r')

    def _links(self, tb, exclude=None):
        res = [s.link for s in tb.seats if s.link is not None and s.link is not exclude]
        res += [lk for lk in tb.watchers.values() if lk is not exclude]
        return res

    def _who(self, tb, lang):
        lines = []
        cur = tb.game.turn() if tb.game is not None and tb.state == RUN else []
        for i, s in enumerate(tb.seats):
            if s.left:
                continue
            mark = '*' if i in cur else ' '
            info = 'AI' if s.ai else (_t('gone', lang) if s.link is None else '')
            lines.append(_t('who_line', lang, mark, s.name, info).rstrip())
        if tb.watchers:
            lines.append('W: ' + ' '.join(tb.watchers))
        return '\r'.join(lines) + '\r'

    def _rematch_vote(self, tb, idx):
        seats = [s for s in tb.seats if not s.ai]
        if any(s.left or s.link is None for s in seats):
            self._say(tb.seats[idx].link, 'no_rematch')
            return
        tb.seats[idx].rematch = True
        for lk in self._links(tb, exclude=tb.seats[idx].link):
            self._say(lk, 'rematch_vote', tb.seats[idx].name)
        if all(s.rematch for s in seats):
            tb.seats = tb.seats[1:] + tb.seats[:1]      # rotate: other colour / button
            self._start(tb)

    def _close(self, tb):
        for s in tb.seats:
            if s.link is not None:
                self._say(s.link, 'closed', tb.id)
                self._send(s.link, '', detach=True)
            if self._where.get(s.name) == tb.id:
                self._where.pop(s.name, None)
        for call, lk in tb.watchers.items():
            self._say(lk, 'closed', tb.id)
            self._send(lk, '', detach=True)
            if self._where.get(call) == tb.id:
                self._where.pop(call, None)
        tb.watchers = {}
        self.tables.pop(tb.id, None)

    def _crash(self, tb, ex):
        self._log_err(f'exception: {ex!r}')
        if self._log is not None:
            self._log.exception(ex)
        if tb is not None and tb.id in self.tables:
            for lk in self._links(tb):
                self._say(lk, 'internal', tb.id)
            self._close(tb)

    # ================================================================ timers
    def tick(self):
        """ called often (CLI cron of every connection); works once a second """
        now = self._clock()
        if now - self._last_tick < self.TICK:
            return
        self._enter()
        try:
            self._tick_locked()
        finally:
            self._exit()

    def _tick_locked(self, force=False):
        now = self._clock()
        self._last_tick = now
        for tb in list(self.tables.values()):
            try:
                self._tick_table(tb, now, force)
            except Exception as ex:
                self._crash(tb, ex)
        try:
            self.lobby.tick_locked(now)
        except Exception as ex:
            self._log_err(f'lobby tick: {ex!r}')

    def _tick_table(self, tb, now, force):
        if tb.state == WAIT:
            if now - tb.t_state > self.WAIT_TIMEOUT or force and now - tb.t_state > 300:
                self._close(tb)
            return
        if tb.state == OVER:
            if now - tb.t_state > self.OVER_KEEP or force:
                self._close(tb)
            return
        # lost links
        for i, s in enumerate(tb.seats):
            if s.gone_since is not None and not s.left and now - s.gone_since > self.GRACE:
                s.left = True
                s.gone_since = None
                self._where.pop(s.name, None)
                for lk in self._links(tb):
                    self._say(lk, 'left', s.name)
                if tb.state == RUN:
                    self._deliver(tb, tb.game.leave(i))
                    self._after_step(tb, changed=True)
        if not [s for s in tb.seats if not s.ai and not s.left]:
            self._close(tb)
            return
        if tb.state != RUN:
            return
        # move timeout (only for connected players: a lost link has its grace time)
        limit = tb.game.turn_timeout
        waited = now - tb.t_turn
        pending = [i for i in tb.game.turn() if tb.seats[i].link is not None]
        if not pending:
            return
        if waited > limit:
            for i in pending:
                if tb.game.over:
                    break
                self._deliver(tb, tb.game.timeout(i))
            self._after_step(tb, changed=True)
            tb.t_turn = now
        elif not tb.reminded and waited > limit / 2:
            tb.reminded = True
            for i in pending:
                self._say(tb.seats[i].link, 'remind', max(1, int((limit - waited) // 60)))


GAME_MANAGER = GameManager()
