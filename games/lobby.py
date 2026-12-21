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
_CALL = re.compile(r'^[A-Z0-9]{3,6}(-([0-9]|1[0-5]))?$')

OPT_OFF, OPT_ONLINE, OPT_PN = 'off', 'online', 'pn'
OPT_LEVELS = (OPT_OFF, OPT_ONLINE, OPT_PN)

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
        'INV <call> <spiel>  zu einem Spiel einladen\r'
        'ACC / DEC [nr]      Einladung an- / ablehnen\r'
        'WHO                 wer ist da\r'
        'QUIET               Kommen/Gehen-Zeilen aus/an\r'
        "'text               an alle in der Lobby\r"
        '.                   dieses Bild noch einmal\r'
        'EXIT                Lobby verlassen\r'
        '//<cmd>             normaler CLI-Befehl',
        'NEW <game> [AI n]   open a table\r'
        'J <no> / W <no>     join / watch\r'
        'INV <call> <game>   invite to a game\r'
        'ACC / DEC [no]      accept / decline an invitation\r'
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
    'inv_bad_call': ('Kein gueltiges Rufzeichen: {0}', 'Not a valid call: {0}'),
    'inv_self':   ('Dich selbst kannst du nicht einladen.', 'You cannot invite yourself.'),
    'inv_usage':  ('INV <call> <spiel>', 'INV <call> <game>'),
    'inv_2p':     ('{0} ist kein Spiel fuer zwei.', '{0} is not a game for two.'),
    'inv_max':    ('Hoechstens {0} offene Einladungen.', 'At most {0} open invitations.'),
    'inv_again':  ('{0} wurde gerade erst eingeladen, bitte spaeter.', '{0} was invited just now, try later.'),
    'inv_refused': ('{0} hat abgelehnt, bitte spaeter wieder.', '{0} declined, try again later.'),
    'inv_no':     ('{0} nimmt keine Einladungen an.', '{0} does not take invitations.'),
    'inv_busy':   ('Du sitzt schon an einem anderen Tisch.', 'You are at another table already.'),
    'inv_sent':   ('Einladung an {0} ({1}), Tisch {2} ist fuer {0} reserviert.',
                   'Invitation to {0} ({1}), table {2} is kept for {0}.'),
    'inv_got':    ('* Einladung von {0}: {1}  (ACC {2} / DEC {2})', '* Invitation from {0}: {1}  (ACC {2} / DEC {2})'),
    'inv_none':   ('Keine offene Einladung.', 'No open invitation.'),
    'inv_gone':   ('Die Einladung gilt nicht mehr.', 'The invitation is no longer valid.'),
    'inv_declined': ('{0} hat die Einladung abgelehnt.', '{0} declined the invitation.'),
    'inv_dec_ok': ('Einladung abgelehnt.', 'Invitation declined.'),
    'reserved':   ('reserv.', 'reserved'),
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


def base_call(call) -> str:
    return str(call or '').split('-')[0].upper().strip()


class Invite:
    def __init__(self, nr, inviter, target, gcls, tid, now, way):
        self.nr      = nr
        self.inviter = inviter          # call incl. SSID
        self.target  = target           # call as typed (the SSID does not matter)
        self.gcls    = gcls
        self.tid     = tid              # reserved table (None for a PN invitation until ACC)
        self.t       = now
        self.way     = way              # 'lobby' | 'online' | 'pn'


def chat_text(text) -> str:
    """ one chat line: no control characters, at most CHAT_MAX characters """
    return _CTRL.sub(' ', str(text or '')).strip()[:CHAT_MAX].rstrip()


class Lobby:
    EVENT_EVERY = 30.0          # comings and goings: at most one line per 30 s
    CHAT_LINES  = 5             # chat brake: at most 5 lines ...
    CHAT_WINDOW = 30.0          # ... per 30 s and call
    INV_OPEN    = 3             # open invitations per inviter
    INV_PAIR    = 10 * 60       # one invitation per pair in 10 min
    INV_REFUSED = 60 * 60       # after DEC: no new invitation of this pair for 1 h
    INV_TTL     = 30 * 60       # online invitation (= waiting table)

    def __init__(self, manager):
        self._gm      = manager
        self.members  = {}      # call -> link (in the lobby state of the CLI)
        self.quiet    = set()   # calls that do not want come/go lines
        self._came    = []      # calls, in order, not yet announced
        self._went    = []
        self._last_ev = None
        self._chat_t  = {}      # call -> [times of the last chat lines]
        self.invites  = {}      # nr -> Invite
        self._inv_nr  = 0
        self._pair_t  = {}      # (inviter base, target base) -> time of the last invitation
        self._refused = {}      # (inviter base, target base) -> time of DEC
        # set by the CLI layer (the lobby imports nothing from PoPT):
        self.opt_in        = lambda call: OPT_OFF       # base call -> 'off' | 'online' | 'pn'
        self.notify_online = None                       # (call, text_fnc(lang)) -> bool, cli.offer_notice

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
                if getattr(tb, 'reserved', None):
                    names.append('(' + _t('reserved', lang) + ' ' + tb.reserved + ')')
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
            self._show_invites(link)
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
        if cmd in ('INV', 'INVITE', 'EINLADEN'):
            return self._invite_locked(link, args)
        if cmd in ('ACC', 'ACCEPT', 'JA'):
            return self._accept_locked(link, args)
        if cmd in ('DEC', 'DECLINE', 'NEIN'):
            self._decline_locked(link, args)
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

    # ============================================================ invitations
    def invite(self, link, args):
        """ GAME INV <call> <game> from the command state of the CLI """
        gm = self._gm
        gm._enter()
        try:
            return self._invite_locked(link, args)
        finally:
            gm._exit()

    def accept(self, link, args=()):
        gm = self._gm
        gm._enter()
        try:
            return self._accept_locked(link, args)
        finally:
            gm._exit()

    def decline(self, link, args=()):
        gm = self._gm
        gm._enter()
        try:
            self._decline_locked(link, args)
        finally:
            gm._exit()

    def _link_of(self, call):
        """ link of a call in the lobby or at a table (base call match), else None """
        b = base_call(call)
        for c, lk in self.members.items():
            if base_call(c) == b:
                return lk
        for tb in self._gm.tables.values():
            for s in tb.seats:
                if s.link is not None and not s.ai and not s.left and base_call(s.name) == b:
                    return s.link
            for c, lk in tb.watchers.items():
                if base_call(c) == b:
                    return lk
        return None

    def _opt(self, call):
        try:
            opt = self.opt_in(base_call(call))
        except Exception as ex:
            self._gm._log_err(f'lobby opt_in: {ex!r}')
            return OPT_OFF                              # an error never means "yes"
        return opt if opt in OPT_LEVELS else OPT_OFF

    def _notify(self, call, text):
        fnc = self.notify_online
        if fnc is None:
            return False
        try:
            return bool(fnc(call, text))
        except Exception as ex:
            self._gm._log_err(f'lobby notify: {ex!r}')
            return False

    def _invite_locked(self, link, args):
        gm = self._gm
        now = gm._clock()
        self._expire(now)
        if len(args) < 2:
            gm._say_t(link, TXT, 'inv_usage')
            return None
        target, gcls = args[0].upper().strip(), find_game(args[1])
        if not _CALL.match(target) or base_call(target) == 'NOCALL':
            gm._say_t(link, TXT, 'inv_bad_call', target[:12])
            return None
        if base_call(target) == base_call(link.call):
            gm._say_t(link, TXT, 'inv_self')
            return None
        if gcls is None:
            gm._say_t(link, TXT, 'need_game')
            return None
        if not gcls.min_players <= 2 <= gcls.max_players:
            gm._say_t(link, TXT, 'inv_2p', gcls.name(link.lang))
            return None
        mine = [iv for iv in self.invites.values() if base_call(iv.inviter) == base_call(link.call)]
        if len(mine) >= self.INV_OPEN:
            gm._say_t(link, TXT, 'inv_max', self.INV_OPEN)
            return None
        pair = (base_call(link.call), base_call(target))
        if now - self._refused.get(pair, -1e12) < self.INV_REFUSED:
            gm._say_t(link, TXT, 'inv_refused', target)
            return None
        if now - self._pair_t.get(pair, -1e12) < self.INV_PAIR:
            gm._say_t(link, TXT, 'inv_again', target)
            return None
        tb_now = gm.tables.get(gm._where.get(link.call))
        if tb_now is not None and not (tb_now.state == 'wait' and tb_now.owner == link.call
                                       and tb_now.gcls is gcls and len(tb_now.seats) < gcls.max_players
                                       and not getattr(tb_now, 'reserved', None)):
            gm._say_t(link, TXT, 'inv_busy')
            return None
        # where is the target, how can it be told?
        tlink = self._link_of(target)
        if tlink is not None:
            way = 'lobby'
        elif self._opt(target) in (OPT_ONLINE, OPT_PN):
            way = 'online'
        else:
            gm._say_t(link, TXT, 'inv_no', target)       # opt-in off: nothing is sent at all
            return None
        nr = self._inv_nr + 1
        inviter = link.call
        if way == 'lobby':
            gm._say_t(tlink, TXT, 'inv_got', inviter, gcls.name(tlink.lang), nr)
        elif not self._notify(target, lambda lang: render(TXT, 'inv_got', (inviter, gcls.name(lang), nr), lang)):
            gm._say_t(link, TXT, 'inv_no', target)       # not deliverable (no CLI, link gone)
            return None
        # the table, kept for the target
        if tb_now is None:
            if not gm.create(link, gcls.key):
                return None
            tb_now = gm.tables.get(gm._where.get(link.call))
            if tb_now is None:
                return None
        self._inv_nr = nr
        iv = Invite(nr, inviter, target, gcls, tb_now.id, now, way)
        tb_now.reserved = base_call(target)
        self.invites[iv.nr] = iv
        self._pair_t[pair] = now
        gm._say_t(link, TXT, 'inv_sent', target, gcls.name(link.lang), tb_now.id)
        self.drop(link, announce=False)
        return TABLE

    def _mine(self, link, args):
        """ the open invitation for link: by number, else the newest one """
        b = base_call(link.call)
        cand = [iv for iv in self.invites.values() if base_call(iv.target) == b]
        if args and args[0].lstrip('#').isdigit():
            nr = int(args[0].lstrip('#'))
            cand = [iv for iv in cand if iv.nr == nr]
        return max(cand, key=lambda iv: iv.nr) if cand else None

    def _accept_locked(self, link, args):
        gm = self._gm
        self._expire(gm._clock())
        iv = self._mine(link, args)
        if iv is None:
            gm._say_t(link, TXT, 'inv_none')
            return None
        del self.invites[iv.nr]
        tb = gm.tables.get(iv.tid)
        if tb is None or tb.state != 'wait' or getattr(tb, 'reserved', None) != base_call(link.call):
            gm._say_t(link, TXT, 'inv_gone')
            return None
        if gm.tables.get(gm._where.get(link.call)) is not None:
            gm._say_t(link, TXT, 'inv_busy')
            return None
        if not gm.join(link, tb.id):
            return None
        tb.reserved = None
        self.drop(link, announce=False)
        return TABLE

    def _decline_locked(self, link, args):
        gm = self._gm
        iv = self._mine(link, args)
        if iv is None:
            gm._say_t(link, TXT, 'inv_none')
            return
        del self.invites[iv.nr]
        self._refused[(base_call(iv.inviter), base_call(link.call))] = gm._clock()
        tb = gm.tables.get(iv.tid)
        if tb is not None and getattr(tb, 'reserved', None) == base_call(link.call):
            tb.reserved = None
        gm._say_t(link, TXT, 'inv_dec_ok')
        ilink = self._link_of(iv.inviter)
        if ilink is not None:
            gm._say_t(ilink, TXT, 'inv_declined', link.call)

    def _show_invites(self, link):
        b = base_call(link.call)
        for iv in sorted(self.invites.values(), key=lambda x: x.nr):
            if base_call(iv.target) == b:
                self._gm._say_t(link, TXT, 'inv_got', iv.inviter, iv.gcls.name(link.lang), iv.nr)

    def _expire(self, now):
        gm = self._gm
        for nr, iv in list(self.invites.items()):
            tb = gm.tables.get(iv.tid) if iv.tid is not None else None
            gone = iv.tid is not None and (tb is None or tb.state != 'wait'
                                           or getattr(tb, 'reserved', None) != base_call(iv.target))
            if gone or now - iv.t > self.INV_TTL:
                del self.invites[nr]
                if tb is not None and getattr(tb, 'reserved', None) == base_call(iv.target):
                    tb.reserved = None
        for d, keep in ((self._pair_t, self.INV_PAIR), (self._refused, self.INV_REFUSED)):
            for k in [k for k, t in d.items() if now - t >= keep]:
                del d[k]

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
        self._expire(now)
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
