""" Sysop console of the converse (N118, converse diagnosis window): admins, fixed channel operators,
kick, PING now and the commands the window sends. Mixin of ConverseEngine, runs under the engine lock.

- Admins (only this host): converse operator rights like a node sysop, set by the sysop only.
  Never sent to other hosts; foreign operators (OPER -1) still give no rights here. Only for a login
  with a proven call (may_admin): never a bridge, web user or telnet guest (SECURITY>CONVERSE-12).
- Fixed channel operators (call, channel): +o when the call joins that channel (OPER to the links,
  like /mode +o today).
- console(): a window button runs the same command code as the sysop's /-command, as a hidden
  operator that is no user (not in /who, gets no channel lines). Only CONSOLE_COMMANDS.
"""
from converse import hostproto as hp
from converse.hostlink import ST_UNKNOWN
from converse.session import LocalUser

ADMINS_MAX  = 20
CHANOPS_MAX = 50
# window buttons -> converse commands; nothing else runs from the console
CONSOLE_COMMANDS = ('topic', 'mode', 'invite', 'wall', 'ban', 'unban', 'say')


class _Reply:
    """ Sink of the console operator: collects its replies for the window's status line """

    def __init__(self):
        self.data = []

    def __call__(self, data: bytes):
        self.data.append(bytes(data))

    def text(self) -> str:
        return b''.join(self.data).decode('utf-8', 'replace')


class ConverseConsole:

    def _console_init(self):
        self.admins  = set()        # names (lower case, no SSID)
        self.chanops = set()        # (name, channel)

    ##########################################################
    # Admins and fixed channel operators
    def set_roles(self, admins=(), chanops=(), needs_sys: bool = False):
        """ From the converse settings. Logged-in users get or lose the admin rights at once;
        needs_sys (admin_needs_sys): users without the SYS login lose them """
        new_admins = {self.name_of(a) for a in admins if self.name_of(a)}
        new_ops = set()
        for item in chanops:
            try:
                name, channel = self.name_of(item[0]), int(item[1])
            except (TypeError, ValueError, IndexError):
                continue
            if name and 0 <= channel:
                new_ops.add((name, channel))
        with self._lock:
            self.admins = set(sorted(new_admins)[:ADMINS_MAX])
            self.chanops = set(sorted(new_ops)[:CHANOPS_MAX])
            for user in self._users.values():
                if needs_sys and not user.node_sysop:
                    user.may_admin = False
                user.sysop = user.node_sysop or (getattr(user, 'may_admin', False) is True
                                                 and user.name in self.admins)
        self._flush()

    def _is_admin(self, name: str) -> bool:
        return name in self.admins

    def _fixed_op(self, user, channel: int) -> bool:
        """ fixed channel operator: like the admin list only with a proven call (may_admin) or the node
        sysop - a claimed call over a bridge, AXIP or Telnet gets no +o (SECURITY R42 diff check, MUSS 1) """
        if not (getattr(user, 'may_admin', False) is True or getattr(user, 'node_sysop', False) is True):
            return False
        return (user.name, channel) in self.chanops

    ##########################################################
    # Window actions
    def kick(self, name: str, reason: str = '', by: str = 'sysop'):
        """ Removes a LOCAL user (USER -1 to the links). Returns the user's handle (the frontend
        disconnects it) or None """
        name = self.name_of(name)
        with self._lock:
            user = self.find_login(name)
            if user is None or not isinstance(user, LocalUser):
                return None
            why = (reason or '').strip()[:80]
            self._emit(user, f"*** You were removed from the convers by {by}"
                             + (f": {why}" if why else '') + ".\r")
            self._logout(user, f"/kick {by}" + (f" {why}" if why else ''))
            handle = user.handle
        self._flush()
        return handle

    def link_ping(self, link_id) -> bool:
        """ PING on this link now instead of on its schedule """
        with self._lock:
            link = self._links.get(link_id)
            if link is None or link.state == ST_UNKNOWN:
                return False
            now = self._clock()
            self._lsend(link, hp.fmt('ping'))
            link.test_wait = now
            link.test_next = now + 600
        self._flush()
        return True

    def console(self, op_call: str, line: str) -> (bool, str):
        """ One command of the window as the sysop op_call: 'topic 5 text', 'mode 5 +t',
        'invite md2bbb 5', 'wall text', 'ban …', 'unban …', 'say 5 text' (a line to channel 5).
        Returns (ok, reply text of the engine) """
        word, _, rest = str(line or '').strip().partition(' ')
        word = word.lower()
        if word not in CONSOLE_COMMANDS:
            return False, f"*** Not allowed here: {word}\r"
        name = self.name_of(op_call) or 'sysop'
        reply = _Reply()
        with self._lock:
            op = LocalUser(object(), name, str(op_call or name), self.hostname, reply, 'utf-8', True,
                           self._clock())
            op.node_sysop = True
            channel = None
            if word in ('topic', 'mode', 'say'):
                first, _, rest2 = rest.strip().partition(' ')
                channel = self._parse_channel(first)
                if channel is None or channel not in self._channels:
                    return False, f"*** Channel {first} non existent.\r"
                rest = rest2
                op.channels[channel] = True
                op.channel = channel
            elif word == 'invite':
                # 'invite <name> <channel>': like /invite of a member of that channel (_c_invite asks for it);
                # op is never logged in, so it is in the channel for this one command only
                words = rest.split()
                if len(words) != 2:
                    return False, "*** Usage: invite <name> <channel>\r"
                channel = self._parse_channel(words[1])
                if channel is None or channel not in self._channels:
                    return False, f"*** Channel {words[1]} non existent.\r"
                op.channels[channel] = True
                op.channel = channel
            if word == 'say':
                if not rest.strip():
                    return False, ''
                # like /wall, but to one channel and its hosts: a CMSG from the sysop
                self._send_to_channel(op, channel, rest)
            else:
                getattr(self, '_c_' + word)(op, rest)
        self._flush()           # the replies to op go to its sink like those of a user
        return True, reply.text()
