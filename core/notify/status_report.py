"""
Status report as a bulletin (PRIO 54, planung/MELDUNGEN/BAU_PRIO54.md; weekly PRIO 129 e). Off by default.

Monthly (default): after the 1st, 03:00 local time, the report of the previous calendar month. Weekly
(notify.status_report.interval = 'weekly'): from Monday 03:00 the report of the previous ISO week, tables cut
to TOP_STEPS_WEEKLY rows. It is handed to the own BBS as a bulletin. Without a distributor (default) it stays
on this box (no distribution, no forward); with notify.status_report.dist set (the settings tab asks first)
it goes into the network over the normal bulletin forward. The BID is fixed per sending BBS and period
(PS<YYMM> / PW<YYWW> + call), so a second run (restart, retry) never makes a second bulletin.

What goes in is a fixed positive list of public numbers:
    station call, BBS address, PoPT version, report month;
    radio ports only (port number, type, baud, frames, load, own TX share) - IP ports (AXIP, Telnet, ...) never,
    not even as a count; connects in/out on radio ports; number of stations heard on radio ports (count only);
    BBS: number of mails, forward partners and queued mails (sums only);
    NET/ROM: number of nodes and the neighbours with quality (both are sent on the air anyway);
    a short note of the sysop.
Never: IP addresses, hosts, paths, passwords, user calls (MH, logins), mail subjects, security
numbers, times of outages, error texts. As a last line of defence the whole text goes through
mask_ips; a hit is logged as a WARNING (without the address).

The machine readable block (core/notify/status_block.py, doc/specs/popt_status_block.txt) ends the text.
Pure functions (collect from a core object, render to text) plus StatusReportJob, which the notify
hub ticks from its own thread; building runs in a short worker thread, never in the Tk thread.
Tk-free, standard library only.
"""
import threading
import time
from datetime import date, datetime, timedelta

from cfg.logger_config import logger
from cfg.notify_cfg import REPORT_TOPIC_DEFAULT as TOPIC_DEFAULT, clean_topic, normalize_report_cfg  # noqa: F401
from core.notify.targets import mask_ips
# one calendar for all statistics (DEV-Statistik 4fccd6d4): (start, end) local time, end exclusive
from core.statistics.periods import month_range  # noqa: F401  (public here as before)

LINE_MAX    = 79
SIZE_MAX    = 6144              # bytes; about 50 s forward on 1200 Bd
SUBJECT_MAX = 79
NOTE_MAX_LINES = 5
REPORT_HOUR = 3                 # local time on the 1st
CHECK_S     = 600.0             # how often the job looks whether a report is due
MAX_TRIES   = 3                 # per month; then the month counts as done (warning in the log)
TOP_STEPS   = (20, 12, 8, 5, 3) # rows per table, shortened until the text fits SIZE_MAX
TOP_STEPS_WEEKLY = (5, 3)       # PRIO 129 e: the weekly text keeps the top 5 rows (1200 Bd)
WEEK = 'W'                      # a weekly period is (ISO year, ISO week, WEEK); a monthly one (year, month)

_UMLAUTS = {'ä': 'ae', 'ö': 'oe', 'ü': 'ue', 'Ä': 'Ae', 'Ö': 'Oe', 'Ü': 'Ue', 'ß': 'ss'}

# 3x5 block font for the banner: A-Z, 0-9, '-', '/'
_FONT = {
    'A': ('###', '# #', '###', '# #', '# #'), 'B': ('## ', '# #', '## ', '# #', '## '),
    'C': ('###', '#  ', '#  ', '#  ', '###'), 'D': ('## ', '# #', '# #', '# #', '## '),
    'E': ('###', '#  ', '## ', '#  ', '###'), 'F': ('###', '#  ', '## ', '#  ', '#  '),
    'G': ('###', '#  ', '# #', '# #', '###'), 'H': ('# #', '# #', '###', '# #', '# #'),
    'I': ('###', ' # ', ' # ', ' # ', '###'), 'J': ('  #', '  #', '  #', '# #', '###'),
    'K': ('# #', '# #', '## ', '# #', '# #'), 'L': ('#  ', '#  ', '#  ', '#  ', '###'),
    'M': ('# #', '###', '###', '# #', '# #'), 'N': ('## ', '# #', '# #', '# #', '# #'),
    'O': ('###', '# #', '# #', '# #', '###'), 'P': ('###', '# #', '###', '#  ', '#  '),
    'Q': ('###', '# #', '# #', '###', '  #'), 'R': ('## ', '# #', '## ', '# #', '# #'),
    'S': ('###', '#  ', '###', '  #', '###'), 'T': ('###', ' # ', ' # ', ' # ', ' # '),
    'U': ('# #', '# #', '# #', '# #', '###'), 'V': ('# #', '# #', '# #', '# #', ' # '),
    'W': ('# #', '# #', '###', '###', '# #'), 'X': ('# #', '# #', ' # ', '# #', '# #'),
    'Y': ('# #', '# #', ' # ', ' # ', ' # '), 'Z': ('###', '  #', ' # ', '#  ', '###'),
    '0': ('###', '# #', '# #', '# #', '###'), '1': (' # ', '## ', ' # ', ' # ', '###'),
    '2': ('###', '  #', '###', '#  ', '###'), '3': ('###', '  #', ' ##', '  #', '###'),
    '4': ('# #', '# #', '###', '  #', '  #'), '5': ('###', '#  ', '###', '  #', '###'),
    '6': ('###', '#  ', '###', '# #', '###'), '7': ('###', '  #', ' # ', ' # ', ' # '),
    '8': ('###', '# #', '###', '# #', '###'), '9': ('###', '# #', '###', '  #', '###'),
    '-': ('   ', '   ', '###', '   ', '   '), '/': ('  #', '  #', ' # ', '#  ', '#  '),
}
BANNER_MAX = 40                 # wider calls are written as plain text

# Labels of the text part (7-bit ASCII). Station language; anything else -> EN.
_TXT = {
    'EN': {
        'title': 'PoPT status report', 'month': 'Month', 'week': 'Week', 'station': 'Station', 'version': 'PoPT',
        'sec_station': 'STATION', 'call': 'Call', 'bbs': 'BBS', 'locator': 'Locator', 'qth': 'QTH',
        'sec_ports': 'RADIO PORTS', 'port': 'Port', 'type': 'Type', 'baud': 'Baud', 'frames': 'Frames',
        'load': 'Load %', 'tx': 'TX %',
        'sec_conn': 'CONNECTS (radio ports)', 'conn_in': 'incoming', 'conn_out': 'outgoing',
        'heard': 'Stations heard',
        'sec_bbs': 'BBS', 'mails': 'Mails', 'partners': 'Forward partners', 'queued': 'Queued (now)',
        'sec_nr': 'NET/ROM (now)', 'nodes': 'Known nodes', 'neighbour': 'Neighbour', 'quality': 'Qual',
        'routes': 'Best routes', 'dest': 'Node', 'alias': 'Alias', 'via': 'via',
        'sec_up': 'RUNTIME', 'up_pct': 'Running', 'down': 'Down in all', 'up_part': '(journal since {d})',
        'sec_state': 'STATE (now)', 'st_ports': 'Radio ports running', 'st_bbs': 'BBS', 'st_nr': 'NET/ROM',
        'on': 'on', 'off': 'off',
        'sec_fwd': 'BBS FORWARD (counters since the last reset)', 'partner': 'Partner', 'pn': 'PN tx/rx',
        'bl': 'BL tx/rx', 'queue': 'Queue',
        'sec_note': 'NOTE OF THE SYSOP', 'no_data': 'no data', 'no_data_since': 'no data (recorded since {d})', 'more': '... {n} more',
        'footer': ('Generated by PoPT (Settings > Notifications).', 'Local bulletin, not forwarded.'),
        'footer_dist': 'Bulletin to the distributor {dist}.',
        'subject': 'PoPT status {call} {period}',
    },
    'DE': {
        'title': 'PoPT Statusbericht', 'month': 'Monat', 'week': 'Woche', 'station': 'Station', 'version': 'PoPT',
        'sec_station': 'STATION', 'call': 'Rufzeichen', 'bbs': 'BBS', 'locator': 'Locator', 'qth': 'Standort',
        'sec_ports': 'FUNKPORTS', 'port': 'Port', 'type': 'Art', 'baud': 'Baud', 'frames': 'Frames',
        'load': 'Last %', 'tx': 'TX %',
        'sec_conn': 'CONNECTS (Funkports)', 'conn_in': 'ein', 'conn_out': 'aus',
        'heard': 'Stationen gehoert',
        'sec_bbs': 'BBS', 'mails': 'Mails', 'partners': 'Forward-Partner', 'queued': 'Wartend (jetzt)',
        'sec_nr': 'NET/ROM (jetzt)', 'nodes': 'Bekannte Knoten', 'neighbour': 'Nachbar', 'quality': 'Qual',
        'routes': 'Beste Routen', 'dest': 'Knoten', 'alias': 'Alias', 'via': 'ueber',
        'sec_up': 'LAUFZEIT', 'up_pct': 'Gelaufen', 'down': 'Ausfall gesamt', 'up_part': '(Journal seit {d})',
        'sec_state': 'ZUSTAND (jetzt)', 'st_ports': 'Funkports laufen', 'st_bbs': 'BBS', 'st_nr': 'NET/ROM',
        'on': 'an', 'off': 'aus',
        'sec_fwd': 'BBS-FORWARD (Zaehler seit dem letzten Zuruecksetzen)', 'partner': 'Partner', 'pn': 'PN aus/ein',
        'bl': 'BL aus/ein', 'queue': 'Wartend',
        'sec_note': 'HINWEIS DES SYSOPS', 'no_data': 'keine Daten', 'no_data_since': 'keine Daten (erfasst seit {d})', 'more': '... {n} weitere',
        'footer': ('Erzeugt von PoPT (Einstellungen > Benachrichtigungen).',
                   'Lokales Bulletin, nicht weitergeleitet.'),
        'footer_dist': 'Bulletin an den Verteiler {dist}.',
        'subject': 'PoPT Status {call} {period}',
    },
    'NL': {
        'title': 'PoPT statusrapport', 'month': 'Maand', 'week': 'Week', 'station': 'Station', 'version': 'PoPT',
        'sec_station': 'STATION', 'call': 'Roepnaam', 'bbs': 'BBS', 'locator': 'Locator', 'qth': 'Standplaats',
        'sec_ports': 'RADIOPOORTEN', 'port': 'Poort', 'type': 'Soort', 'baud': 'Baud', 'frames': 'Frames',
        'load': 'Last %', 'tx': 'TX %',
        'sec_conn': 'CONNECTS (radiopoorten)', 'conn_in': 'in', 'conn_out': 'uit',
        'heard': 'Stations gehoord',
        'sec_bbs': 'BBS', 'mails': 'Mails', 'partners': 'Forward-partners', 'queued': 'Wachtend (nu)',
        'sec_nr': 'NET/ROM (nu)', 'nodes': 'Bekende nodes', 'neighbour': 'Buur', 'quality': 'Kwal',
        'routes': 'Beste routes', 'dest': 'Node', 'alias': 'Alias', 'via': 'via',
        'sec_up': 'LOOPTIJD', 'up_pct': 'Gedraaid', 'down': 'Uitval totaal', 'up_part': '(journaal sinds {d})',
        'sec_state': 'TOESTAND (nu)', 'st_ports': 'Radiopoorten actief', 'st_bbs': 'BBS', 'st_nr': 'NET/ROM',
        'on': 'aan', 'off': 'uit',
        'sec_fwd': 'BBS-FORWARD (tellers sinds de laatste reset)', 'partner': 'Partner', 'pn': 'PN uit/in',
        'bl': 'BL uit/in', 'queue': 'Wachtend',
        'sec_note': 'OPMERKING VAN DE SYSOP', 'no_data': 'geen gegevens', 'no_data_since': 'geen gegevens (vastgelegd sinds {d})', 'more': '... nog {n}',
        'footer': ('Gemaakt door PoPT (Instellingen > Meldingen).', 'Lokaal bulletin, niet doorgestuurd.'),
        'footer_dist': 'Bulletin naar de verdeler {dist}.',
        'subject': 'PoPT status {call} {period}',
    },
}


# ---------------------------------------------------------------- calendar
def prev_month(dt: datetime) -> tuple:
    return (dt.year - 1, 12) if dt.month == 1 else (dt.year, dt.month - 1)


def prev_week(dt: datetime) -> tuple:
    """ PRIO 129 e: the ISO week before the one of dt, as (ISO year, week, WEEK) """
    year, week = (dt.date() - timedelta(days=7)).isocalendar()[:2]
    return year, week, WEEK


def is_weekly(period) -> bool:
    return len(period) == 3 and period[2] == WEEK


def period_text(period: tuple) -> str:
    if is_weekly(period):
        return f'{period[0]:04d}-W{period[1]:02d}'
    return f'{period[0]:04d}-{period[1]:02d}'


def period_range(period: tuple) -> tuple:
    """ (start, end) local time, end exclusive: the calendar month, or Monday 00:00 to the next Monday """
    if not is_weekly(period):
        return month_range(period[0], period[1])
    monday = datetime.fromisocalendar(period[0], period[1], 1)
    return monday.timestamp(), (monday + timedelta(days=7)).timestamp()


def is_due_time(dt: datetime, weekly: bool = False) -> bool:
    """ The report of the previous month may be built from the 1st, REPORT_HOUR on; the weekly one from
        Monday, REPORT_HOUR on """
    first = dt.weekday() == 0 if weekly else dt.day == 1
    return not first or dt.hour >= REPORT_HOUR


def prev_period(dt: datetime, weekly: bool = False) -> tuple:
    return prev_week(dt) if weekly else prev_month(dt)


def bid(call: str, period: tuple) -> str:
    """ Fixed BID per sender and month: 'PS' + YYMM + call without SSID (12 characters at most). The call is the
        one of the BBS that sends the bulletin (PRIO 128), see report_call """
    base = str(call or '').split('-')[0].upper()
    base = ''.join(c for c in base if c.isalnum())[:6]
    if is_weekly(period):               # PRIO 129 e: 'PW' + YY (ISO year) + WW, 12 characters at most
        return f'PW{period[0] % 100:02d}{period[1]:02d}{base}'
    return f'PS{period[0] % 100:02d}{period[1]:02d}{base}'


def report_call(bbs, station_call: str) -> str:
    """ PRIO 128 (user 28.12.): the BID goes with the sending BBS (its call, BBS settings 'user'), not with the
        station - two stations in one instance would share it. The station call only without a BBS call. """
    try:
        get_cfg = getattr(bbs, 'get_pms_cfg', None)
        cfg = get_cfg() if callable(get_cfg) else None
        call = cfg.get('user', '') if isinstance(cfg, dict) else ''
    except Exception as ex:             # noqa: BLE001 - no BBS config: the station call as before
        logger.debug(f"Status report: BBS call: {ex!r}")
        call = ''
    return call if isinstance(call, str) and call.strip() else str(station_call or '')


def sent_before(bbs, old_bid: str) -> bool:
    """ PRIO 128: the month went out already with the BID of the station call (before the update) - never twice
        into the network after a restart; True only on a clear '-' of the BBS """
    check = getattr(bbs, 'is_bid_in_db', None)
    if not old_bid or not callable(check):
        return False
    try:
        return check(old_bid) == '-'
    except Exception as ex:             # noqa: BLE001 - unknown: send (the new BID is checked by the BBS)
        logger.debug(f"Status report: BID check: {ex!r}")
        return False


# ---------------------------------------------------------------- config (cfg/notify_cfg.py)
def note_lines(note: str) -> list:
    out = []
    for line in str(note or '').replace('\r', '\n').split('\n'):
        line = to_ascii(line).strip()
        if line:
            out.append(line[:LINE_MAX - 2])
    return out[:NOTE_MAX_LINES]


# ---------------------------------------------------------------- text helpers
def to_ascii(text: str) -> str:
    """ printable 7-bit ASCII only (umlauts transliterated, tabs -> space, rest dropped) """
    out = []
    for ch in str(text or ''):
        if ch in _UMLAUTS:
            out.append(_UMLAUTS[ch])
        elif ch == '\t':
            out.append(' ')
        elif ' ' <= ch <= '~':
            out.append(ch)
    return ''.join(out)


def banner(call: str) -> list:
    call = str(call or '').upper()
    if not call or len(call) * 4 - 1 > BANNER_MAX or any(c not in _FONT for c in call):
        return []
    return [' '.join(_FONT[c][row] for c in call).rstrip() for row in range(5)]


def _num(value) -> str:
    if value is None:
        return '-'
    if isinstance(value, float) and not value.is_integer():
        return f'{value:.1f}'
    return f'{int(value):,}'.replace(',', '.')


def _duration(seconds) -> str:
    """ '2 d 3 h' / '5 h 46 min' / '12 min' (a sum, never a point in time) """
    mins = max(0, int(seconds)) // 60
    days, mins = divmod(mins, 1440)
    hours, mins = divmod(mins, 60)
    if days:
        return f'{days} d {hours} h'
    if hours:
        return f'{hours} h {mins} min'
    return f'{mins} min'


def _texts(lang) -> dict:
    return _TXT.get(str(lang or '').upper(), _TXT['EN'])


def report_lang() -> str:
    """ Station language (GUI language index 0 DE, 1 EN, 2 NL); anything else EN """
    from cfg.popt_config import POPT_CFG
    try:
        return {0: 'DE', 1: 'EN', 2: 'NL'}.get(int(POPT_CFG.get_guiCFG_language()), 'EN')
    except Exception:           # no readable language: EN
        return 'EN'


# ---------------------------------------------------------------- collect (any thread but Tk)
def _stats(core):
    get = getattr(core, 'get_statistics', None)
    return get() if callable(get) else None


def collect_ports(core, start: float, end: float):
    """ [{'port', 'type', 'baud', 'frames', 'load'}] of the radio ports, None without statistics """
    hub = _stats(core)
    prov = hub.get_provider('ports') if hub is not None else None
    if prov is None or not hasattr(prov, 'port_kind'):
        return None
    from cfg.popt_config import POPT_CFG
    cfgs = POPT_CFG.get_port_CFGs() or {}
    rows = []
    for port_id in sorted(int(p) for p in cfgs):
        if prov.port_kind(port_id) != 'radio':
            continue
        pcfg = cfgs.get(port_id) or {}
        frames = load = None            # no statistics row of the port in the month: 'no data', never 0 (R68)
        tab = hub.table('ports', 'ports', start, end, entity_ids=[port_id])
        if tab is not None and getattr(tab, 'rows', None):
            row = tab.rows[0]
            frames, load = row[1] or 0, row[-1] or 0.0
        rows.append({'port': port_id, 'type': str(pcfg.get('parm_PortTyp', '')),
                     'baud': pcfg.get('parm_baud'), 'frames': frames, 'load': load,
                     'tx': _tx_pct(hub, port_id, start, end)})
    return rows


def _tx_pct(hub, port_id: int, start: float, end: float):
    """ own TX share of the channel in % (table ports/port_tx, DEV-Statistik 04de781f, S2c); None when the
    statistics have no full TX data for the month (no PortStatTx yet, recording began later) - never 0 then """
    try:
        tab = hub.table('ports', 'port_tx', start, end, entity_ids=[port_id])
    except Exception as ex:     # older statistics without the table: the column says '-'
        logger.debug(f"Status report: port_tx: {ex!r}")
        return None
    rows = getattr(tab, 'rows', None) or ()
    if not rows or len(rows[0]) < 4 or rows[0][3] is None:
        return None
    return float(rows[0][3])


def collect_conn(core, start: float, end: float):
    """ (incoming, outgoing) on radio ports, None if unknown """
    hub = _stats(core)
    if hub is None:
        return None
    tab = hub.table('ports', 'port_kinds', start, end)
    for row in getattr(tab, 'rows', None) or ():
        if row and row[0] == 'stat_kind_radio':
            return (row[3], row[4]) if row[3] is not None else None
    return None


def collect_heard(core, start: float, end: float):
    """ number of distinct calls heard on radio ports in the month (H2: MH day masks, DEV-Statistik f3dfa7db);
    None when the statistics cannot answer for the range (masks started later, month too old) - never 0 then """
    hub = _stats(core)
    if hub is None:
        return None
    tab = hub.table('ports', 'port_kinds', start, end)
    for row in getattr(tab, 'rows', None) or ():
        if row and row[0] == 'stat_kind_radio':
            return int(row[5]) if len(row) > 5 and row[5] is not None else None
    return None


def heard_since(core) -> str:
    """ the first whole day of the MH day masks ('YYYY-MM-DD'), '' if unknown: why 'heard' has no data """
    get_mh = getattr(core, 'get_mh', None)         # the method of PoPTCore (tests/test_core_get_mh_usage.py)
    mh = get_mh() if callable(get_mh) else None
    since = getattr(mh, 'heard_days_since', None)
    if type(since) is not int or since <= 0:
        return ''
    return date.fromordinal(since + 1).isoformat()      # heard_calls_in_days: a range from the day after it


def collect_bbs(core, start: float, end: float):
    """ {'mails', 'partners', 'queued'} (sums only), None without BBS statistics """
    hub = _stats(core)
    if hub is None:
        return None
    kpis = {k.id: k.value for _prov, k in (hub.kpis(start, end, 'bbs') or [])}
    if not kpis:
        return None
    return {'mails': kpis.get('mails'), 'partners': kpis.get('partners'), 'queued': kpis.get('queued')}


def collect_netrom(core):
    """ {'nodes', 'neighbours': [(call, quality)]} as the NET/ROM status beacon has it, or None """
    get = getattr(core, 'get_routing_engine', None)
    engine = get() if callable(get) else None
    beacon = getattr(engine, 'status_beacon', None)
    if beacon is None or not getattr(engine, 'node_call', None):
        return None
    data = beacon.collect()
    return {'nodes': int(data.get('nodes', 0)),
            'neighbours': [(str(c), q) for c, q in data.get('neighbours', [])]}


def collect_routes(core, limit: int = 50):
    """ [(node call, alias, neighbour call, quality)] best first; hidden nodes (#alias) and PoPT-internal or
    hidden links left out (what NODES broadcasts anyway). None without NET/ROM. """
    get = getattr(core, 'get_routing_engine', None)
    engine = get() if callable(get) else None
    db = getattr(engine, 'db', None)
    if db is None or not getattr(engine, 'node_call', None):
        return None
    out = []
    for node in list(db.nodes.values()):
        if node.hidden:
            continue
        quality, peer = db.find_best(node.call)
        if not quality or peer is None or peer.internal or peer.hidden:
            continue
        out.append((str(node.call), str(node.alias or ''), str(peer.call), int(quality)))
    out.sort(key=lambda r: (r[3], r[0]))
    return out[:limit]


def collect_state(core):
    """ {'ports': (running, configured) of the radio ports, 'bbs': bool, 'netrom': bool} now """
    from core.notify import port_states
    hub = _stats(core)
    prov = hub.get_provider('ports') if hub is not None else None
    radio = None
    if prov is not None and hasattr(prov, 'port_kind'):
        states = {pid: up for pid, up in port_states(core).items() if prov.port_kind(pid) == 'radio'}
        radio = (sum(1 for up in states.values() if up), len(states))
    get_bbs = getattr(core, 'get_bbs', None)
    get_eng = getattr(core, 'get_routing_engine', None)
    engine = get_eng() if callable(get_eng) else None
    return {'ports': radio, 'bbs': (get_bbs() if callable(get_bbs) else None) is not None,
            'netrom': bool(getattr(engine, 'node_call', None))}


def collect_forward(core, now: float):
    """ [(partner, pn_tx, pn_rx, bl_tx, bl_rx, queued)] from the BBS statistics (counters since the last reset:
    the BBS keeps no month), None without them """
    hub = _stats(core)
    if hub is None:
        return None
    mails = hub.table('bbs', 'mails', now - 1.0, now)
    links = hub.table('bbs', 'links', now - 1.0, now)
    if mails is None:
        return None
    queued = {row[0]: row[3] for row in (getattr(links, 'rows', None) or ())}
    return [(str(r[0]), r[1], r[3], r[2], r[4], queued.get(r[0], 0)) for r in mails.rows]


FR_DAYS = 30
FR_MIN_N = 2                    # Security KANN 1: at least 2 paths per row
_CALL_OK = frozenset('ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789')
_REGION_OK = _CALL_OK | {'#', '.'}


def _is_call(text: str) -> bool:
    return 3 <= len(text) <= 6 and set(text) <= _CALL_OK and any(c.isdigit() for c in text)


def fwd_routes(route_data: dict, now: float, limit: int = 16) -> list:
    """ PRIO 129 b: [(target, tkind, via, hops, n30)] from bbs.get_fwd_route_data(). Positive list
    (doc/specs/popt_status_block.txt 5): BBS calls, calls of configured forward partners, H regions, counts.
    Paths seen in the last FR_DAYS days, without loops; per (BBS, via); a BBS that does not get a row of its own
    is counted under its region (tkind R). hops: median; n30: paths on this way. Sorted by n30, then target.
    Security SOLL 1 (SECURITY>SCHEDULER-5): a BBS target only when it is shown to be a BBS - a forward partner or a
    hop of a stored path (R: lines; destBBS is the last R: hop), never just the @ of a mail; else the row is left out.
    KANN 1: rows with n30 < FR_MIN_N are left out (no single-mail metadata). """
    since = now - FR_DAYS * 86400
    partners = {str(c).upper().split('-')[0] for c in ((route_data or {}).get('partners') or {})}
    paths = [p for p in ((route_data or {}).get('paths') or []) if isinstance(p, dict)]
    hops_seen = set(partners)
    for p in paths:
        path = p.get('path')
        if isinstance(path, (list, tuple)):
            hops_seen.update(str(c).upper() for c in path)  # every hop is from an R: line (db _fwd_paths_insert)
    groups = {}
    for p in paths:
        try:
            path = [str(c).upper() for c in p.get('path') or []]
            seen = p.get('seen')
            if p.get('loop') or not path or seen is None or seen < since:
                continue
            via, dest, region = path[0], str(p.get('dest') or '').upper(), str(p.get('region') or '').upper()
            if via not in partners or not _is_call(via) or not _is_call(dest) or dest not in hops_seen:
                continue
            hops = int(p.get('hops') or 0)
        except (TypeError, ValueError, AttributeError):
            continue
        if not (region and len(region) <= 30 and '.' in region and set(region) <= _REGION_OK):
            region = ''
        groups.setdefault((dest, via), {'region': region, 'hops': []})['hops'].append(max(0, min(hops, 99)))
    rows = sorted(groups.items(), key=lambda kv: (-len(kv[1]['hops']), kv[0]))
    out, regions = [], {}
    for n, ((dest, via), g) in enumerate(rows):
        if n < limit:
            out.append([dest, 'B', via, g['hops']])
        elif g['region']:
            regions.setdefault((g['region'], via), []).extend(g['hops'])
    out += [[region, 'R', via, hops] for (region, via), hops in regions.items()]
    result = []
    for target, kind, via, hops in out:
        hops = sorted(hops)
        result.append((target, kind, via, hops[len(hops) // 2], min(len(hops), 99999)))
    result = [r for r in result if r[4] >= FR_MIN_N]
    result.sort(key=lambda r: (-r[4], r[0], r[2]))
    return result[:limit]


def collect_fwd_routes(core, now: float):
    """ fwd_routes of the running BBS; None without a BBS """
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    get = getattr(bbs, 'get_fwd_route_data', None)
    if not callable(get):
        return None
    return fwd_routes(get(now), now)


def collect_station(core):
    from cfg.constant import VER
    from core.notify import station_call
    call, bbs_addr = station_call(), ''
    get_bbs = getattr(core, 'get_bbs', None)
    bbs = get_bbs() if callable(get_bbs) else None
    if bbs is not None:
        bbs_addr = str(getattr(bbs, '_own_bbs_address', '') or '').strip('.')
    return {'call': call, 'bbs': bbs_addr, 'version': VER, **_location()}


def _location() -> dict:
    """ locator and QTH of the general settings ('' when not set or not readable: the line is left out) """
    from cfg.popt_config import POPT_CFG
    out = {}
    for key, get in (('locator', 'get_guiCFG_locator'), ('qth', 'get_guiCFG_qth')):
        try:
            value = getattr(POPT_CFG, get)()
        except Exception as ex:     # noqa: BLE001  one setting missing leaves only its line out
            logger.debug(f'Status report: {key}: {ex!r}')
            value = ''
        out[key] = '' if value is None or str(value).strip() in ('', 'None') else str(value).strip()[:40]
    return out


def collect(core, period: tuple, note: str = '', journal=None, now: float = None) -> dict:
    """ All sections; a section whose source fails or is missing is None ('no data') """
    start, end = period_range(period)
    now = time.time() if now is None else now
    data = {'period': period, 'note': note}
    parts = (
        ('station', lambda: collect_station(core)),
        ('uptime',  lambda: journal.uptime(start, end, now) if journal is not None else None),
        ('state',   lambda: collect_state(core)),
        ('routes',  lambda: collect_routes(core)),
        ('forward', lambda: collect_forward(core, now)),
        ('fwd_routes', lambda: collect_fwd_routes(core, now)),
        ('ports',   lambda: collect_ports(core, start, end)),
        ('conn',    lambda: collect_conn(core, start, end)),
        ('heard',   lambda: collect_heard(core, start, end)),
        ('bbs',     lambda: collect_bbs(core, start, end)),
        ('netrom',  lambda: collect_netrom(core)),
        ('uptime_since', lambda: journal.since() if journal is not None else ''),     # R68: why 'no data'
        ('heard_since', lambda: heard_since(core)),
    )
    for name, fnc in parts:
        try:
            data[name] = fnc()
        except Exception as ex:     # one missing source leaves only its section empty
            logger.debug(f"Status report: {name}: {ex!r}")
            data[name] = None
    return data


# ---------------------------------------------------------------- render (pure)
def _no_data(t: dict, since) -> str:
    """ 'no data', with the day its source began when known (R68: a month before the journal / day masks) """
    return t['no_data_since'].format(d=since) if since else t['no_data']


def _section(lines, title):
    lines += ['', title, '-' * len(title)]


def _render(data: dict, t: dict, top: int) -> list:
    st = data.get('station') or {}
    call = str(st.get('call') or '')
    period = period_text(data['period'])
    lines = []
    head = banner(call)
    info = [t['title'], f"{t['week' if is_weekly(data['period']) else 'month']}:   {period}", f"{t['station']}: {call}",
            f"{t['version']}:    {st.get('version', '')}"]
    if head:
        width = max(len(h) for h in head)
        info += [''] * (len(head) - len(info))
        lines += [f'{h:<{width}}    {i}'.rstrip() for h, i in zip(head, info)]
    else:
        lines += info
    lines.append('=' * LINE_MAX)

    _section(lines, t['sec_station'])
    lines.append(f"  {t['call']:<12}{call}")
    if st.get('bbs'):
        lines.append(f"  {t['bbs']:<12}{st['bbs']}")
    for key in ('locator', 'qth'):      # from the general settings; a missing one is left out
        if st.get(key):
            lines.append(f"  {t[key]:<12}{st[key]}")

    _section(lines, t['sec_up'])
    up = data.get('uptime')
    if up is None:
        lines.append(f"  {_no_data(t, data.get('uptime_since'))}")
    else:
        extra = '' if up['complete'] else '  ' + t['up_part'].format(d=up.get('since', '-'))
        lines.append(f"  {t['up_pct']:<20}{up['pct']:>9.1f} %{extra}")
        lines.append(f"  {t['down']:<20}{_duration(up['down_s']):>11}")

    _section(lines, t['sec_state'])
    st_now = data.get('state')
    if st_now is None:
        lines.append(f"  {t['no_data']}")
    else:
        ports_now = st_now.get('ports')
        if ports_now is not None:
            lines.append(f"  {t['st_ports']:<20}{ports_now[0]:>5} / {ports_now[1]}")
        lines.append(f"  {t['st_bbs']:<20}{t['on'] if st_now.get('bbs') else t['off']:>5}")
        lines.append(f"  {t['st_nr']:<20}{t['on'] if st_now.get('netrom') else t['off']:>5}")

    _section(lines, t['sec_ports'])
    ports = data.get('ports')
    if not ports:
        lines.append(f"  {t['no_data']}")
    else:
        lines.append(f"  {t['port']:>4}  {t['type']:<12}{t['baud']:>7}{t['frames']:>12}{t['load']:>9}"
                     f"{t['tx']:>7}")
        for row in ports[:top]:
            baud = str(row['baud']) if isinstance(row['baud'], int) else '-'
            tx = row.get('tx')
            tx_txt = '-' if tx is None else f'{float(tx):.1f}'      # '-' = no data, never 0
            if row['frames'] is None:       # no statistics row of the port in the month (R68)
                lines.append(f"  {row['port']:>4}  {to_ascii(row['type'])[:11]:<12}{baud[:7]:>7}  {t['no_data']}")
                continue
            lines.append(f"  {row['port']:>4}  {to_ascii(row['type'])[:11]:<12}{baud[:7]:>7}"
                         f"{_num(row['frames']):>12}{float(row['load'] or 0):>9.1f}{tx_txt:>7}")
        if len(ports) > top:
            lines.append('  ' + t['more'].format(n=len(ports) - top))

    _section(lines, t['sec_conn'])
    conn = data.get('conn')
    if conn is None:
        lines.append(f"  {t['no_data']}")
    else:
        lines.append(f"  {t['conn_in']:<16}{_num(conn[0]):>10}")
        lines.append(f"  {t['conn_out']:<16}{_num(conn[1]):>10}")
    heard = data.get('heard')      # always a line (R68: it was left out when connects had no data either)
    heard_txt = _num(heard) if heard is not None else _no_data(t, data.get('heard_since'))
    lines.append(f"  {t['heard']:<18}{heard_txt:>8}")

    _section(lines, t['sec_bbs'])
    bbs = data.get('bbs')
    if bbs is None:
        lines.append(f"  {t['no_data']}")
    else:
        for key in ('mails', 'partners', 'queued'):
            lines.append(f"  {t[key]:<20}{_num(bbs.get(key)):>10}")

    _section(lines, t['sec_nr'])
    nr = data.get('netrom')
    if nr is None:
        lines.append(f"  {t['no_data']}")
    else:
        lines.append(f"  {t['nodes']:<20}{_num(nr['nodes']):>10}")
        nbs = nr.get('neighbours') or []
        if nbs:
            lines.append(f"  {t['neighbour']:<10}{t['quality']:>5}")
            for nb_call, qual in nbs[:top]:
                lines.append(f"  {to_ascii(nb_call)[:9]:<10}{_num(qual):>5}")
            if len(nbs) > top:
                lines.append('  ' + t['more'].format(n=len(nbs) - top))
        routes = data.get('routes') or []
        if routes:
            lines += ['', f"  {t['routes']}",
                      f"  {t['dest']:<10}{t['alias']:<8}{t['via']:<10}{t['quality']:>6}"]
            for dest, alias, via, qual in routes[:top]:
                lines.append(f"  {to_ascii(dest)[:9]:<10}{to_ascii(alias)[:6]:<8}{to_ascii(via)[:9]:<10}"
                             f"{_num(qual):>6}")
            if len(routes) > top:
                lines.append('  ' + t['more'].format(n=len(routes) - top))

    fwd = data.get('forward')
    if fwd:
        _section(lines, t['sec_fwd'])
        lines.append(f"  {t['partner']:<10}{t['pn']:>14}{t['bl']:>14}{t['queue']:>9}")
        for partner, pn_tx, pn_rx, bl_tx, bl_rx, queued in fwd[:top]:
            lines.append(f"  {to_ascii(partner)[:9]:<10}{_num(pn_tx) + '/' + _num(pn_rx):>14}"
                         f"{_num(bl_tx) + '/' + _num(bl_rx):>14}{_num(queued):>9}")
        if len(fwd) > top:
            lines.append('  ' + t['more'].format(n=len(fwd) - top))

    note = note_lines(data.get('note', ''))
    if note:
        _section(lines, t['sec_note'])
        lines += ['  ' + n for n in note]

    footer = list(t['footer'])
    if data.get('dist'):
        footer[1] = t['footer_dist'].format(dist=data['dist'])
    lines += ['', '-' * LINE_MAX] + footer
    return lines


def render(data: dict, lang: str = 'EN', block: bool = True, now: float = None) -> tuple:
    """ (subject, text): lines <= LINE_MAX, printable ASCII, text <= SIZE_MAX (tables shortened).
        block: the machine readable block (core/notify/status_block.py) is appended at the very end. """
    t = _texts(lang)
    st = data.get('station') or {}
    subject = to_ascii(t['subject'].format(call=st.get('call', ''), period=period_text(data['period'])))
    tail = ''
    if block:
        from core.notify.status_block import build_block
        tail = build_block(data, now)
        tail = '\n' + tail + '\n' if tail else ''
        if not tail:
            logger.warning("Status report: the machine block does not fit the reader limits; left out (please report)")
        if mask_ips(tail) != tail:          # checked before sending: a masked block would fail its crc
            logger.warning("Status report: an IP address was found in the machine block; block left out "
                           "(please report)")
            tail = ''
    text = ''
    for top in (TOP_STEPS_WEEKLY if is_weekly(data['period']) else TOP_STEPS):
        lines = [to_ascii(line).rstrip()[:LINE_MAX] for line in _render(data, t, top)]
        text = '\n'.join(lines) + '\n'
        if len(text) + len(tail) <= SIZE_MAX:
            break
    text = text[:SIZE_MAX - len(tail)]
    return guard(subject[:SUBJECT_MAX]), guard(text) + tail


def guard(text: str) -> str:
    """ Last line of defence: no IP address leaves in plain text; a hit means a gap in the positive list """
    masked = mask_ips(text)
    if masked != text:
        logger.warning("Status report: an IP address was found in the report and masked (please report)")
    return masked


# ---------------------------------------------------------------- job (ticked by the notify hub)
_current = None


def set_current_job(job):
    """ The job of the running PoPT (core/notify/__init__.create_notify), for the preview of the settings """
    global _current
    _current = job


def current_job():
    return _current


class StatusReportJob:
    """ Builds and hands in the report once a month. tick() is cheap and never raises. """

    def __init__(self, get_cfg, core, get_bbs, lang=report_lang, clock=time.time, threaded=True, journal=None):
        self._get_cfg = get_cfg             # -> notify cfg (dict)
        self._core = core
        self._get_bbs = get_bbs
        self._journal = journal             # core/notify/uptime.UptimeJournal or None
        self._lang = lang
        self._clock = clock
        self._threaded = threaded
        self._next_check = 0.0
        self._done = None                   # period handed in (or given up) in this run
        self._tries = {}                    # period: failed attempts
        self._worker = None
        self._problem = None

    def cfg(self) -> dict:
        try:
            return normalize_report_cfg((self._get_cfg() or {}).get('status_report'))
        except Exception:                   # no readable config: report off
            return normalize_report_cfg(None)

    def due(self, now: float = None):
        """ The period to report now, or None """
        now = self._clock() if now is None else now
        if not self.cfg()['enabled']:
            return None
        weekly = self.cfg()['interval'] == 'weekly'
        dt = datetime.fromtimestamp(now)
        if not is_due_time(dt, weekly):
            return None
        period = prev_period(dt, weekly)
        return None if period == self._done else period

    def tick(self, now: float = None):
        now = self._clock() if now is None else now
        if now < self._next_check:
            return
        self._next_check = now + CHECK_S
        if self._worker is not None and self._worker.is_alive():
            return
        try:
            period = self.due(now)
        except Exception as ex:
            logger.debug(f"Status report: due: {ex!r}")
            return
        if period is None:
            return
        if not self._threaded:
            self.run(period)
            return
        self._worker = threading.Thread(target=self.run, args=(period,), name='StatusReport', daemon=True)
        self._worker.start()

    def build(self, period: tuple, note: str = None, dist: str = None) -> tuple:
        """ (subject, text) of a period, also for the preview (note: the one of the form) """
        cfg = self.cfg()
        note = cfg['note'] if note is None else note
        data = collect(self._core, period, note, self._journal, self._clock())
        data['dist'] = cfg['dist'] if dist is None else dist
        return render(data, self._lang(), now=self._clock())

    def preview_period(self, interval: str = None) -> tuple:
        """ interval: the one of the form (PRIO 129 e), None = the stored one """
        interval = interval or self.cfg()['interval']
        return prev_period(datetime.fromtimestamp(self._clock()), interval == 'weekly')

    def run(self, period: tuple) -> bool:
        cfg = self.cfg()
        try:
            subject, text = self.build(period)
        except Exception as ex:
            logger.error(f"Status report {period_text(period)}: not built: {ex!r}")
            return self._failed(period)
        bbs = None
        try:
            bbs = self._get_bbs() if callable(self._get_bbs) else None
        except Exception as ex:
            logger.debug(f"Status report: BBS: {ex!r}")
        hand_in = getattr(bbs, 'queue_system_bulletin', None)
        if not callable(hand_in):
            self._log_problem('BBS not running' if bbs is None else 'BBS cannot take system bulletins')
            return False                    # again at the next check, no try counted
        try:
            station = ((collect_station(self._core) or {}).get('call') if self._core is not None else '') or ''
            call = report_call(bbs, station)
            old = bid(station, period)
            if old != bid(call, period) and sent_before(bbs, old):
                logger.info(f"Status report {period_text(period)}: already handed in with the BID of the station")
                self._problem = None
                self._done = period
                return True
            if cfg['dist']:                 # into the network: only when the sysop set it (tab asks first)
                try:
                    ok = bool(hand_in(cfg['topic'], subject, text, bid(call, period), dist=cfg['dist']))
                except TypeError:           # BBS without the distributor parameter
                    self._log_problem('BBS cannot send to a distributor')
                    return False
            else:
                ok = bool(hand_in(cfg['topic'], subject, text, bid(call, period)))
        except Exception as ex:             # e.g. BBS DB error: counts as a try, the worker must not die
            logger.warning(f"Status report {period_text(period)}: not handed to the BBS: {ex!r}")
            return self._failed(period)
        if not ok:
            return self._failed(period)
        self._problem = None
        self._done = period
        logger.info(f"Status report {period_text(period)}: handed to the BBS ({cfg['topic']})")
        return True

    def _failed(self, period) -> bool:
        n = self._tries.get(period, 0) + 1
        self._tries[period] = n
        if n >= MAX_TRIES:
            self._done = period
            logger.warning(f"Status report {period_text(period)}: given up after {n} attempts")
        return False

    def _log_problem(self, problem):
        if problem != self._problem:
            self._problem = problem
            logger.warning(f"Status report: {problem}")
