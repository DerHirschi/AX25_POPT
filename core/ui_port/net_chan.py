"""
PRIO 108 (N196, DEV-Core/berichte/SKIZZE_PRIO108_OPERATOR_QSO.md, SECURITY>CORE-106): a remote GUI client below
admin (operator) works QSOs - but only on its own connections. One rule for reading (query qso, the bus events
with a channel) and writing (chan.* with commands.check_writable), checked at EVERY access (never cached: the
CLI state changes during a session):

    net_chan_refusal(core, rec, conn, ch_id) -> ''  free, else why not (for the audit). Fail closed.

Free is only (an allow-list, everything else is closed):
  1. own build: the connection carries built_by_client == 'account:<ACCOUNT>' (chan.connect of this account), or
  2. incoming to the account call: is_incoming_conn, the called station (my_call_str, exact with SSID) is a
     station of this port, its base call is the account's, and its CLI type is USER or NO-CLI.
Always closed, also for 1 and 2: service channels, NET/ROM L4 and local links, node interlinks (is_link, l3_link),
forward (bbs_connection, Task: FWD), a pipe or app binding, a PRP handshake, every sysop login (also one still
running or the remote SYS), a station type other than USER/NO-CLI, and a peer with CLI rights above a plain
user level (PLAIN_PEER_LEVELS).

Limits against flooding the band (KOORDINATION F4, constants on purpose - no setting): per account a token bucket
for the bytes of chan.send, actions per minute for every channel command, and a cap on bytes not sent yet per
connection. Admin and local clients are not touched (N172).
Tk-free (Python >= 3.8).
"""
import logging
import re
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

# KOORDINATION F4 (27.12.): values decided for the release, constants with their reason - no setting
NET_SEND_BYTES_S = 256          # bytes/s of chan.send per account: about 2 kbit/s, more than 1200 Bd carries
NET_SEND_BURST = 2048           # bytes at once (a longer text pasted into the input field)
NET_ACTIONS_PER_MIN = 30        # channel commands per minute per account (send, disconnect, setters ...)
NET_TX_PENDING_MAX = 4096       # bytes not sent yet per connection (SECURITY>CORE-106 SOLL 8): else the send
                                # buffer fills on 1200 Bd and a disconnect takes minutes
NET_LINKHOLDER_MIN_MIN = 10     # minutes: the shortest link holder interval from the net (SOLL 8)
NET_MAX_CONNS = 3               # connections an account builds from the net at the same time (c)

USER_CLI_TYPES = frozenset({'USER', 'NO-CLI'})      # CLI_TYP_SYSOP, CLI_TYP_NO_CLI (test: against cfg.constant)
PLAIN_PEER_LEVELS = frozenset({'guest', 'minimal', 'telnet_guest', 'basic'})    # SOLL 5: no privileged output

_CALL = re.compile(r'[A-Z0-9]{1,6}')
NOT_READABLE = 'channel not readable'


def base_call(call) -> str:
    """ THE normalizer (SECURITY>CORE-106 SOLL 3 a): 'md1abc-7 ' -> 'MD1ABC'; '' for anything not a call """
    try:
        text = str(call or '').strip().upper()
        base, _sep, ssid = text.partition('-')
        if not _CALL.fullmatch(base):
            return ''
        if _sep and not (ssid.isdigit() and 0 <= int(ssid) <= 15):
            return ''
        return base
    except Exception:       # noqa: BLE001  fail closed
        return ''


def exact_call(call) -> str:
    """ 'md1abc-0' -> 'MD1ABC', 'md1abc-7' -> 'MD1ABC-7'; '' for anything not a call """
    base = base_call(call)
    if not base:
        return ''
    ssid = str(call).strip().upper().partition('-')[2]
    return base if not ssid or int(ssid) == 0 else f'{base}-{int(ssid)}'


def account_key(account) -> str:
    """ the one owner key of a login account: 'account:<BASE CALL>' - every SSID of a login is the same account
    (SECURITY>CORE-106 SOLL 1: the connection limit and the buckets count per base call); '' for no valid call """
    base = base_call(account)
    return f'account:{base}' if base else ''


def net_below_admin(rec) -> bool:
    """ the client came over the net with a role below admin (unknown or broken: True - the strict rule) """
    try:
        from core.ui_port.roles import rank
        return rec is None or rec.origin != 'local' and rank(rec.role) < rank('admin')
    except Exception:       # noqa: BLE001  fail closed
        return True


def client_rec(core, client):
    try:
        from core.ui_port.clients import registry
        return registry(core).get(client)
    except Exception:       # noqa: BLE001  unknown client
        return None


def _port_station(core, conn) -> str:
    """ conn.my_call_str if it is a station of conn's port (exact, with SSID - SOLL 3 b), else '' """
    me = exact_call(getattr(conn, 'my_call_str', ''))
    if not me:
        return ''
    calls = core.api.get_stat_calls_fm_port(getattr(conn, 'port_id', None))
    own = {exact_call(c) for c in (calls if isinstance(calls, (list, tuple, set)) else ())}
    return me if me in own else ''


def _peer_level(conn) -> str:
    """ the CLI rights level of the other station as the CLI gives it ('' unknown: closed); a dict of own rights
    is 'custom' (closed) """
    from UserDB import rights_manager as rm
    fixed = rm.fixed_rights_level(conn)
    if fixed:
        return str(fixed)
    cli = getattr(conn, 'cli', None)
    unproven = getattr(cli, 'conn_call_unproven', None)
    if callable(unproven) and unproven():
        from cfg.popt_config import POPT_CFG
        return str(POPT_CFG.global_rights.get('default_level', 'basic') or 'basic')
    call = str(getattr(conn, 'to_call_str', '') or '')
    if not base_call(call):
        return ''
    db = rm._default_db()                                   # noqa: SLF001  the rights tab's own way
    entry = db.get_entry(call, add_new=False)
    rights = rm._effective(db, call, rm._explicit_rights(entry))      # noqa: SLF001  (inherited: the base call)
    return rights if isinstance(rights, str) else 'custom'


def _closed_kind(conn) -> str:
    """ why the connection is no QSO of a user at all ('' if it may be one) """
    from ax25.ax25_netrom.l4_session import NetRomL4Session
    if isinstance(conn, NetRomL4Session):
        return 'node session'
    if getattr(conn, 'is_link', False) is not False or getattr(conn, 'l3_link', None) is not None:
        return 'node link'
    if getattr(conn, 'LINK_Connection', None) is not None:
        return 'linked connection'
    if getattr(conn, 'bbs_connection', None) is not None or getattr(conn, 'cli_type', '') == 'Task: FWD':
        return 'forward'
    if getattr(conn, 'pipe', None) is not None or getattr(conn, 'app_bind', None) is not None:
        return 'pipe'
    if getattr(conn, 'ft_obj', None) is not None:
        return 'file transfer'
    from prp.prp_station_view import link_prp
    prp = link_prp(conn)
    if prp is not None and (prp.is_handshake or prp.is_handshake_pending):
        return 'prp'
    return ''


def _sysop_lock(conn) -> str:
    cli = getattr(conn, 'cli', None)
    if getattr(cli, 'sysop_priv', False) is not False:
        return 'sysop login'
    if getattr(cli, '_sys_login', None) is not None:
        return 'sysop login running'
    if getattr(getattr(cli, '_BaycomAuth_srv', None), 'is_auth', False) is not False:
        return 'remote sysop login'
    return ''


def net_chan_refusal(core, rec, conn, ch_id) -> str:
    """ '' if the net client below admin (rec) may read and use the connection on ch_id, else why not """
    try:
        from cfg.constant import SERVICE_CH_START
        account = base_call(getattr(rec, 'account', ''))
        if not account:
            return 'no account'
        if type(ch_id) is not int or not 0 < ch_id < SERVICE_CH_START:
            return 'service channel'
        if conn is None:
            return 'no connection'
        why = _closed_kind(conn) or _sysop_lock(conn)
        if why:
            return why
        cli_type = str(getattr(conn, 'cli_type', '') or 'NO-CLI')
        cli_name = getattr(getattr(conn, 'cli', None), 'cli_name', None)
        # SOLL 4: the station's type and the CLI running now (CONV switches conn.cli, not conn.cli_type)
        if cli_type not in USER_CLI_TYPES or (cli_name is not None and str(cli_name) not in USER_CLI_TYPES):
            return 'station type'
        if _peer_level(conn) not in PLAIN_PEER_LEVELS:
            return 'peer rights'
        if getattr(conn, 'built_by_client', '') == account_key(rec.account):
            return ''
        if getattr(conn, 'is_incoming_conn', False) is True:
            me = _port_station(core, conn)
            if me and base_call(me) == account:
                return ''
            return 'incoming to another station'
        return 'not your connection'
    except Exception as ex:     # noqa: BLE001  fail closed
        log_throttled(logger, logging.WARNING, ('net_chan_refusal',),
                      f'UI port: channel rule failed, closed: {ex!r}')
        return 'check failed'


def readable(core, client, ch_id) -> bool:
    """ the bus (events.Subscription) and the query qso: may this client see channel ch_id now """
    rec = client_rec(core, client)
    if not net_below_admin(rec):
        return True
    try:
        conn = core.get_all_connections().get(ch_id)
    except Exception:       # noqa: BLE001  fail closed
        return False
    return net_chan_refusal(core, rec, conn, ch_id) == ''


# ------------------------------------------------------------------ c) chan.connect from the net
CONNECT_OWN_CALL = 'own call: only your account call'
CONNECT_PORT = 'own call: not a station of this port'
CONNECT_TYPE = 'own call: station type'
CONNECT_MAX = 'too many connections'
CONNECT_LOCAL = 'local connect: not from the net'
CONNECT_AXIP = 'AXIP address: only the known one of the destination'


def own_conns(core, account: str) -> int:
    """ connections the account built (built_by_client == 'account:<CALL>'), also those still connecting """
    key = account_key(account)
    if not key:
        return NET_MAX_CONNS             # fail closed: counts as full
    return sum(1 for conn in core.get_all_connections().values()
               if getattr(conn, 'built_by_client', None) == key)


def connect_refusal(core, rec, ch_id, own_call, port_id, local=False, dest_call='', axip_host='', axip_port=0) -> str:
    """ '' when a net client below admin may build this connection, else the reason (sketch c, SOLL 7). The switch
    gui.remote_system, own_call exact with its SSID a station of that port with the account's base call and a user
    station type, no local connect, a free (not service) channel number, at most NET_MAX_CONNS own connections; an
    AXIP address only the one PoPT knows for the destination (no datagrams from the net to any address). Fail closed """
    try:
        from core.ui_port.net_admin import REMOTE_SYSTEM_TEXT, remote_system_on
        account = base_call(getattr(rec, 'account', '') if rec is not None else '')
        if not account:
            return 'no account'
        if not remote_system_on():
            return REMOTE_SYSTEM_TEXT
        if local:
            return CONNECT_LOCAL
        from cfg.constant import SERVICE_CH_START
        if not isinstance(ch_id, int) or not 0 < ch_id < SERVICE_CH_START:
            return 'service channel'
        own = exact_call(own_call)
        if not own or base_call(own) != account:
            return CONNECT_OWN_CALL
        stations = {exact_call(c) for c in (core.api.get_stat_calls_fm_port(port_id) or ())}
        if own not in stations:
            return CONNECT_PORT
        from cfg.popt_config import POPT_CFG
        cli = str((POPT_CFG.get_stat_CFG_fm_call(own) or {}).get('stat_parm_cli', 'NO-CLI') or 'NO-CLI').upper()
        if cli not in USER_CLI_TYPES:
            return CONNECT_TYPE
        if own_conns(core, account) >= NET_MAX_CONNS:
            return CONNECT_MAX
        if axip_host or axip_port:
            host, port = core.get_MH.get_AXIP_fm_DB_MH(dest_call)
            if not host or (str(host), int(port or 0)) != (str(axip_host), int(axip_port)):
                return CONNECT_AXIP
        return ''
    except Exception as ex:     # noqa: BLE001  fail closed: no connect
        log_throttled(logger, logging.WARNING, ('net_chan_connect',), f'net chan: connect check failed: {ex!r}')
        return 'check failed'


# ------------------------------------------------------------------ limits (per account)
class _Bucket:
    def __init__(self, rate: float, burst: float, clock=time.monotonic):
        self.rate, self.burst, self._clock = float(rate), float(burst), clock
        self._have = {}                 # key -> (tokens, time)
        self._lock = threading.Lock()

    def take(self, key, n: float) -> bool:
        now = self._clock()
        with self._lock:
            have, then = self._have.get(key, (self.burst, now))
            have = min(self.burst, have + (now - then) * self.rate)
            if n > have:
                self._have[key] = (have, now)
                return False
            self._have[key] = (have - n, now)
            if len(self._have) > 1000:          # accounts that left: drop the full ones
                for k in [k for k, (t, _) in self._have.items() if t >= self.burst][:500]:
                    self._have.pop(k, None)
            return True

    def wait_s(self, key, n: float) -> float:
        """ seconds until n fit (G3 retry_s); -1 when n never fits (more than the burst) """
        if n > self.burst:
            return -1.0
        now = self._clock()
        with self._lock:
            have, then = self._have.get(key, (self.burst, now))
        have = min(self.burst, have + (now - then) * self.rate)
        return 0.0 if n <= have else (n - have) / self.rate

    def clear(self):
        with self._lock:
            self._have.clear()


SEND_BUCKET = _Bucket(NET_SEND_BYTES_S, NET_SEND_BURST)
ACTION_BUCKET = _Bucket(NET_ACTIONS_PER_MIN / 60.0, NET_ACTIONS_PER_MIN)

SEND_LIMIT = 'send limit'               # commands.REFUSAL_KEYS: rcon_chan_send_limit


def tx_pending(conn) -> int:
    """ bytes of the connection not sent yet (raw buffer and frames waiting); unknown: the limit (closed) """
    try:
        raw = int(conn.tx_buf_rawData.length)
        frames = sum(len(getattr(f, 'payload', b'') or b'') for f in list(getattr(conn, 'tx_buf_2send', ()) or ()))
        return raw + frames
    except Exception:       # noqa: BLE001  fail closed
        return NET_TX_PENDING_MAX


def take_action(account_key: str) -> bool:
    return ACTION_BUCKET.take(account_key, 1)


def retry_s(account_key: str, conn=None, n=None) -> int:
    """ G3 (GUI>CORE-27): whole seconds until the refused action (with n bytes of chan.send) would pass; -1 never
    (the text is longer than NET_SEND_BURST or than the send buffer cap - shorten it) """
    waits = [ACTION_BUCKET.wait_s(account_key, 1)]
    if n is not None:
        if n > NET_TX_PENDING_MAX:
            return -1
        waits.append(SEND_BUCKET.wait_s(account_key, n))
        if conn is not None and tx_pending(conn) + n > NET_TX_PENDING_MAX:
            waits.append(float(NET_TX_PENDING_MAX) / NET_SEND_BYTES_S)     # about one full buffer on the air
    if any(w < 0 for w in waits):
        return -1
    return int(max(waits) + 0.999)


def mine(core, client) -> list:
    """ G1 (GUI>CORE-27, SECURITY>CORE-110): the channels with a connection this client may use now - from the net
    below admin those of net_chan_refusal == '' (computed at every call, the same rule as qso, the bus and
    check_writable), admin and local all of them. Only channel numbers; unknown client or an error: [] """
    try:
        rec = client_rec(core, client)
        if rec is None:
            return []
        conns = core.get_all_connections()
        if not net_below_admin(rec):
            return sorted(int(ch) for ch, conn in conns.items() if conn is not None)
        return sorted(int(ch) for ch, conn in conns.items() if net_chan_refusal(core, rec, conn, ch) == '')
    except Exception as ex:     # noqa: BLE001  fail closed: no channel
        log_throttled(logger, logging.WARNING, ('net_chan_mine',), f'net chan: chan.mine failed: {ex!r}')
        return []


def take_send(account_key: str, conn, n: int) -> bool:
    """ n bytes for chan.send: the connection's pending bytes stay below the cap, the account's bucket has them """
    if tx_pending(conn) + n > NET_TX_PENDING_MAX:
        return False
    return SEND_BUCKET.take(account_key, n)


# ------------------------------------------------------------------ audit of chan.send from the net (length only)
AUDIT_SEND_EVERY_S = 60.0
_sent = {}                  # (client, ch_id) -> [bytes since the last line, time of the last line]
_sent_lock = threading.Lock()


def audit_send(core, client, ch_id, n: int, clock=time.monotonic):
    """ chan.send of a net client below admin: an audit line 'gui chan_send' with account, address, channel and the
    bytes sent - never the text; at most one line per client and channel every AUDIT_SEND_EVERY_S (the bytes in
    between are summed into it) """
    rec = client_rec(core, client)
    if not net_below_admin(rec):
        return
    now = clock()
    with _sent_lock:
        got = _sent.setdefault((str(client), ch_id), [0, None])
        got[0] += int(n)
        if got[1] is not None and now - got[1] < AUDIT_SEND_EVERY_S:
            return
        total, got[0], got[1] = got[0], 0, now
        if len(_sent) > 1000:
            _sent.clear()
    try:
        from core.security import get_security
        get_security().audit('gui', 'chan_send', call=str(getattr(rec, 'account', '') or ''),
                             ip=str(getattr(rec, 'peer', '') or ''), channel=ch_id, length=total)
    except Exception as ex:     # noqa: BLE001  the text went out; the audit line is lost, said in the log
        log_throttled(logger, logging.WARNING, ('net_chan_audit',), f'UI port: audit chan_send failed: {ex!r}')


def reset_for_tests():
    SEND_BUCKET.clear()
    ACTION_BUCKET.clear()
    with _sent_lock:
        _sent.clear()
