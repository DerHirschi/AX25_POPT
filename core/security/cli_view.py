"""
PoPT security: text views for the CLI command SEC (no tkinter, plain ASCII for packet terminals).

All functions take the engine snapshot (SecurityAPI.snapshot(), published once a second) and
return text with '\r' line ends. Frames and tables are ASCII only (decision 11): any terminal,
any code page, max. WIDTH columns.
"""
import time

from core.security.traffic import split_key

WIDTH = 78

KIND_LABEL = {
    'crc_error': 'CRC error', 'decode_error': 'decode error', 'oversize': 'oversize',
    'flood': 'flood', 'tcp_connect': 'TCP connect', 'protocol_probe': 'protocol probe',
    'login_fail': 'login failed', 'login_ok': 'login ok', 'login_fail_series': 'SYS fail series', 'mcast_new_member': 'MCast member',
    'mcast_notice_limit': 'MCast notice limit',
    'mcast_member_rate': 'MCast member rate',
    'ip_change': 'IP change', 'not_whitelisted': 'not whitelisted', 'call_blocked': 'call blocked',
    'call_not_allowed': 'not on allow list', 'own_call_foreign': 'own call foreign',
    'cmd_unknown': 'unknown command', 'cmd_denied': 'command denied',
    'banned_hit': 'banned IP', 'tx_blocked': 'TX blocked', 'manual': 'manual',
    'prp_ui_bad_tag': 'PRP-UI bad tag', 'fwd_refused': 'BBS forward refused',
    'axip_block': 'AXIP TX held back', 'cmd_binary': 'binary data at the CLI',
    'token_reuse': 'GUI token reused', 'ticket_bad': 'GUI ticket bad',
    'mqtt_auth_fail': 'MQTT login refused', 'mqtt_tls_fail': 'MQTT TLS check failed',
    'mqtt_flood': 'MQTT command flood', 'mqtt_cmd_denied': 'MQTT command refused',
}
CALL_STATE = {1: 'ignore', 2: 'reject'}


# ---------------------------------------------------------------------- formatting helpers
def fmt_duration(seconds) -> str:
    """ 45s, 10m, 2h05, 3d04h; 0/None -> 'perm.' """
    if not seconds:
        return 'perm.'
    seconds = int(max(seconds, 0))
    if seconds < 60:
        return f'{seconds}s'
    minutes = seconds // 60
    if minutes < 60:
        return f'{minutes}m'
    hours = minutes // 60
    if hours < 24:
        return f'{hours}h{minutes % 60:02d}'
    return f'{hours // 24}d{hours % 24:02d}h'


def fmt_left(until, now) -> str:
    if not until:
        return 'perm.'
    return fmt_duration(max(until - now, 0))


def fmt_time(ts, now) -> str:
    """ HH:MM today, else DD.MM HH:MM """
    if not ts:
        return '-'
    loc, today = time.localtime(ts), time.localtime(now)
    if loc[:3] == today[:3]:
        return time.strftime('%H:%M', loc)
    return time.strftime('%d.%m %H:%M', loc)


def fmt_bytes(num) -> str:
    num = float(num or 0)
    for unit in ('', 'k', 'M', 'G'):
        if num < 1000:
            return f'{num:.0f}{unit}' if not unit or num >= 100 else f'{num:.1f}{unit}'
        num /= 1000.0
    return f'{num:.1f}T'


def cut(text, width: int) -> str:
    text = str(text if text is not None else '')
    return text if len(text) <= width else text[:max(width - 1, 0)] + '~'


# ---------------------------------------------------------------------- frames and tables
def rule(title: str = '', width: int = WIDTH) -> str:
    if not title:
        return '+' + '-' * (width - 2) + '+'
    head = f'+-[ {title} ]'
    return head + '-' * max(width - len(head) - 1, 0) + '+'


def row(text: str = '', width: int = WIDTH) -> str:
    return '| ' + cut(text, width - 4).ljust(width - 4) + ' |'


def table(columns, rows, width: int = WIDTH) -> list:
    """ columns: [(header, width, 'l'|'r')]; rows: lists of values -> framed lines (no top/bottom). """
    def line(values):
        parts = []
        for (head, col_w, align), val in zip(columns, values):
            val = cut(val, col_w)
            parts.append(val.rjust(col_w) if align == 'r' else val.ljust(col_w))
        return row(' '.join(parts), width)
    out = [line([c[0] for c in columns]), row(' '.join('-' * c[1] for c in columns), width)]
    out += [line(r) for r in rows]
    return out


def frame(blocks, footer: str = '', width: int = WIDTH) -> str:
    """ blocks: [(title, [lines])] -> complete frame """
    out = []
    for title, lines in blocks:
        out.append(rule(title, width))
        out += [ln if ln.startswith('| ') else row(ln, width) for ln in lines] or [row('-', width)]
    if footer:
        out.append(rule('', width))
        out.append(row(footer, width))
    out.append(rule('', width))
    return '\r' + '\r'.join(out) + '\r'


FOOTER = 'SEC BANS|CALLS|EV|TRAFFIC|RULES|WAITS|NOTICES  sysop: BAN|CALL|ACK  SEC ?'


# ---------------------------------------------------------------------- views
# R43: global mode of all ports (shown only; set locally in the security center, menu or icon)
_INCOMING_TEXT = {'allow': 'all ports take new connects', 'ignore': 'ALL PORTS IGNORE new connects',
                  'reject': 'ALL PORTS REJECT new connects (DM)'}


def show_overview(snap: dict, now=None) -> str:
    now = now or time.time()
    st = snap.get('status', {})
    if not st:
        return '\r # Security system is not running\r'
    on = lambda v: 'ON' if v else 'OFF'
    lines = [
        f"State      : {on(st.get('enabled'))}   worker: {'running' if st.get('running') else 'stopped'}"
        f"   fail2ban log: {on(st.get('f2b_log'))}   errors: {st.get('errors', 0)}",
        f"Bans       : {st.get('bans', 0)} active   blocked calls: {st.get('calls', 0)}"
        f"   protected: {st.get('protect', 0)}",
        f"Events     : {st.get('events_1h', 0)} (1h)   {st.get('events_24h', 0)} (24h)"
        f"   alerts 24h: {st.get('alerts_24h', 0)}",
        f"Blocked 24h: {st.get('banned_hits_24h', 0)} packets from banned IPs,"
        f" {st.get('tx_blocked_24h', 0)} sends suppressed",
        f"Incoming   : {_INCOMING_TEXT.get(st.get('incoming_mode', 'allow'), 'unknown - taken as ignore')}",
    ]
    blocks = [('PoPT Security', lines), ('Services', _services_rows(snap))]
    bans = snap.get('bans', [])[:5]
    if bans:
        blocks.append(('Latest bans', _ban_rows(sorted(bans, key=lambda b: b.get('start', 0), reverse=True), now)))
    alerts = [a for a in snap.get('alerts', []) if a.get('t', 0) >= now - 86400][-3:]
    if alerts:
        blocks.append(('Alerts (24h)', [f"{fmt_time(a.get('t'), now):>11} {cut(a.get('ip', ''), 18):<18} "
                                        f"{a.get('rule', '')}{' (protected)' if a.get('protected') else ''}"
                                        for a in reversed(alerts)]))
    return frame(blocks, FOOTER)


def _services_rows(snap: dict) -> list:
    totals = {split_key(k): v for k, v in ((snap.get('traffic') or {}).get('services') or {}).items()}
    rows, seen = [], set()
    for svc in snap.get('services', []):
        key = (svc.get('service'), svc.get('port_id', -1))
        seen.add(key)
        local = svc.get('local') or ()
        local = f'{local[0]}:{local[1]}' if len(local) >= 2 else ''
        tot = totals.get(key, [0, 0, 0, 0])
        rows.append([key[0], _port(key[1]), svc.get('proto', ''), local, fmt_bytes(tot[0]), fmt_bytes(tot[1]),
                     str(tot[2]), str(tot[3])])
    for key, tot in totals.items():                     # counted, but not registered (e.g. stopped)
        if key not in seen:
            rows.append([key[0], _port(key[1]), '', '', fmt_bytes(tot[0]), fmt_bytes(tot[1]), str(tot[2]),
                         str(tot[3])])
    if not rows:
        return ['No IP services active.']
    cols = [('Service', 9, 'l'), ('Port', 4, 'r'), ('Proto', 5, 'l'), ('Local', 21, 'l'), ('RX', 6, 'r'),
            ('TX', 6, 'r'), ('RX-P', 6, 'r'), ('TX-P', 6, 'r')]
    return table(cols, sorted(rows))


def _port(port_id) -> str:
    return '-' if port_id is None or int(port_id) < 0 else str(port_id)


def _ban_rows(bans, now) -> list:
    cols = [('IP / net', 24, 'l'), ('Left', 6, 'r'), ('#', 2, 'r'), ('Rule', 14, 'l'), ('Reason', 22, 'l')]
    rows = [[b.get('key', ''), fmt_left(b.get('until'), now), str(b.get('count', 1)),
             b.get('rule') or b.get('source', ''), b.get('reason', '')] for b in bans]
    return table(cols, rows)


def show_bans(snap: dict, match: str = '', now=None) -> str:
    now = now or time.time()
    bans = snap.get('bans', [])
    if match:
        bans = [b for b in bans if match in b.get('key', '')]
    if not bans:
        return '\r # No active bans' + (f' matching {match}' if match else '') + '\r'
    if match and len(bans) == 1:
        return show_ban_detail(bans[0], now)
    return frame([(f'Active bans ({len(bans)})', _ban_rows(bans, now))], 'SEC BANS <ip> = details')


def show_ban_detail(ban: dict, now=None) -> str:
    now = now or time.time()
    lines = [
        f"Target  : {ban.get('key', '')}{' (network)' if ban.get('is_net') else ''}",
        f"Since   : {fmt_time(ban.get('start'), now)}   until: "
        f"{'permanent' if not ban.get('until') else fmt_time(ban.get('until'), now)}"
        f"   left: {fmt_left(ban.get('until'), now)}",
        f"Ban #   : {ban.get('count', 1)}   rule: {ban.get('rule') or '-'}   source: {ban.get('source', '')}"
        f"   service: {ban.get('service') or '-'}",
        f"Reason  : {ban.get('reason', '')}",
    ]
    if ban.get('note'):
        lines.append(f"Note    : {ban.get('note')}")
    ev = ban.get('evidence', [])
    blocks = [('Ban', lines)]
    if ev:
        blocks.append(('Evidence', [f"{fmt_time(e.get('t'), now):>11}  {e.get('service', ''):<9} "
                                    f"{KIND_LABEL.get(e.get('kind'), e.get('kind', ''))}"
                                    f"{'  port ' + str(e.get('port')) if e.get('port', -1) not in (-1, None) else ''}"
                                    for e in ev]))
    return frame(blocks)


def show_calls(snap: dict, now=None) -> str:
    now = now or time.time()
    calls = snap.get('calls', [])
    if not calls:
        return '\r # Call block list is empty\r'
    cols = [('Call', 9, 'l'), ('Port', 4, 'r'), ('Action', 6, 'l'), ('Left', 6, 'r'), ('Hits', 5, 'r'),
            ('Last hit', 11, 'r'), ('Reason', 22, 'l')]
    rows = [[c.get('call', ''), _port(c.get('port_id')), CALL_STATE.get(c.get('state'), '?'),
             fmt_left(c.get('until'), now) if c.get('until') else '-', str(c.get('hits', 0)),
             fmt_time(c.get('last_hit'), now), c.get('reason') or c.get('source', '')] for c in calls]
    return frame([(f'Call block list ({len(calls)})', table(cols, rows))],
                 'sysop: SEC CALL <call> I|R [port] [min]  /  SEC CALL <call> -')


def show_allow(port_allow: dict, state_of, port_id=None) -> str:
    """ R39: allow lists per port. port_allow = cfg['port_allow']; state_of(port_id) -> port_allow_state """
    usage = 'sysop: SEC ALLOW <port> ON|OFF|DM|IGNORE|DIGI ON|OFF|NETROM ON|OFF|ADD <call>|DEL <call>'
    if port_id is None:
        if not port_allow:
            glb = state_of(0).get('global', 'allow') if callable(state_of) else 'allow'
            if glb != 'allow':
                return f'\r # No allow list set; {_INCOMING_TEXT.get(glb, glb)} (global mode)\r # ' + usage + '\r'
            return '\r # No allow list set (all ports open)\r # ' + usage + '\r'
        cols = [('Port', 4, 'r'), ('State', 9, 'l'), ('Action', 6, 'l'), ('Calls', 5, 'r'), ('Digi', 4, 'l'),
                ('L4', 3, 'l'), ('Refused', 7, 'r'), ('Stations', 26, 'l')]
        rows = []
        for key in sorted(port_allow, key=int):
            ent, st = port_allow[key], state_of(int(key))
            state = 'list only' if st.get('on') else 'open'
            if st.get('global', 'allow') != 'allow':
                state = 'ALL ' + ('DM' if st['global'] == 'reject' else 'IGN')     # R43: the global mode first
            rows.append([key, state, 'DM' if ent['action'] == 'reject' else
                         'ignore', str(len(ent['calls'])), 'yes' if ent['digi'] else 'no',
                         'yes' if ent['netrom'] else 'no', str(st.get('refused', 0)),
                         ','.join(ent['stations']) or 'all'])
        return frame([('Allow list per port', table(cols, rows))], usage)
    ent = port_allow.get(str(port_id))
    if not ent:
        return f'\r # Port {port_id}: no allow list (open)\r # {usage}\r'
    st = state_of(int(port_id))
    lines = [f"State   : {'on - connects only from the list' if st.get('on') else 'off - port open'}",
             f"Others  : {'DM (reject)' if ent['action'] == 'reject' else 'ignored (no answer)'}"
             f"   digi: {'list' if ent['digi'] else 'open'}   NET/ROM L4: {'list' if ent['netrom'] else 'open'}",
             f"Stations: {', '.join(ent['stations']) or 'all own stations of the port'}",
             f"Refused : {st.get('refused', 0)} since start"]
    calls = ent['calls']
    width = 12
    per_row = (WIDTH - 4) // width
    call_lines = [''.join(c.ljust(width) for c in calls[i:i + per_row]) for i in range(0, len(calls), per_row)]
    return frame([(f'Allow list port {port_id}', lines), (f'Calls ({len(calls)})', call_lines or ['-'])], usage)


def show_events(snap: dict, count: int = 20, now=None) -> str:
    now = now or time.time()
    events = snap.get('events', [])[-max(1, min(count, 200)):]
    if not events:
        return '\r # No events\r'
    cols = [('Time', 11, 'r'), ('Service', 9, 'l'), ('Port', 4, 'r'), ('IP', 18, 'l'), ('Event', 15, 'l'),
            ('Detail', 12, 'l')]
    rows = []
    for ev in reversed(events):
        detail = ev.get('detail', {}) or {}
        info = detail.get('call') or detail.get('probe') or detail.get('detail') or ''
        rows.append([fmt_time(ev.get('t'), now), ev.get('service', ''), _port(ev.get('port', -1)),
                     ev.get('ip') or '-', KIND_LABEL.get(ev.get('kind'), ev.get('kind', '')), info])
    return frame([(f'Events (last {len(events)})', table(cols, rows))])


def show_traffic(snap: dict, now=None) -> str:
    now = now or time.time()
    traffic = snap.get('traffic') or {}
    blocks = [('Traffic per service (since start)', _services_rows(snap))]
    top = traffic.get('top_ips', [])[:10]
    if top:
        cols = [('IP', 24, 'l'), ('Services', 16, 'l'), ('RX', 7, 'r'), ('TX', 7, 'r'), ('pkt/s', 5, 'r'),
                ('Last', 11, 'r')]
        rows = [[t.get('ip', ''), ','.join(t.get('services', [])), fmt_bytes(t.get('rx_bytes')),
                 fmt_bytes(t.get('tx_bytes')), str(t.get('pps', 0)), fmt_time(t.get('last'), now)] for t in top]
        blocks.append((f"Top IPs ({len(top)} of {traffic.get('ip_count', len(top))})", table(cols, rows)))
    return frame(blocks)


def show_notices(snap: dict, now=None) -> str:
    """ Open and seen notices (C2), newest first. Text plain (the CLI has no string tables), ASCII only. """
    now = now or time.time()
    notices = [n for n in snap.get('notices') or [] if n.get('state') != 'done']
    if not notices:
        return '\r # No open notices\r'
    cols = [('Id', 5, 'r'), ('State', 5, 'l'), ('Level', 5, 'l'), ('Last', 11, 'r'), ('n', 4, 'r'),
            ('Area', 9, 'l'), ('Notice', 30, 'l')]
    rows = [[str(n.get('id', '')), n.get('state', ''), n.get('severity', ''), fmt_time(n.get('last'), now),
             str(n.get('count', 1)), n.get('area', ''),
             (n.get('text') or n.get('kind', '')).encode('ascii', 'replace').decode('ascii')] for n in notices]
    return frame([(f'Notices ({len(notices)})', table(cols, rows))], 'sysop: SEC ACK <id>|ALL  (seen)')


OWN_CALL_FOOTER = 'sysop: SEC OWNCALL KNOWN <call> [path]  /  SEC OWNCALL DEL <call> [path]'


def show_own_calls(snap: dict, now=None, known=None) -> str:
    """ O1/O2: own calls heard from foreign paths. IPs are masked (radio). Hint: '!' suspicion (notice given),
        '?' check (foreign SSID), '-' below the threshold. known = cfg['own_call_guard']['known'] """
    now = now or time.time()
    oc = snap.get('own_call') or {}
    if not oc.get('on'):
        return '\r # Own call measuring and notices are off (GUI: Security > Rules > System)\r'
    counts = oc.get('counts') or {}
    head = (f"Calls {oc.get('calls', 0)}  heard {counts.get('own_rx', 0)}  echo {counts.get('echo', 0)}  "
            f"local {counts.get('local', 0)}  known {counts.get('known', 0)}  grace {counts.get('grace', 0)}")
    state = (f"Notices {'on' if oc.get('warn') else 'off'}  given {counts.get('notices', 0)}  "
             f"SSID {counts.get('skipped_ssid', 0) if not oc.get('warn') else 'shown as check'}")
    cols = [('Call', 9, 'l'), ('Path', 24, 'l'), ('Kind', 7, 'l'), ('Level', 6, 'l'), ('!', 1, 'l'),
            ('n', 5, 'r'), ('Last', 11, 'r')]

    def hint(e):
        if e.get('check'):
            return '?'
        return '!' if e.get('over') else '-'
    rows = [[e.get('call', ''), e.get('path', ''), e.get('kind', ''), 'check' if e.get('check') else e.get('level', ''),
             hint(e), str(e.get('n', 0)), fmt_time(e.get('last'), now)] for e in (oc.get('seen') or [])[:50]]
    blocks = [('Own calls', [head, state]),
              (f'Foreign paths ({len(oc.get("seen") or [])})', table(cols, rows))]
    if known:
        kcols = [('Call', 9, 'l'), ('Path', 24, 'l'), ('Until', 11, 'r'), ('Note', 26, 'l')]
        blocks.append((f'Known devices ({len(known)})', table(kcols, [
            [k.get('call', ''), k.get('path') or '*', fmt_time(k['until'], now) if k.get('until') else 'always',
             k.get('note', '')] for k in known])))
    return frame(blocks, OWN_CALL_FOOTER if oc.get('warn') else 'measuring only - notices off')


def show_waits(snap: dict) -> str:
    """ Calls whose login waits after failed logins (login_guard, L25). """
    waits = snap.get('login_waits') or []
    if not waits:
        return '\r # No login waits\r'
    cols = [('Call', 9, 'l'), ('Service', 10, 'l'), ('Fails', 5, 'r'), ('Left', 8, 'r')]
    rows = [[w.get('call', ''), w.get('service', ''), str(w.get('fails', 0)), fmt_duration(w.get('left', 0))]
            for w in waits]
    return frame([(f'Login waits ({len(waits)})', table(cols, rows))], 'sysop: SEC UNLOCK <call> [service]')


def rule_limit(ent: dict) -> str:
    if 'pps' in ent:
        return f"{ent['pps']}/s over {ent['pps_window']} s"
    return f"{ent.get('count')} in {ent.get('window')} s"


def show_rules(cfg: dict) -> str:
    """ Rules with mode and limit; one line more for each service with own values (A3). """
    from core.security.rules import RULE_DEFS
    rules = (cfg or {}).get('rules') or {}
    cols = [('Rule', 18, 'l'), ('Service', 10, 'l'), ('Mode', 4, 'l'), ('Limit', 30, 'l')]
    rows = []
    for rule_id in RULE_DEFS:
        ent = rules.get(rule_id) or {}
        rows.append([rule_id, 'all', ent.get('mode', ''), rule_limit(ent)])
        for service, own in sorted((ent.get('per_service') or {}).items()):
            merged = dict(ent, **own)
            rows.append(['', service, merged.get('mode', ''), rule_limit(merged)])
    return frame([('Rules', table(cols, rows))], footer='Change: security window, tab Rules')


HELP = (
    '\r'
    ' SEC                  overview (state, services, latest bans, alerts)\r'
    ' SEC BANS [ip]        active IP bans / details of one ban\r'
    ' SEC CALLS            call block list\r'
    ' SEC EV [n]           last n events (default 20)\r'
    ' SEC TRAFFIC          traffic per service, top IPs\r'
    ' SEC RULES            rules, with the own values per service\r'
    ' SEC WAITS            calls that wait after failed logins\r'
    ' SEC NOTICES          open notices (alerts, hints)\r'
    ' SEC OWNCALL          own calls heard from foreign paths, known devices\r'
    ' SEC ALLOW [port]     allow lists per port for incoming connects\r'
    ' Sysop (SYS login):\r'
    ' SEC BAN <ip|net> [min|P] [reason]   ban (P = permanent, no min = next step)\r'
    ' SEC BAN! ...         ban a protected address (partner, LAN)\r'
    ' SEC UNBAN <ip|net>   lift a ban\r'
    ' SEC CALL <call> I|R [port|*] [min]   block call (I = ignore, R = reject)\r'
    ' SEC CALL <call> - [port|*]          unblock call\r'
    ' SEC UNLOCK <call> [service]         lift the login wait (all services)\r'
    ' SEC ACK <id>|ALL                    mark notices as seen\r'
    ' SEC OWNCALL KNOWN|DEL <call> [path]  known device (A8): no notice\r'
    ' SEC ALLOW <port> ON|OFF|DM|IGNORE   allow list on/off, answer to others\r'
    ' SEC ALLOW <port> DIGI|NETROM ON|OFF also for digi / NET/ROM L4\r'
    ' SEC ALLOW <port> ADD|DEL <call>     MD1ABC-3 = this SSID, MD1ABC = all, MD7*\r'
)
