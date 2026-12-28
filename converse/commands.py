# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
""" User commands of the converse (TNN cvs_cmds.c), as mixin of the engine.

Command recognition like TNN: lower case, the first table entry that starts with the
typed word wins (/q = quit, /l = links, /lis = list, /m = msg, /w = who, /n = nickname).
Host commands (/\\377\\200...) from users are ignored, as in TNN (host links: hostcmds.py).
"""
import time

from cfg.logger_config import logger
from converse import hostproto as hp
from converse import texts
from converse.hostlink import RemoteUser
from converse.pers_store import clean as pers_clean

# Allowed per-session charsets (/charset); names as Python codecs
CHARSETS = {
    'utf8': 'UTF-8', 'utf-8': 'UTF-8',
    'latin1': 'ISO-8859-1', 'iso8859-1': 'ISO-8859-1', 'iso-8859-1': 'ISO-8859-1', 'ansi': 'CP1252',
    'cp1252': 'CP1252', 'cp437': 'CP437', 'ibmpc': 'CP437', 'pc8': 'CP437', 'cp850': 'CP850',
    'ascii': 'ASCII', 'dumb': 'ASCII',
}

NAME_MAX = 9     # TNN NAMESIZE for nicknames
PERS_MAX = 256
WHO_OPTIONS = ('a', 'l', 'q', '*', 'u')     # /who options (TNN, (X)NET; R75 converse interop F2)
WHO_LINES_MAX = 300         # lines of one /who answer at most
WHO_U_MAX = 10              # users of one /who u
TOPIC_MAX = 512


class ConverseCommands:
    """ Needs the engine attributes (_users, _channels, _emit, ...). Runs under the engine lock. """

    # (name, method, help key, sysop only) in TNN order; the order decides abbreviations
    COMMANDS = (
        ('?',            '_c_help',     'HELP', False),
        ('away',         '_c_away',     'AWAY', False),
        ('action',       '_c_me',       'ME',   False),
        ('all',          '_c_all',      'ALL',  False),
        ('beep',         '_c_beep',     'BEEP', False),
        ('bell',         '_c_beep',     'BEEP', False),
        ('bye',          '_c_quit',     'QUIT', False),
        ('ban',          '_c_ban',      None,   True),
        ('bans',         '_c_bans',     None,   True),
        ('channel',      '_c_channel',  'JOIN', False),
        ('charset',      '_c_charset',  'CHAR', False),
        ('cstat',        '_c_cstat',    'CSTA', False),
        ('destinations', '_c_hosts',    'DEST', False),
        ('drops',        '_c_drops',    None,   True),
        ('exit',         '_c_quit',     'QUIT', False),
        ('exclude',      '_c_imsg',     'EXCL', False),
        ('filter',       '_c_filter',   'FILT', False),
        ('help',         '_c_help',     'HELP', False),
        ('hostname',     '_c_hostname', 'HOST', False),
        ('hosts',        '_c_hosts',    'DEST', False),
        ('invite',       '_c_invite',   'INVI', False),
        ('imsg',         '_c_imsg',     'EXCL', False),
        ('iwrite',       '_c_imsg',     'EXCL', False),
        ('join',         '_c_channel',  'JOIN', False),
        ('links',        '_c_links',    'LINK', False),
        ('leave',        '_c_leave',    'LEAV', False),
        ('list',         '_c_list',     'LIST', False),
        ('msg',          '_c_msg',      'MSG',  False),
        ('me',           '_c_me',       'ME',   False),
        ('mode',         '_c_mode',     'MODE', False),
        ('name',         '_c_name',     'NAME', False),
        ('nickname',     '_c_nick',     'NICK', False),
        # TNN manual: /NOtify before /NONickname ('/no' = notify, '/non' = nonickname; R75 converse interop F1)
        ('notify',       '_c_notify',   'NOTI', False),
        ('nonickname',   '_c_nonick',   'NONICK', False),
        ('note',         '_c_pers',     'PERS', False),
        ('online',       '_c_list',     'WHO',  False),
        ('personal',     '_c_pers',     'PERS', False),
        ('prompt',       '_c_prompt',   'PROM', False),
        ('quit',         '_c_quit',     'QUIT', False),
        ('query',        '_c_query',    'QUER', False),
        ('restart',      '_c_restart',  None,   True),
        ('send',         '_c_msg',      'MSG',  False),
        ('sysinfo',      '_c_sysinfo',  'SYSI', False),
        ('topic',        '_c_topic',    'TOPI', False),
        ('users',        '_c_list',     'WHO',  False),
        ('uptime',       '_c_uptime',   'UPTI', False),
        ('verbose',      '_c_verbose',  'VERB', False),
        ('version',      '_c_version',  'VERS', False),
        ('who',          '_c_list',     'WHO',  False),
        ('width',        '_c_width',    'WIDT', False),
        ('wall',         '_c_wall',     None,   True),
        ('write',        '_c_msg',      'MSG',  False),
        ('unban',        '_c_unban',    None,   True),
    )

    @classmethod
    def resolve(cls, word: str):
        """ TNN: first entry whose name starts with the typed word """
        word = word.lower()
        if not word:
            return None
        for entry in cls.COMMANDS:
            if entry[0].startswith(word):
                return entry
        return None

    def _command(self, user, line: str):
        if line.startswith('\xff\x80') or line.startswith('�'):
            # host command from a user connection: ignored (TNN)
            return
        word, _, arg = line.partition(' ')
        entry = self.resolve(word)
        if entry is None or (entry[3] and not user.sysop):
            self._emit(user, f"*** Unknown command '/{word.lower()}'. Type /HELP for help.\r")
            return
        getattr(self, entry[1])(user, arg.strip())

    def _rate(self, user) -> bool:
        ok, warn = user.rate_ok(self._clock(), int(self.limits['rate_lines']), float(self.limits['rate_window']))
        if not ok:
            self.stats['dropped'] += 1
            if warn:
                self._emit(user, f"*** Too many lines, text dropped (at most {self.limits['rate_lines']} "
                                 f"lines in {self.limits['rate_window']} s).\r")
        return ok

    @staticmethod
    def _parse_channel(arg: str):
        arg = arg.lstrip('#')
        try:
            return int(arg)
        except ValueError:
            return None

    ##########################################################
    def _c_help(self, user, arg):
        provider = getattr(self, 'help_provider', None)
        if callable(provider):
            text = provider(arg, user)
            if text:
                self._emit(user, text if text.endswith('\r') else text + '\r')
                return
        names = sorted({c[0] for c in self.COMMANDS if c[0] != '?' and (not c[3] or user.sysop)})
        out = "*** Commands (may be abbreviated, start with /):\r"
        line = ''
        for name in names:
            if len(line) + len(name) + 1 > max(user.width - 2, 30):
                out += line.rstrip() + '\r'
                line = ''
            line += name + ' '
        out += line.rstrip() + '\r'
        self._emit(user, out)

    def _c_away(self, user, arg):
        ts = self._ts()
        if (arg or user.away) and not self._rate(user):
            return
        if arg or user.away:
            user.away = arg[:256]
            user.away_time = self._clock()
            if arg:
                self._emit(user, f"{ts}You are marked as being away.\r")
                note = f"{ts}{user.display_name()}@{user.host} has gone away:\r    {arg}\r"
            else:
                self._emit(user, f"{ts}You are no longer marked as being away.\r")
                note = f"{ts}{user.display_name()}@{user.host} is back again.\r"
            for p in self._users.values():
                if p is not user and (p.verbose or set(p.channels) & set(user.channels)):
                    self._emit(p, note)
            self._lflood(hp.fmt('away', user.name, self.hostname, int(user.away_time), user.away))
        else:
            self._emit(user, f"{ts}Actually you were marked as being here :-)\r")

    def _c_me(self, user, arg):
        if not arg or not self._rate(user):
            return
        ch = self._channels.get(user.channel)
        if ch is not None and 'm' in ch.flags and not user.is_op(user.channel):
            self._emit(user, "*** This is a moderated channel. Only channel operators may write.\r")
            return
        self._send_to_channel(user, user.channel, f"*** {user.display_name()}@{user.host} {arg}", conversd=True)

    def _c_all(self, user, arg):
        if not arg or not self._rate(user):
            return
        for number in list(user.channels):
            ch = self._channels.get(number)
            if ch is not None and 'm' in ch.flags and not user.is_op(number):
                continue
            self._send_to_channel(user, number, arg)

    def _c_beep(self, user, arg):
        user.beep = not user.beep
        self._emit(user, f"{self._ts()}Beep mode {'enabled' if user.beep else 'disabled'}.\r")

    def _c_quit(self, user, arg):
        self._logout(user, f'"{arg[:252]}"' if arg else '/quit')

    def _c_channel(self, user, arg):
        ts = self._ts()
        if not arg:
            cnt = self.count_users(user.channel)
            self._emit(user, f"{ts}You are talking to channel {user.channel}. There are {cnt} users.\r")
            ch = self._channels.get(user.channel)
            if ch is not None:
                self._show_topic_short(user, ch)
            others = [n for n in user.channels if n != user.channel]
            if others:
                parts = []
                for n in others:
                    c = self.count_users(n)
                    parts.append(f" channel {n} (alone)" if c == 1 else f" channel {n} ({c} users)")
                self._emit(user, "*** Also attached:" + ','.join(parts) + ".\r")
            return
        new = self._parse_channel(arg.split()[0])
        if new is None or not 0 <= new <= texts.MAX_CHANNEL:
            self._emit(user, f"{ts}Channel numbers must be in the range 0..{texts.MAX_CHANNEL}.\r")
            return
        if new == user.channel:
            self._emit(user, f"{ts}Channel {new} is already default.\r")
            return
        ch = self._channels.get(new)
        joined = new in user.channels
        if ch is not None and 'p' in ch.flags and not joined and not user.sysop and user.invitation != new:
            self._emit(user, f"{ts}You need an invitation to join the private channel {new}.\r")
            self._channel_notice(new, f"{ts}{user.display_name()}@{user.host} try to join your privat channel.\r")
            return
        made_op = False
        if not joined:
            existed = ch is not None
            op = not existed or not self._has_op(new) or self._fixed_op(user, new)
            self._get_channel(new, create=True)
            user.channels[new] = op
            self._user_change(user, -1, new, user.pers)
            if op:
                self._lflood(hp.fmt('oper', 'conversd', new, user.name))
                made_op = True
            user.invitation = -1 if user.invitation == new else user.invitation
        user.channel = new
        cnt = self.count_users(new)
        msg = f"{ts}You are now talking to channel {new}. "
        msg += "You're alone.\r" if cnt == 1 else f"There are {cnt} users.\r"
        self._emit(user, msg)
        self._show_topic_short(user, self._channels[new])
        if made_op:
            self._emit(user, texts.op_text(ts, new))

    def _c_charset(self, user, arg):
        if arg:
            enc = CHARSETS.get(arg.split()[0].lower())
            if enc is None:
                self._emit(user, f"*** Unknown charset '{arg.split()[0]}'. Known: "
                                 f"{', '.join(sorted(set(CHARSETS)))}\r")
                return
            user.encoding = enc
        self._emit(user, f"*** Charset in/out is {user.encoding}.\r")

    def _c_hosts(self, user, arg):
        """ TNN /hosts: reachable destinations three per line; '#': all with rtt and link;
        <dest>: route to it (the hosts on the way answer with ROUT notices) """
        dest = arg.split()[0].lower() if arg.split() else ''
        dests = sorted(self._dests.values(), key=lambda x: x.name)
        if dest == '#':
            cells = []
            for d in dests:
                link = self._links.get(d.link_id)
                if d.rtt and link is not None:
                    cells.append(f"{d.name:<12.12} ({d.rev:<8.8}) {int(d.rtt):5d} ->{link.name:<6}")
                else:
                    cells.append(f"{d.name:<12.12}                0         ")
            self._emit(user, self._cells(cells, 2) or "*** No destinations.\r")
            return
        if dest:
            dest = hp.cut_name(dest)
            if not hp.host_ok(dest):
                self._emit(user, "*** no such host\r")
                return
            if not self._rate(user):
                return                  # a ROUT request travels the network: user flood limit
            d = self._dests.get(dest)
            link = self._links.get(d.link_id) if d is not None and d.rtt else None
            if link is None:
                self._emit(user, f"*** no route to {dest}\r")
                return
            self._emit(user, f"*** Host : {dest} ({d.rev:<8.8}) T={int(d.rtt)}s\r"
                             f"*** route: {self.hostname} ({link.rtt()}) {link.name} -> {dest}\r")
            if dest != link.host:
                self._lsend(link, hp.fmt('rout', dest, user.name, 99))
            return
        reachable = [d for d in dests if d.rtt]
        if not reachable:
            self._emit(user, f"*** Host: {self.hostname} (local)\r")
            return
        self._emit(user, self._cells([f"{d.name:<9.9} ({d.rev:<8.8}) {texts.duration_short(d.rtt):>3}"
                                      for d in reachable], 3))

    @staticmethod
    def _cells(cells: list, per_line: int) -> str:
        out = ''
        for i in range(0, len(cells), per_line):
            out += '   '.join(cells[i:i + per_line]).rstrip() + '\r'
        return out

    def _c_imsg(self, user, arg):
        to, _, text = arg.partition(' ')
        text = text.strip()
        if not text or not self._rate(user):
            return
        target = self.find_user(to)
        self._send_to_channel(user, user.channel, text, exclude=target)

    def _c_filter(self, user, arg):
        self._name_set(user, user.filter, arg, 'Filter')

    def _c_notify(self, user, arg):
        self._name_set(user, user.notify, arg, 'Notify')

    def _name_set(self, user, target: set, arg, label):
        """ '+call -call call' like TNN filter/notify """
        for word in arg.lower().split():
            if word.startswith('-'):
                target.discard(self.name_of(word[1:]))
            else:
                name = self.name_of(word.lstrip('+'))
                if name:
                    target.add(name)
        self._emit(user, f"*** {label}: {' '.join(sorted(target)) if target else '(none)'}\r")

    def _c_invite(self, user, arg):
        ts = self._ts()
        words = arg.split()
        if not words:
            return
        number = user.channel
        if len(words) > 1:
            number = self._parse_channel(words[1])
            if number is None or number not in user.channels:
                self._emit(user, f"{ts}You have not joined channel {words[1]}.\r")
                return
        target = self.find_user(words[0])
        if user.local_only and (target is None or isinstance(target, RemoteUser)):
            # web user on this host only (PRIO 42): no invitation leaves this host
            if target is None:
                self._emit(user, f"{ts}No such user: {words[0].lower()}.\r")
            else:
                self._emit(user, self._local_only_note(target))
            return
        if target is None and self._host_links():
            if self._rate(user):
                name = hp.cut_name(words[0].lower())
                self._lflood(hp.fmt('invi', user.name, name, number))
                self._emit(user, f"{ts}Invitation for {name} sent to the other hosts.\r")
            return
        if target is None:
            self._emit(user, f"{ts}No such user: {words[0].lower()}.\r")
            return
        if not self._rate(user):
            return
        if isinstance(target, RemoteUser):
            self._links_invite(user.name, target, number)
            self._emit(user, f"{ts}Invitation sent to {target.display_name()}@{target.host}.\r")
            return
        target.invitation = number
        self._emit(target, f"\a\a{ts}Message from {user.display_name()}@{user.host}:\r"
                           f"    Please join convers channel {number}.\r")
        self._emit(user, f"{ts}Invitation sent to {target.display_name()}@{target.host}.\r")

    def _c_links(self, user, arg):
        arg = arg.strip()
        if arg.startswith('@'):
            # TNN remote query: the host answers with conversd notices
            words = arg[1:].split()
            host = hp.cut_name(words[0].lower()) if words else ''
            if not host or host == self.hostname:
                arg = ''
            elif not hp.host_ok(host):
                self._emit(user, "*** no such host\r")
                return
            else:
                if not self._rate(user):
                    return              # the LINK request is flooded: user flood limit
                if not self._links:
                    self._emit(user, "*** No host links.\r")
                    return
                self._lflood(hp.fmt('link', user.name, host))
                self._emit(user, f"*** Request sent to {host}.\r")
                return
        if arg:
            if user.sysop:
                self._emit(user, "*** Host links are set up with CONV C at the node prompt.\r")
            else:
                self._emit(user, "You must be an operator to set up new links\r")
            return
        rows = self._links_rows(user.sysop)
        if len(rows) < 2:
            self._emit(user, "*** No host links.\r")
            return
        self._emit(user, '\r'.join(rows) + '\r')

    def _c_leave(self, user, arg):
        number = user.channel if not arg else self._parse_channel(arg.split()[0])
        if number is None or number not in user.channels:
            self._emit(user, f"{self._ts()}You have not joined channel {arg.split()[0] if arg else number}.\r")
            return
        if len(user.channels) == 1:
            self._c_quit(user, '')
            return
        del user.channels[number]
        self._drop_channel_if_empty(number)
        self._user_change(user, number, -1, '/leave')
        self._emit(user, f"{self._ts()}Left channel {number}.\r")
        if number == user.channel:
            user.channel = next(iter(user.channels))
            self._emit(user, f"{self._ts()}Default channel is now {user.channel}.\r")

    def _c_list(self, user, arg):
        """ /who [a|l|q|*|u <users>] (TNN, (X)NET; R75 converse interop F2); without an option the channel list """
        words = arg.split()
        opt = words[0].lower() if words else ''
        if opt in WHO_OPTIONS:
            self._emit(user, self._who_option(user, opt, words[1:]))
            return
        self._emit(user, self._list_text(user))

    def _who_channels(self, viewer, who) -> list:
        """ the channels of who as viewer may see them, as in the channel list: secret ones as '---', invisible
            ones left out (viewer on the channel or sysop: all) """
        out = []
        for number in who.channels:
            ch = self._channels.get(number)
            flags = ch.flags if ch is not None else ''
            if number in viewer.channels or viewer.sysop or not ('s' in flags or 'i' in flags):
                out.append(str(number))
            elif 'i' not in flags:
                out.append('---')
        return out

    def _who_users(self, viewer) -> list:
        """ (user, channel labels) of every user viewer may see, local first, then remote; sorted by name """
        rows = []
        for group in (self._users.values(), self._remote.values()):
            for u in sorted(group, key=lambda x: (x.name, getattr(x, 'host', ''))):
                seen = self._who_channels(viewer, u)
                if seen or not u.channels:
                    rows.append((u, seen))
        return rows

    def _who_option(self, viewer, opt: str, names) -> str:
        now = self._clock()
        if opt == 'q':
            out = ["Users\r"]
            line = ''
            for u, _seen in self._who_users(viewer):
                entry = f"{u.display_name()}@{u.host}"
                if line and len(line) + 1 + len(entry) > max(viewer.width, 40) - 1:
                    out.append(line + '\r')
                    line = ''
                line = f"{line} {entry}" if line else entry
            if line:
                out.append(line + '\r')
            return self._who_cut(out)
        if opt == 'a':
            rows = [(u, seen) for u, seen in self._who_users(viewer) if u.away]
            if not rows:
                return "*** Nobody is away.\r"
            out = [f"{u.display_name() + '@' + u.host:<28.28} {texts.ts(u.away_time, now)} {u.away}\r"
                   for u, _seen in rows]
            return self._who_cut(["User@Host                    Since  Away\r"] + out)
        if opt == 'l':
            out = ["User         Host         Via          Chan.  Login  Queue    RX    TX\r"]
            for u, seen in self._who_users(viewer):
                link = self._links.get(getattr(u, 'link_id', None))
                via = (link.name or '?') if link is not None else '-'
                rx = str(getattr(u, 'lines_rx', '')) if hasattr(u, 'lines_rx') else '-'
                tx = str(getattr(u, 'lines_tx', '')) if hasattr(u, 'lines_tx') else '-'
                out.append(f"{u.display_name():<12.12} {u.host:<12.12} {via:<12.12} {','.join(seen) or '-':<6.6}"
                           f"{texts.ts(u.login_time, now)} {'-':>6} {rx:>5.5} {tx:>5.5}\r")
            return self._who_cut(out)
        if opt == '*':
            number = viewer.channel
            out = [f"Channel {number}\r"]
            for u in sorted(self._members(number), key=lambda x: x.name):
                last = getattr(u, 'last_input', None)
                idle = texts.fmt_idle(now - last) if last else '   -'
                mark = '!' if u.sysop else ('@' if u.channels.get(number) else '')
                mark += 'G' if u.away else ''
                out.append(f"{u.display_name() + ('(' + mark + ')' if mark else ''):<20.20} {u.host:<12.12} "
                           f"{idle} {u.pers}\r")
            return self._who_cut(out)
        # 'u <users>'
        if not names:
            return "*** Usage: /who u <user> [<user> ...]\r"
        out = []
        for name in names[:WHO_U_MAX]:
            name = name.lower()
            found = [(u, seen) for u, seen in self._who_users(viewer)
                     if u.name == name or (u.nick and u.nick.lower() == name)]
            if not found:
                out.append(f"*** No such user: {name}.\r")
            for u, seen in found:
                out.append(f"*** {u.display_name()}@{u.host}: channels {','.join(seen) or '-'}, "
                           f"login{texts.ts(u.login_time, now)}\r")
                if u.pers:
                    out.append(f"    {u.pers}\r")
                if u.away:
                    out.append(f"    away: {u.away}\r")
        return self._who_cut(out)

    @staticmethod
    def _who_cut(lines) -> str:
        """ at most WHO_LINES_MAX lines (a big converse: see TW-P147-6), then how many are left out """
        if len(lines) <= WHO_LINES_MAX:
            return ''.join(lines)
        return ''.join(lines[:WHO_LINES_MAX]) + f"*** {len(lines) - WHO_LINES_MAX} more lines not shown.\r"

    def _list_text(self, user) -> str:
        """ TNN /who (list_command); user only decides what hidden channels it may see """
        out = "Channel Flags  Topic\r        Users\r"
        width = max(user.width, 40)
        for number in sorted(self._channels):
            ch = self._channels[number]
            ison = number in user.channels
            hide = (1 if 's' in ch.flags else 0) | (2 if 'i' in ch.flags else 0)
            flags = texts.flags_str(ch.flags)
            if not hide or ison or user.sysop:
                if not ch.flags and not ch.topic:
                    line = f"{number:7d}"
                else:
                    line = f"{number:7d} {flags:<6.6} {ch.topic}\r       "
            elif hide == 1:
                line = f"------- {flags:<6.6} {ch.topic}\r       "
            else:
                continue
            n = 9
            for p in self._members(number):
                mark = '!' if p.sysop else ('@' if p.channels.get(number) else '')
                mark += 'G' if p.away else ''
                entry = f" {p.display_name()}" + (f"({mark})" if mark else '')
                tag = getattr(p, 'tag', '')      # local users only: '(web)' (PRIO 42)
                if tag:
                    entry += f"({tag})"
                if n > width - 12:
                    line += "\r       "
                    n = 9
                line += entry
                n += len(entry)
            out += line + '\r'
        return out

    def _c_msg(self, user, arg):
        to, _, text = arg.partition(' ')
        text = text.strip()
        if not text:
            return
        if not self._rate(user):
            return
        ts = self._ts()
        if to.startswith('#'):
            number = self._parse_channel(to)
            if number is None or number not in user.channels:
                self._emit(user, f"{ts}You have not joined channel {to[1:]}.\r")
                return
            ch = self._channels.get(number)
            if ch is not None and 'm' in ch.flags and not user.is_op(number):
                self._emit(user, "*** This is a moderated channel. Only channel operators may write.\r")
                return
            self._send_to_channel(user, number, text)
            return
        target = self.find_user(to)
        if target is None:
            self._emit(user, f"{ts}No such user: {to.lower()}.\r")
            return
        if target.away:
            self._emit(user, f"{ts}{to.lower()} is away: {target.away}\r")
        self._send_to_user(user, target, text)

    def _c_mode(self, user, arg):
        """ /mode [channel] <+|-><flags>  or  /mode [channel] +o <user> """
        ts = self._ts()
        words = arg.split()
        number = user.channel
        if words and self._parse_channel(words[0]) is not None and not words[0].startswith(('+', '-')):
            number = self._parse_channel(words.pop(0))
        ch = self._channels.get(number)
        if ch is None:
            self._emit(user, f"{ts}Channel channel {number} non existent.\r")
            return
        if not words:
            self._emit(user, f"{ts}Flags of channel {number}: {texts.flags_str(ch.flags) or '(none)'}\r")
            return
        if not user.is_op(number):
            self._emit(user, f"{ts}You are not an operator.\r")
            return
        spec, rest = words[0], words[1:]
        sign = '+'
        changed = False
        for c in spec.lower():
            if c in '+-':
                sign = c
            elif c == 'o':
                for name in rest:
                    target = self.find_user(name)
                    if target is not None and number in target.channels:
                        # Channel op only; never a global operator (TNN bug '+o' -> OPER -1)
                        target.channels[number] = sign == '+'
                        self._channel_notice(number, f"{ts}{target.display_name()}@{target.host} "
                                                     f"is {'now' if sign == '+' else 'no longer'} "
                                                     f"a channel operator.\r")
                        if sign == '+':
                            self._lflood(hp.fmt('oper', user.name, number, target.name))
            elif c in 'sptiml':
                if number == 0:
                    continue    # TNN: no flags on channel 0
                if sign == '+' and c not in ch.flags:
                    ch.flags.add(c)
                    changed = True
                elif sign == '-' and c in ch.flags:
                    ch.flags.discard(c)
                    changed = True
        if changed:
            self._channel_notice(number, f"{ts}{user.display_name()}@{user.host} set mode of channel "
                                         f"{number} to {texts.flags_str(ch.flags) or '-'}.\r")
            self._lflood(self._mode_line(number, ch.flags))

    def _c_nick(self, user, arg):
        nick = arg.split()[0] if arg else ''
        if not nick:
            self._emit(user, f"*** Your nickname is {user.nick or '(none)'}.\r")
            return
        nick = pers_clean(nick, NAME_MAX)
        if not nick:
            self._emit(user, f"*** Your nickname is {user.nick or '(none)'}.\r")
            return
        other = self.find_user(nick)
        if other is None and self.name_of(nick) != nick.lower():
            other = self.find_login(self.name_of(nick))     # 'md2bbb-3' is md2bbb as well
        if other is not None and other is not user:
            self._emit(user, f"*** Nickname {nick} is already in use.\r")
            return
        user.nick = nick
        self.pers_store.set_local(user.name, nick=nick, nick_max=NAME_MAX)
        self._emit(user, f"*** Nickname set up: {nick}\r")
        self._links_nick(user)

    def _c_nonick(self, user, arg):
        user.nick = ''
        self.pers_store.set_local(user.name, nick='')
        self._emit(user, "*** Nickname removed.\r")

    def _c_pers(self, user, arg):
        ts = self._ts()
        if not arg:
            if not user.pers:
                self._emit(user, "*** No personal text to save.\r")
                return
            self._emit(user, f"{ts}Personal text and data saved.\r")
            return
        if not self._rate(user):
            return
        if arg == '@':
            user.pers = ''
            self._emit(user, f"{ts}Personal text deleted.\r")
        else:
            user.pers = pers_clean(arg, PERS_MAX)
            self._emit(user, f"{ts}Personal text and data set.\r")
        self.pers_store.set_local(user.name, pers=user.pers, pers_max=PERS_MAX)
        self._user_change(user, user.channel, user.channel, user.pers or '@')

    def _c_prompt(self, user, arg):
        self._emit(user, "*** Prompts are not supported by PoPT-Converse.\r")

    def _c_query(self, user, arg):
        ts = self._ts()
        name = arg.split()[0].lower() if arg else ''
        if not name:
            if user.query:
                self._emit(user, f"{ts}Ending private conversation with {user.query}.\r")
                user.query = ''
            else:
                self._emit(user, f"{ts}You are not in a private conversation.\r")
            return
        if self.find_user(name) is None:
            self._emit(user, f"{ts}No such user: {name}.\r")
            return
        user.query = name
        self._emit(user, f"{ts}Starting private conversation with {name}.\r")

    def _c_restart(self, user, arg):
        """ TNN /restart (sysop): unlock the partners and dial again """
        hook = getattr(self, 'restart_hook', None)
        if not callable(hook):
            self._emit(user, "*** No host links.\r")
            return
        try:
            hook()              # lock order engine -> facade, allowed (see engine.partner_rows)
        except Exception as ex:
            logger.warning(f"Converse: /restart failed: {ex}")
            self._emit(user, "*** Restart failed.\r")
            return
        self._audit_later('conv_restart', user.name)
        self._emit(user, "*** Host links restarted.\r")

    def _c_topic(self, user, arg):
        ts = self._ts()
        number = user.channel
        topic = arg
        if topic.startswith('#'):
            first, _, topic = topic[1:].strip().partition(' ')
            number = self._parse_channel(first)
            topic = topic.strip()
        if topic == ':':
            topic = '@'
        elif topic.startswith(':'):
            topic = topic[1:]
        ch = self._channels.get(number) if number is not None else None
        if ch is None:
            self._emit(user, f"{ts}Channel channel {number} non existent.\r")
            return
        if not topic:
            if ch.topic:
                self._emit(user, f"{ts}Current channel topic on channel {number} from {ch.topic_by} "
                                 f"({texts.ts(ch.topic_time, self._clock())}) is\r               {ch.topic}\r")
            else:
                self._emit(user, f"{ts}No current channel topic on channel {number}.\r")
            return
        if number not in user.channels or ('t' in ch.flags and not user.is_op(number)):
            self._emit(user, f"{ts}You are not an operator.\r")
            return
        when = max(int(self._clock()), int(ch.topic_time) + 1)
        if topic == '@':
            ch.set_topic('', '', when)
            self._emit(user, f"{ts}Channel topic on channel {number} removed.\r")
            note = f"{ts}{user.display_name()}@{user.host} removed the topic of {self._chan_label(number)}.\r"
        else:
            ch.set_topic(topic[:TOPIC_MAX], user.name, when)
            self._emit(user, f"{ts}Channel topic set on channel {number} from {user.name} "
                             f"({texts.ts(ch.topic_time, self._clock())}).\r")
            note = f"{ts}{user.display_name()}@{user.host} set the topic of {self._chan_label(number)}:\r" \
                   f"    {ch.topic}\r"
        self._channel_notice(number, note, exclude=user)
        self._lflood(hp.fmt('topi', user.name, self.hostname, when, number, ch.topic))

    def _c_name(self, user, arg):
        """ /name <call> [channel]: login line of conversd clients (TNN). The user is logged in
            already and keeps his name; only the channel is changed, like /join """
        words = arg.split()
        self._c_channel(user, words[1] if len(words) > 1 else '')

    def _c_cstat(self, user, arg):
        """ TNN /cstat: /links and /hosts in one; '/cstat #' only the destinations with rtt """
        if arg.split()[:1] == ['#']:
            self._c_hosts(user, '#')
            return
        self._c_links(user, '')
        self._c_hosts(user, '')

    _HOSTNAME_REASONS = {
        'bad name':   "*** The hostname must have 4 to 9 characters a-z 0-9 . -\r",
        'links open': "*** Not while host links are open (the name is their identity).\r",
        'fixed name': "*** The hostname is fixed for this converse.\r",
    }

    def _c_hostname(self, user, arg):
        """ TNN /hostname: shows the converse host name; the sysop sets it ('-' = node call).
        Unlike TNN only the sysop may change it (TNN complains and changes it anyway). """
        if not arg:
            self._emit(user, f"*** Hostname is {self.hostname or '-'}.\r")
            return
        if not user.sysop:
            self._emit(user, "*** You must be an operator!\r")
            return
        hook = getattr(self, 'hostname_hook', None)
        if not callable(hook):
            self._emit(user, "*** The hostname cannot be changed here.\r")
            return
        try:
            ok, text = hook(arg.split()[0])     # lock order engine -> facade, like /restart
        except Exception as ex:
            logger.warning(f"Converse: /hostname failed: {ex}")
            ok, text = False, ''
        if ok:
            self._emit(user, f"*** Convers hostname changed to {self.hostname}.\r")
        else:
            self._emit(user, self._HOSTNAME_REASONS.get(text, "*** Hostname not changed.\r"))

    def _c_sysinfo(self, user, arg):
        """ TNN /sysinfo: version, the system text of the sysop (help page SYSI, own text in
        data/userdata/help/<lang>/converse/sysi.txt) and the run time """
        self._c_version(user, '')
        provider = getattr(self, 'help_provider', None)
        text = ''
        if callable(provider):
            try:
                text = provider('sysinfo', user) or ''
            except Exception as ex:
                logger.debug(f"Converse: system text not available: {ex}")
        if text:
            self._emit(user, text if text.endswith('\r') else text + '\r')
        self._c_uptime(user, '')

    def _c_uptime(self, user, arg):
        self._emit(user, f"*** {self.hostname} is up for {texts.duration(self._clock() - self.start_time)}.\r")

    def _c_verbose(self, user, arg):
        user.verbose = not user.verbose
        self._emit(user, f"*** Verbose mode {'enabled' if user.verbose else 'disabled'}.\r")

    def _c_version(self, user, arg):
        self._emit(user, f"*** PoPT-Converse {self.version} (conversd Ping-Pong compatible)\r")

    def _c_width(self, user, arg):
        if arg:
            try:
                width = int(arg.split()[0])
            except ValueError:
                width = 0
            if not 32 <= width <= 255:
                self._emit(user, "*** Width must be in the range 32..255.\r")
                return
            user.width = width
        self._emit(user, f"*** Screen width is {user.width}.\r")

    def _c_wall(self, user, arg):
        if not arg:
            return
        line = f"{self._ts()}Message from the sysop {user.display_name()}@{user.host}:\r    {arg}\r"
        for p in self._users.values():
            self._emit(p, line)
        # the text is a user text: only its length goes into the audit
        self._audit_later('conv_wall', user.name, length=len(arg), users=len(self._users))

    ##########################################################
    # Protection of the host network (PRIO 56 S3, sysop only)
    _BAN_USAGE = "*** Usage: /ban host|call|channel <name> [minutes] [reason]\r"

    def _c_ban(self, user, arg):
        """ /ban host|call|channel <name> [minutes] [reason]: 0 or no minutes = no end """
        words = arg.split(None, 3)
        if len(words) < 2 or words[0].lower() not in ('host', 'call', 'channel'):
            self._emit(user, self._BAN_USAGE)
            return
        minutes, reason = 0, ''
        if len(words) > 2:
            if words[2].isdigit():
                minutes = min(int(words[2]), 525600)
                reason = words[3] if len(words) > 3 else ''
            else:
                reason = ' '.join(words[2:])
        ok, text = self._ban_call(words[0].lower(), words[1], reason, minutes, True, who=user.call)
        if ok:
            end = f" for {minutes} min" if minutes else ''
            self._emit(user, f"*** Ban of {words[0].lower()} {text} set{end}.\r")
        else:
            self._emit(user, f"*** Ban not set ({text}).\r")

    def _c_unban(self, user, arg):
        words = arg.split()
        if len(words) < 2 or words[0].lower() not in ('host', 'call', 'channel'):
            self._emit(user, "*** Usage: /unban host|call|channel <name>\r")
            return
        ok, text = self._ban_call(words[0].lower(), words[1], '', 0, False, who=user.call)
        self._emit(user, f"*** Ban of {words[0].lower()} {text} lifted.\r" if ok
                   else f"*** No ban lifted ({text}).\r")

    def _ban_call(self, kind, value, reason, minutes, on, who='') -> tuple:
        try:
            return self.ban_set(kind, value, reason, minutes, on, who=who)
        except Exception as ex:
            logger.warning(f"Converse: /ban failed: {ex}")
            return False, 'error'

    def _c_bans(self, user, arg):
        now = self._clock()
        bans = self.guard.bans(now)
        if not bans:
            self._emit(user, "*** No bans.\r")
            return
        lines = [f"Kind     Name            End    Reason"]
        for b in bans:
            end = f"{max(1, int((b['until'] - now) // 60))}m" if b['until'] else '-'
            lines.append(f"{b['kind']:<8} {b['value']:<15} {end:>6} {b['reason']}")
        self._emit(user, '\r'.join(lines) + '\r')

    def _c_drops(self, user, arg):
        """ /drops [n]: the newest lines the protection dropped (time, link, origin, command,
        reason; never the text) """
        count = int(arg) if arg.isdigit() else 20
        drops = self.guard.drops(min(max(count, 1), 100))
        counts = self.guard.counts
        lines = [f"*** Dropped: {counts['rate']} rate, {counts['ban']} ban, {counts['filter']} filter; "
                 f"{counts['counted']} counted only."]
        for d in drops:
            when = time.strftime('%H:%M:%S', time.localtime(d['time']))
            who = f"{d['user'] or '?'}@{d['origin'] or '?'}"
            lines.append(f"{when} {d['dir']:<3} {d['link'][:15]:<15} {who[:31]:<31} {d['cmd']:<4} {d['reason']}")
        self._emit(user, '\r'.join(lines) + '\r')
