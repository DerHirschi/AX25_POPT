"""
PRIO 153 T4 (bbs_netx.md 3.11): the WP server and the WP ask inside the BBS - the pure parts are bbs_wp_server and
bbs_wp_ask; this module holds the BBS side (service intake, PN out over the session partner, cron, sysop note).

    on_wp_pn(bbs, record) -> 'answer' | 'served' | ''      in BBS._read_wp_pn, before the WP update reader
        'answer': the PN belonged to our open request at its session partner: its lines are read as rank W
        'served': a request answered (or refused by a limit); its update lines are read as before
        '':       neither - the reader goes on as before
    ask_task(bbs, now=None) -> int                          cron: the due request PNs (and the automatic runs)
    server_note(bbs) -> bool                                once after the update: WP server available, off

Requests come only by forward (the service intake; a local PN to WP@<own box> is refused since NETX S1). The answer
goes back over the partner of the session that brought the request (record['partner']), never to an address the
mail names. Audit 'bbs_wp_server' without contents.
"""
import logging
import re
import time

from bbs.bbs_cfg_compat import new_key
from bbs.bbs_constant import GET_MSG_STRUC
from cfg.log_helpers import Throttle, log_throttled
from cfg.logger_config import BBS_LOG

SUBJECT = 'WP Reply'
REQUEST_SUBJECT = 'WP Request'
ASK_EVERY_S = 60
ROWS_PAGE = 500
ROWS_MAX = 20000            # rows the server looks at, at most (the own users with U/M fields)
LOG_TAG = 'BBS WP: '
NOTE_KEY = 'wp_server_noted'    # pms config: the sysop was told once that the WP server is off after the update


def _day_log(bbs):
    """ one log line a day per key - state of this BBS, not of the module (KOORDINATION>BBS-239) """
    throttle = bbs.__dict__.get('_wp_day_log')
    if throttle is None:
        throttle = bbs._wp_day_log = Throttle(interval=86400)
    return throttle


def _base(call) -> str:
    return str(call or '').strip().upper().split('.')[0].split('-')[0]


def _text(value) -> str:
    return value.decode('latin-1', 'replace') if isinstance(value, (bytes, bytearray)) else str(value or '')


# ---------------------------------------------------------------------------------------------------- the server
def ask_on(bbs) -> bool:
    """ 3.11.2 (R83 F5): the box key wp_ask - WP queries at all, button and automatic; fail closed (only True) """
    try:
        return new_key(getattr(bbs, '_pms_cfg', {}) or {}, 'wp_ask') is True
    except Exception:       # noqa: BLE001 - an unreadable config never asks
        return False


def server_on(bbs) -> bool:
    return bool(new_key(getattr(bbs, '_pms_cfg', {}) or {}, 'wp_server'))


def _rows_fnc(bbs):
    """ the rows WP out may send (user DB wp_rows: own users, U/M fields, public), paged """
    def rows():
        try:
            fnc = getattr(bbs.get_userDB(), 'wp_rows', None)
        except Exception:       # noqa: BLE001 - no user DB: nothing to answer with
            return []
        if not callable(fnc):
            return []
        out, cursor = [], 0
        while len(out) < ROWS_MAX:
            page, nxt = fnc(cursor, ROWS_PAGE)
            out += list(page or [])
            if not page or nxt == cursor:
                break
            cursor = nxt
        return out
    return rows


def get_server(bbs):
    server = bbs.__dict__.get('_wp_server')
    if server is None:
        from bbs.bbs_wp_server import WpServer
        server = bbs._wp_server = WpServer(_rows_fnc(bbs), own=str((bbs._pms_cfg or {}).get('user', '') or ''))
    return server


def _kind(requests: list) -> str:
    if '?' in requests:
        return 'all'
    return 'pattern' if any(r.endswith('*') for r in requests) else 'call'


def _audit(sender_bbs, kind, lines, answered, reason):
    try:
        from core.security import get_security
        get_security().audit('bbs', 'bbs_wp_server', call=sender_bbs, kind=kind, lines=lines,
                             answered='yes' if answered else 'no', reason=reason)
    except Exception as ex:     # noqa: BLE001
        BBS_LOG.error(LOG_TAG + f'audit bbs_wp_server: {ex!r}')


def _serve(bbs, record: dict, requests: list) -> bool:
    from bbs.bbs_wp_server import OK
    partner = _base(record.get('partner'))
    sender = _base(record.get('sender'))
    sender_bbs = _text(record.get('sender_bbs')).strip().upper() or partner
    lines, why = get_server(bbs).answer(record.get('msg', b''), sender, partner)
    kind = _kind(requests)
    if why != OK:
        _audit(_base(sender_bbs), kind, 0, False, why)
        log_throttled(BBS_LOG, logging.INFO, f'wp_server_{why}', LOG_TAG + f'request of {sender}@{sender_bbs} '
                                                                           f'over {partner} not answered: {why}',
                      throttle=_day_log(bbs))
        return False
    if not any(ln.startswith('On ') or ln.startswith('***') for ln in lines):
        # KOORDINATION>BBS-264: nothing new since the last '?' and no pattern hit - no reply with only the footer
        # (a named call without a hit still gets its '*** not found' line, as FBB)
        _audit(_base(sender_bbs), kind, 0, False, 'nothing_new')
        return False
    first = _first_box(record.get('path'))
    if first and first != partner and first != _base(sender_bbs):
        BBS_LOG.info(LOG_TAG + f'request of {sender}: first R: line names {first}, answered over the session '
                               f'partner {partner}')
    ok = _send_pn(bbs, partner, sender, sender_bbs, SUBJECT, lines)
    _audit(_base(sender_bbs), kind, sum(1 for ln in lines if ln.startswith('On ')), ok, why if ok else 'not_queued')
    return ok


def _first_box(path) -> str:
    for line in list(path or [])[:1]:
        text = _text(line)
        if '@:' in text:
            rest = text.split('@:', 1)[1].split()
            return _base(rest[0]) if rest else ''
    return ''


def _send_pn(bbs, partner: str, to_call: str, to_bbs: str, subject: str, lines: list) -> bool:
    """ one PN from WP of this box, queued for `partner` only (never another way) """
    from bbs import bbs_submit as submit
    pcfg = (bbs._fwd_cfg or {}).get(partner) or {}
    to_at = submit.full_address(to_bbs, str(bbs._pms_cfg.get('user', '') or ''),
                                partner_regio=str(pcfg.get('regio', '') or '') if _base(to_bbs) == partner else '')
    if not to_at and str(to_bbs or '').strip().upper() == partner and submit.is_call(partner):
        # TESTWACHE-155 (2): a partner configured without a regio - its bare call, the PN goes to it directly
        to_at = partner
        log_throttled(BBS_LOG, logging.WARNING, f'wp_pn_bare_{partner}',
                      LOG_TAG + f'{subject} to {to_call}@{partner}: partner without regio, bare call used',
                      throttle=_day_log(bbs))
    if not to_at:
        log_throttled(BBS_LOG, logging.WARNING, f'wp_pn_addr_{partner}',
                      LOG_TAG + f'PN to {to_call}@{to_bbs}: no H address, not sent')
        return False
    out_msg = GET_MSG_STRUC()
    out_msg.update(dict(message_type='P', sender='WP', sender_bbs=str(bbs._own_bbs_address), receiver=to_call,
                        recipient_bbs=to_at, subject=subject, flag='S+',
                        msg=('\r'.join(lines) + '\r').encode('ascii', 'replace')))
    mid = bbs.new_msg(out_msg)          # a machine mail: no footer
    if not mid or not bbs.add_local_msg_to_fwd_by_id(mid, fwd_bbs_call=partner):
        BBS_LOG.error(LOG_TAG + f'PN to {to_call}@{to_at} over {partner}: not queued (MID {mid})')
        return False
    BBS_LOG.info(LOG_TAG + f'{subject}: {len(lines)} line(s) to {to_call}@{to_at} over {partner} (MID {mid})')
    return True


# ---------------------------------------------------------------------------------------------------- asking
def get_ask(bbs):
    ask = bbs.__dict__.get('_wp_ask')
    if ask is None:
        from bbs.bbs_wp_ask import WpAsk
        from cfg.constant import CFG_bbs_data_path
        ask = bbs._wp_ask = WpAsk(CFG_bbs_data_path)
    return ask


def _is_popt(bbs, partner: str) -> bool:
    try:
        return bool(bbs.get_partner_sid().is_popt(partner))
    except Exception:       # noqa: BLE001 - unknown: the FBB form (works at both)
        return False


def _answer(bbs, record: dict) -> bool:
    """ SECURITY>BBS-117 SOLL 2: the session partner (record['partner']) is the asked partner """
    partner = _base(record.get('partner'))
    ask = bbs.__dict__.get('_wp_ask')
    if ask is None or not (ask.state(partner) or {}).get('open'):
        return False
    from bbs import bbs_wp
    res = bbs_wp.parse_answer(record.get('msg', b''))
    if not ask.answer_in(partner, record.get('partner'), [r['call'] for r in res.rows]):
        return False
    bbs.get_wp_in().read_answer(record, res)
    return True


def on_wp_pn(bbs, record: dict) -> str:
    from bbs.bbs_wp_server import parse_request
    requests = parse_request(record.get('msg', b''))
    if not requests and _answer(bbs, record):       # TESTWACHE-155 (1): a request is never our answer
        return 'answer'
    if not requests or not server_on(bbs):
        return ''
    if _base(record.get('sender_bbs')) == _base((bbs._pms_cfg or {}).get('user')):
        return ''                       # a mail of PoPT itself
    _serve(bbs, record, requests)
    return 'served'


def ask_task(bbs, now=None) -> int:
    """ cron: end the runs of partners that are gone or off, start the automatic ones, send the due requests """
    now = time.time() if now is None else now
    if now < bbs.__dict__.get('_wp_ask_next', 0):
        return 0
    bbs._wp_ask_next = now + ASK_EVERY_S
    ask, sent = get_ask(bbs), 0
    cfg = dict(bbs._fwd_cfg or {})
    for partner in list(getattr(ask, '_runs', {})):
        pcfg = cfg.get(partner)
        if pcfg is None or not pcfg.get('pn_fwd', True):
            ask.end(partner)
    if not ask_on(bbs):
        return 0                        # F5: switched off - no automatic start, no request PN (the runs wait)
    for partner, pcfg in cfg.items():
        partner = _base(partner)
        popt = _is_popt(bbs, partner)
        if new_key(pcfg or {}, 'wp_ask_auto'):
            _auto(bbs, ask, partner, pcfg or {}, now)
        lines = ask.next_request(partner, popt=popt)
        if not lines:
            continue
        if _send_pn(bbs, partner, 'WP', partner, REQUEST_SUBJECT, lines):
            sent += 1
        else:
            BBS_LOG.warning(LOG_TAG + f'WP ask at {partner} ended: the request PN could not be queued')
            ask.end(partner)
    return sent


def _auto(bbs, ask, partner: str, pcfg: dict, now: float):
    """ 3.11.2 automatic (wp_ask_auto): only after a SID was read and it is not PoPT (a PoPT partner is asked by
        NETX); the first time 'all' (the patterns), later the need list, at most once a week """
    try:
        sid = bbs.get_partner_sid().get(partner)
    except Exception:       # noqa: BLE001 - SID store not readable: no automatic ask
        return
    if not sid or _is_popt(bbs, partner):
        return
    run, gap = ask.state(partner), new_key(pcfg, 'wp_ask_gap_h')
    if run is None:
        ask.start(partner, auto=True, gap_h=gap)
        return
    if not run.get('ended') or now - float(run['ended']) < NEED_EVERY_S:
        return
    need = need_take(bbs)
    if need and not ask.start(partner, calls=need, gap_h=gap):
        need_add(bbs, need)         # not started: kept for the next partner / week


# ---------------------------------------------------------------------------------------------------- buttons
CALLS_MAX = 100                 # SECURITY>BBS-121: calls / patterns of one button run
_PATTERN_RE = re.compile(r'^[A-Z0-9]{1,3}\*\Z')


class AskRefused(ValueError):
    """ a button refused: the text key """


def _partner_arg(bbs, partner) -> str:
    partner = _base(partner)
    if not partner or partner not in {_base(p) for p in (bbs._fwd_cfg or {})}:
        raise AskRefused('unknown partner')
    return partner


def calls_arg(calls) -> list:
    """ the button's calls: each a call or a pattern of 1-3 characters and '*', at most CALLS_MAX; [] = 'all' """
    from bbs.bbs_submit import is_call
    if not isinstance(calls, (list, tuple)) or len(calls) > CALLS_MAX:
        raise AskRefused(f'calls: a list of at most {CALLS_MAX}')
    out = []
    for call in calls:
        call = str(call or '').strip().upper() if isinstance(call, str) else ''
        if not (is_call(call) or _PATTERN_RE.match(call)):
            raise AskRefused('calls: a call or a pattern like AB*')
        if call not in out:
            out.append(call)
    return out


def _switched_on(bbs):
    if not ask_on(bbs):
        raise AskRefused(OFF_TEXT)


OFF_TEXT = 'WP queries are switched off (box key wp_ask)'


def button_start(bbs, partner, calls) -> bool:
    _switched_on(bbs)
    partner, calls = _partner_arg(bbs, partner), calls_arg(calls)
    pcfg = (bbs._fwd_cfg or {}).get(partner) or {}
    started = get_ask(bbs).start(partner, popt=_is_popt(bbs, partner), calls=calls or None,
                                 gap_h=new_key(pcfg, 'wp_ask_gap_h'))
    try:        # SECURITY: the number of calls only, never the calls ('all' = 0)
        from core.security import get_security
        get_security().audit('bbs', 'bbs_wp_ask', call=partner, calls=len(calls),
                             started='yes' if started else 'no')
    except Exception as ex:     # noqa: BLE001 - the run stands; the audit line is lost, logged
        BBS_LOG.error(LOG_TAG + f'audit bbs_wp_ask: {ex!r}')
    return started


def button_cancel(bbs, partner) -> bool:
    return get_ask(bbs).cancel(_partner_arg(bbs, partner))


def button_restart(bbs, partner) -> bool:
    _switched_on(bbs)
    return get_ask(bbs).restart(_partner_arg(bbs, partner))


def ask_summary(bbs) -> dict:
    """ SECURITY>BBS-121: per configured partner counters only, never the lists of calls. Reads only a loaded state
        (the cron loads it within a minute of the start); a query never creates the file. """
    ask, out, cfg = bbs.__dict__.get('_wp_ask'), {}, getattr(bbs, '_fwd_cfg', None)
    if ask is None or not isinstance(cfg, dict):
        return out
    for partner in sorted({_base(p) for p in cfg}):
        run = ask.state(partner)
        if not run:
            continue
        done = dict(run.get('done') or {})
        out[partner] = dict(kind=run.get('kind', ''), requests=int(run.get('requests', 0)),
                            open=bool(run.get('open')), done=len(done),
                            no_answer=sum(1 for v in done.values() if v == -1), cut=len(run.get('cut') or []),
                            todo=len(run.get('todo') or []), start=float(run.get('start') or 0),
                            ended=float(run.get('ended') or 0), next=float(run.get('next') or 0))
    return out


# ---------------------------------------------------------------------------------------------------- need list
NEED_MAX = 200                  # PN recipients without a way, in memory (lost on a restart: asked again later)
NEED_EVERY_S = 7 * 86400


def need_add(bbs, calls):
    """ PN recipients whose mail found no way (the forward lookup's no_way) """
    from bbs.bbs_submit import is_call
    need = bbs.__dict__.setdefault('_wp_need', {})
    for call in calls:
        call = _base(call)
        if is_call(call) and call not in need and len(need) < NEED_MAX:
            need[call] = True


def need_take(bbs) -> list:
    need = bbs.__dict__.get('_wp_need') or {}
    out = list(need)
    need.clear()
    return out


# ---------------------------------------------------------------------------------------------------- the note
def _save_note(apply_lock=None):
    """ the mark into the BBS config, saved (as the 3.16 notes); an error: told again after a restart. Under the
        save lock of the box (BBS._APPLY_LOCK): this read-modify-write never brings back a rule another path
        (NETX stage 2 undo, a settings save) took out in between (review of A6 stage 2, F6) """
    try:
        from cfg.popt_config import POPT_CFG
        if apply_lock is not None and not apply_lock.acquire(timeout=10):
            raise TimeoutError('BBS config save lock busy')
        try:
            cfg = dict(POPT_CFG.get_BBS_cfg() or {})
            cfg[NOTE_KEY] = True
            POPT_CFG.set_BBS_cfg(cfg)
            POPT_CFG.request_save()
        finally:
            if apply_lock is not None:
                apply_lock.release()
    except Exception as ex:     # noqa: BLE001
        log_throttled(BBS_LOG, logging.WARNING, 'wp_server_note_save', LOG_TAG + f'note mark: {ex!r}')


# where the switch is (KOORDINATION>BBS-262): the English GUI texts, the same path as the PN bbs_spn_wp_server_note
LOG_PATH = 'BBS -> BBS settings -> Housekeeping -> Exchange / reroute -> Answer WP requests'


def server_note(bbs) -> bool:
    """ once after the update: a kept config has the WP server off - one PN to the sysop and one log line """
    pms = bbs._pms_cfg or {}
    if 'wp_server' in pms or pms.get(NOTE_KEY):
        return False
    pms[NOTE_KEY] = True
    _save_note(getattr(type(bbs), '_APPLY_LOCK', None))
    from bbs.bbs_sysop_text import spn
    text = spn('bbs_spn_wp_server_note')
    BBS_LOG.info(LOG_TAG + 'WP server available, off after the update: ' + LOG_PATH)
    bbs.send_sysop_msg(spn('bbs_spn_t_wp_server'), text)
    return True
