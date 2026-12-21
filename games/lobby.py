"""
Game lobby (PRIO 79, step L1): a place in the game system.

Who is in the lobby or at a table, an extensive first picture, WHO, QUIET, and
the table commands (new table, join, watch) from inside the lobby. Comings and
goings are collected and sent as one line at most every EVENT_EVERY seconds.

The lobby is part of the GameManager: it runs under the manager lock and sends
through the manager outbox (no output while locked). Like games/, it imports
nothing from PoPT (no cli, cfg, gui).

Privacy: only calls that are in the lobby or at a table are shown, never a list
of all connected users.

input() returns what the CLI has to do next:
    None      stay in the lobby
    'table'   the link is at a table now (CLI state of the table)
    'exit'    the link left the lobby (CLI back to command state)
"""
import re

from games.game_base import parse_words, render
from games.registry import find_game, game_list

TABLE = 'table'
EXIT  = 'exit'

LINE_MAX = 64
CHAT_MAX = 79                   # one chat line, without the '<CALL> ' prefix
_CTRL = re.compile(r'[\x00-\x1f\x7f]')

TXT = {
    'title':      ('=== PoPT Spielelobby ===', '=== PoPT game lobby ==='),
    'present':    ('In der Lobby ({0}):', 'In the lobby ({0}):'),
    'present_hint': ('(* = spielt, W = sieht zu)', '(* = playing, W = watching)'),
    'tables':     ('Offene Tische:', 'Open tables:'),
    'no_tables':  ('Keine offenen Tische.', 'No open tables.'),
    'table_line': ('  #{0} {1:<10} {2:<8} {3}', '  #{0} {1:<10} {2:<8} {3}'),
    'st_wait':    ('wartet', 'waiting'),
    'st_run':     ('laeuft', 'running'),
    'st_over':    ('beendet', 'finished'),
    'games':      ('Spiele:', 'Games:'),
    'rules_hint': ('Regeln: RULES <spiel>', 'Rules: RULES <game>'),
    'cmds':       (
        'NEW <spiel> [AI n]  Tisch eroeffnen\r'
        'J <nr> / W <nr>     mitspielen / zusehen\r'
        'WHO                 wer ist da\r'
        'QUIET               Kommen/Gehen-Zeilen aus/an\r'
        "'text               an alle in der Lobby\r"
        '.                   dieses Bild noch einmal\r'
        'EXIT                Lobby verlassen\r'
        '//<cmd>             normaler CLI-Befehl',
        'NEW <game> [AI n]   open a table\r'
        'J <no> / W <no>     join / watch\r'
        'WHO                 who is here\r'
        'QUIET               come/go lines off/on\r'
        "'text               to everybody in the lobby\r"
        '.                   this picture again\r'
        'EXIT                leave the lobby\r'
        '//<cmd>             normal CLI command'),
    'rule':       ('-' * LINE_MAX, '-' * LINE_MAX),
    'end':        ('=' * LINE_MAX, '=' * LINE_MAX),
    'came':       ('* {0} kommt', '* {0} arrives'),
    'came_n':     ('* {0} kommen', '* {0} arrive'),
    'went':       ('{0} geht', '{0} leaves'),
    'went_n':     ('{0} gehen', '{0} leave'),
    'quiet_on':   ('Kommen/Gehen-Zeilen: AUS', 'Come/go lines: OFF'),
    'quiet_off':  ('Kommen/Gehen-Zeilen: AN', 'Come/go lines: ON'),
    'left':       ('Lobby verlassen.', 'Left the lobby.'),
    'unknown':    ('Unbekannt: {0}  (? = Hilfe)', 'Unknown: {0}  (? = help)'),
    'bad_no':     ('Tischnummer fehlt: {0} <nr>', 'Table number missing: {0} <no>'),
    'need_game':  ('Welches Spiel? NEW <spiel>', 'Which game? NEW <game>'),
    'chat':       ('<{0}> {1}', '<{0}> {1}'),
    'chat_brake': ('Zu viele Zeilen, bitte kurz warten.', 'Too many lines, please wait a moment.'),
    'chat_alone': ('Niemand sonst in der Lobby.', 'Nobody else in the lobby.'),
    'chat_hint':  ("'text an alle in der Lobby (am Tisch: ''text)",
                   "'text to everybody in the lobby (at a table: ''text)"),
}


def _t(key, lang, *args):
    return render(TXT, key, args, lang)


def wrap_words(words, width=LINE_MAX, indent='  '):
    """ ['A', 'B', ...] -> lines of at most width characters """
    lines, cur = [], indent
    for w in words:
        if cur.strip() and len(cur) + 1 + len(w) > width:
            lines.append(cur.rstrip())
            cur = indent
        cur += (' ' if cur.strip() else '') + w
    if cur.strip():
        lines.append(cur.rstrip())
    return lines


def chat_text(text) -> str:
    """ one chat line: no control characters, at most CHAT_MAX characters """
    return _CTRL.sub(' ', str(text or '')).strip()[:CHAT_MAX].rstrip()


class Lobby:
    EVENT_EVERY = 30.0          # comings and goings: at most one line per 30 s
    CHAT_LINES  = 5             # chat brake: at most 5 lines ...
    CHAT_WINDOW = 30.0          # ... per 30 s and call

    def __init__(self, manager):
        self._gm      = manager
        self.members  = {}      # call -> link (in the lobby state of the CLI)
        self.quiet    = set()   # calls that do not want come/go lines
        self._came    = []      # calls, in order, not yet announced
        self._went    = []
        self._last_ev = None
        self._chat_t  = {}      # call -> [times of the last chat lines]

    # ============================================================ queries
    def is_member(self, call):
        with self._gm._lock:
            return call in self.members

    def present(self):
        """ [(call, mark)] of everybody in the lobby or at a table, sorted. mark: '*' player,
        'W' watcher, '' lobby only. AI seats and players who left are not people here. """
        gm = self._gm
        res = {}
        for tb in gm.tables.values():
            for s in tb.seats:
                if not s.ai and not s.left:
                    res[s.name] = '*'
            for call in tb.watchers:
                res.setdefault(call, 'W')
        for call in self.members:
            res.setdefault(call, '')
        return sorted(res.items())

    # ============================================================ pictures
    def picture(self, lang):
        gm = self._gm
        lines = [_t('title', lang)]
        people = self.present()
        lines.append(_t('present', lang, len(people)))
        lines += wrap_words([c + m for c, m in people])
        if any(m for _, m in people):
            lines.append('  ' + _t('present_hint', lang))
        if not gm.tables:
            lines.append(_t('no_tables', lang))
        else:
            lines.append(_t('tables', lang))
            for tid in sorted(gm.tables):
                tb = gm.tables[tid]
                st = {'wait': 'st_wait', 'run': 'st_run', 'over': 'st_over'}.get(tb.state, 'st_wait')
                names = [s.name for s in tb.seats if not s.left]
                line = _t('table_line', lang, tid, tb.gcls.name(lang)[:10], _t(st, lang), ','.join(names))
                lines.append(line[:LINE_MAX])
        lines += wrap_words([_t('games', lang, '').strip()] + [g.key for g in game_list()], indent='')
        lines.append(_t('rules_hint', lang))
        lines.append(_t('rule', lang))
        lines += _t('cmds', lang).split('\r')
        lines.append(_t('end', lang))
        return '\r'.join(lines) + '\r'

    def who_text(self, lang):
        people = self.present()
        lines = [_t('present', lang, len(people))] + wrap_words([c + m for c, m in people])
        return '\r'.join(lines) + '\r'

    # ============================================================ enter / leave
    def enter(self, link):
        """ link enters the lobby. False if the call sits at a table (the CLI resumes there). """
        gm = self._gm
        gm._enter()
        try:
            if gm.tables.get(gm._where.get(link.call)) is not None:
                return False
            old = self.members.get(link.call)
            self.members[link.call] = link
            if old is not None and old is not link:
                gm._send(old, '', detach=True)          # same call, second connection
            elif old is None:
                self._event(self._came, self._went, link.call)
            gm._send(link, self.picture(link.lang))
            return True
        finally:
            gm._exit()

    def drop(self, link, announce=True):
        """ locked: link is not in the lobby any more (EXIT, table, lost link) """
        if self.members.get(link.call) is not link:
            return
        del self.members[link.call]
        if announce:
            self._event(self._went, self._came, link.call)

    def _event(self, add_to, remove_from, call):
        if call in remove_from:             # came and went before anybody was told
            remove_from.remove(call)
            return
        if call not in add_to:
            add_to.append(call)

    # ============================================================ input
    def input(self, link, line):
        gm = self._gm
        gm._enter()
        try:
            if self.members.get(link.call) is not link:
                if gm.tables.get(gm._where.get(link.call)) is not None:
                    return TABLE
                gm._send(link, '', detach=True)
                return EXIT
            return self._input_locked(link, line)
        finally:
            gm._exit()

    def _input_locked(self, link, line):
        gm = self._gm
        lang = link.lang
        line = line.strip()
        if not line:
            return None
        if line.startswith("'"):
            self.chat_locked(link, line.lstrip("'"))
            return None
        cmd, args = parse_words(line)
        if cmd in ('.', 'L', 'LOBBY'):
            gm._send(link, self.picture(lang))
            return None
        if cmd in ('?', 'H', 'HELP'):
            gm._send(link, _t('cmds', lang) + '\r')
            return None
        if cmd == 'WHO':
            gm._send(link, self.who_text(lang))
            return None
        if cmd == 'QUIET':
            if link.call in self.quiet:
                self.quiet.discard(link.call)
                gm._say_t(link, TXT, 'quiet_off')
            else:
                self.quiet.add(link.call)
                gm._say_t(link, TXT, 'quiet_on')
            return None
        if cmd in ('EXIT', 'Q', 'QUIT', 'BYE'):
            self.drop(link)
            gm._say_t(link, TXT, 'left')
            gm._send(link, '', detach=True)
            return EXIT
        if cmd in ('RULES', 'REGELN'):
            gcls = find_game(args[0]) if args else None
            if gcls is None:
                gm._say_t(link, TXT, 'need_game')
            else:
                gm._send(link, gcls.rules_text(lang) + '\r')
            return None
        if cmd in ('NEW', 'NEU'):
            if not args:
                gm._say_t(link, TXT, 'need_game')
                return None
            ai = len(args) > 1 and args[1].upper() in ('AI', 'KI')
            n = 1
            if ai and len(args) > 2 and args[2].isdigit():
                n = int(args[2])
            return self._to_table(link, gm.create(link, args[0], ai=ai, ai_count=n))
        if cmd in ('J', 'JOIN', 'W', 'WATCH'):
            if not args or not args[0].lstrip('#').isdigit():
                gm._say_t(link, TXT, 'bad_no', cmd)
                return None
            tid = int(args[0].lstrip('#'))
            fnc = gm.join if cmd in ('J', 'JOIN') else gm.watch
            return self._to_table(link, fnc(link, tid))
        gm._say_t(link, TXT, 'unknown', cmd)
        return None

    def _to_table(self, link, ok):
        """ after create/join/watch: at a table -> out of the lobby list (no 'leaves' line:
        the call is still here, now with * or W) """
        if ok and self._gm.tables.get(self._gm._where.get(link.call)) is not None:
            self.drop(link, announce=False)
            return TABLE
        return None

    # ============================================================ chat
    def chat_locked(self, link, text):
        """ (locked) a chat line of link to everybody in the lobby except link. Allowed from the
        lobby and from a table (''text). No history, the text is never logged. """
        gm = self._gm
        text = chat_text(text)
        if not text:
            gm._say_t(link, TXT, 'chat_hint')
            return False
        now = gm._clock()
        times = [t for t in self._chat_t.get(link.call, []) if now - t < self.CHAT_WINDOW]
        if len(times) >= self.CHAT_LINES:
            self._chat_t[link.call] = times
            gm._say_t(link, TXT, 'chat_brake')
            return False
        times.append(now)
        self._chat_t[link.call] = times
        others = [lk for call, lk in self.members.items() if lk is not link]
        if not others:
            gm._say_t(link, TXT, 'chat_alone')
            return False
        for lk in others:
            gm._say_t(lk, TXT, 'chat', link.call, text)
        return True

    # ============================================================ timer
    def tick_locked(self, now):
        """ manager tick (locked): comings and goings as one line """
        for call in [c for c, ts in self._chat_t.items() if not ts or now - ts[-1] >= self.CHAT_WINDOW]:
            del self._chat_t[call]                      # forget the brake of quiet calls
        if not (self._came or self._went):
            return
        if self._last_ev is not None and now - self._last_ev < self.EVENT_EVERY:
            return
        came, went = self._came, self._went
        self._came, self._went = [], []
        sent = False
        for call, link in self.members.items():
            if call in self.quiet:
                continue
            c = [x for x in came if x != call]
            w = [x for x in went if x != call]
            parts = []
            if c:
                parts.append(_t('came' if len(c) == 1 else 'came_n', link.lang, ', '.join(c)))
            if w:
                txt = _t('went' if len(w) == 1 else 'went_n', link.lang, ', '.join(w))
                parts.append(txt if parts else '* ' + txt)
            if parts:
                self._gm._send(link, '; '.join(parts)[:200] + '\r')
                sent = True
        if sent:                            # the interval counts from a line that went out
            self._last_ev = now
