"""
S2 facade of the PRP admin client (R56 step 2a, KOORDINATION>PRP-58; core/ui_port/REGISTRIEREN.md): the admin
jobs of the PRP admin window (remote commands with an answer) run in the core, the window sees plain rows.

    prp.admin_request  command, admin: an admin request to the remote (sub_op of ADMIN_SUB_OP); the window names it
                       with its own token, the job is found by that token in prp.admin_jobs
    prp.admin_cancel   command, admin: cancels the job of a token
    prp.cache_put      command, admin: the window's value for a cache key (after a save, assembled logs)
    prp.admin_jobs     snapshot, admin: {uid: {'jobs': [row], 'client': {...}}} - state, progress, eta of every
                       job of the listed stations, admin answer state, link rate, tx stats
    prp.admin_result   query (slow), admin: the result of a finished job (packed, masked)
    prp.cache_keys     query, admin: the cache keys of a station
    prp.cache          query (slow), admin: one cache entry {value, ts, wire_bytes} (packed, masked)
    prp.log_lines      query, admin: the live log records of the remote after a sequence number
    prp.mon_lines      query, admin: the remote monitor frames of the link after a sequence number (step 2b)
    prp.mon_text       query, admin: the same frames with their monitor text, rendered in the core (R62)
    prp.file_save      command, admin: writes a downloaded file (prp/prp_ui_port_files.py)

Masking (KOORDINATION>PRP-58 point 1, fail closed): the config, user database and system info of the remote leave
the core only masked - secrets (cfg_transfer.SECRET_KEY plus *_pw/hash/salt/keys), address keys (host, addr, ip,
axip*, telnet* ...) and any value or key that looks like an IP address or host name become MASK. A request that
would write a masked value (other than a secret, which the remote keeps on MASK) is refused: nothing masked is ever
written back. Below a secret or address key every leaf is masked (S1); logs, statistics and command output of the
remote (GET_LOGS, GET_STATS, RUN_COMMAND, prp.log_lines) leave the core with addresses and secrets masked in the
text (S2, SECURITY>KOORDINATION-267). The client of a link polls in the PRP tasker (PRPremote._tasker), not in
the Tk thread any more.

All local_only (S3: DEV-Security). Tk-free, Python >= 3.8.
"""
import json
import logging
import re

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port import leaks
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query, snapshot
from core.ui_port.streams import pack, unpack
from prp.prp_const import PRP_FLAG, PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP, PRP_OPT_PRP_ADMIN
from prp.prp_dec_fnc import decode_prp_metadata
from prp.prp_station_view import is_station, link_prp
from prp.prp_ui_port import ARGS, STATES_REFRESH_S, _conns, _target

MASK = '********'                       # the remote's own SECRET_MASK (prpAdminMod_config)
TOKEN = re.compile(r'[A-Za-z0-9_-]{1,32}')       # fullmatch: '$' would let a final '\n' through (R73 RE-DOLLAR)
KEY_PARTS, KEY_PART_LEN = 4, 256       # a cache key: the tabs' tuple of texts ('cfg', 'port_cfgs'), as a list
MASKED_OPS = frozenset(('GET_CONFIG', 'SET_CONFIG', 'GET_USERDB', 'SET_USERDB', 'SYS_INFO'))
WRITE_OPS = frozenset(('SET_CONFIG', 'SET_USERDB'))
ARGS_MAX = 64 * 1024                    # bytes of request arguments (packed JSON), more is refused
DEPTH_MAX = 24
# a list of secrets (SECURITY>KOORDINATION-267 S1: api_keys) - the singular forms are in leaks.SECRET_KEY
PLURAL_SECRET = re.compile(r'(?i)(^|[_\-.])(api_?keys|pins|pws|pwds|hashes|salts|(tls|priv\w*)_?keys)($|[_\-.])')
TYPE_TAG = '__t__'                      # the remote's JSON type encoding (prpAdminMod_config._cfg_encode)
TYPE_CODES = frozenset(('t', 's', 'dt', 'td', 'b', 'od'))
TEXT_OPS = frozenset(('GET_LOGS', 'GET_STATS', 'RUN_COMMAND'))     # free text of the remote (S2)


# ------------------------------------------------------------------------------------------------ masking
def _secret_key(key) -> bool:
    if not isinstance(key, str):
        return False
    from prp.prp_admin.prp_admin_modules.prpAdminMod_config import is_secret_key
    return bool(is_secret_key(key) or leaks.SECRET_KEY.search(key) or PLURAL_SECRET.search(key))


def _addr_key(key) -> bool:
    return isinstance(key, str) and bool(leaks.ADDR_KEY.search(key))


def _looks_addr(text: str, file_ctx=False) -> bool:
    return bool(leaks._scan_str('', text, file_name=file_ctx and leaks._is_file_name(text)))


def mask_remote(value, key=None, file_ctx=False, _depth=0, _hide=False):
    """ copy of value: secrets, addresses and what looks like one -> MASK (fail closed: too deep -> MASK).
    SECURITY>KOORDINATION-267 S1: below a secret or address key every leaf is MASK, in nested dicts and lists too
    (the structure stays; the type tags of the remote's encoding stay readable) """
    if _depth > DEPTH_MAX:
        return MASK
    hide = _hide or _secret_key(key) or _addr_key(key)
    if isinstance(value, dict):
        out = {}
        for i, (k, v) in enumerate(value.items()):
            name = k
            if isinstance(k, str) and _looks_addr(k):
                name = f'{MASK}{i}'             # a key that is an address (a peer table keyed by host)
            if hide and k == TYPE_TAG and v in TYPE_CODES:
                out[name] = v                   # {'__t__': 't', 'v': [...]}: the tag says tuple, nothing secret
                continue
            out[name] = mask_remote(v, k, isinstance(k, str) and bool(leaks.FILE_KEY.search(k)), _depth + 1, hide)
        return out
    if isinstance(value, (list, tuple)):
        return [mask_remote(v, None, file_ctx, _depth + 1, hide) for v in value]
    if value in (None, '', b'') or isinstance(value, bool):
        return value
    if hide:
        return MASK
    if isinstance(value, str) and _looks_addr(value, file_ctx):
        return MASK
    if isinstance(value, (bytes, bytearray)) and _looks_addr(bytes(value).decode('latin-1'), file_ctx):
        return MASK                             # K1: bytes are scanned as text too
    return value


def _has_masked(value, key=None, _depth=0) -> bool:
    """ a MASK anywhere a secret key does not explain it (the remote keeps a secret on MASK, nothing else).
    Only the value right under a secret key is explained: the remote's unmask_secrets (prpAdminMod_config) is flat,
    a MASK deeper in a list or dict (S1: {'sys_pw_parm': [MASK, MASK]}) would be stored as text over there - so it
    is refused; the editor sends only the fields that changed, the others of the entry stay writable """
    if _depth > DEPTH_MAX:
        return True
    if isinstance(value, dict):
        return any((isinstance(k, str) and MASK in k) or _has_masked(v, k, _depth + 1) for k, v in value.items())
    if isinstance(value, (list, tuple)):
        return any(_has_masked(v, None, _depth + 1) for v in value)
    if isinstance(value, str) and MASK in value:
        return not (value == MASK and _secret_key(key))
    return False


# ------------------------------------------------------------------------------------------------ jobs
def _client(prp):
    from prp.prp_admin.prpAdmin_client import get_admin_client
    return get_admin_client(prp)


def _job_of(client, token):
    for job in client.get_jobs():
        if getattr(job, 'facade_token', None) == token:
            return job
    return None


def _cache_ops(client) -> dict:
    """ cache key -> sub_op of the request that filled it (decides the masking) """
    ops = getattr(client, '_facade_cache_ops', None)
    if ops is None:
        ops = client._facade_cache_ops = {}
    return ops


def _job_row(client, job) -> dict:
    eta = client.job_eta(job)
    return {'token': getattr(job, 'facade_token', ''), 'id': int(job.id), 'sub_op': str(job.sub_op),
            'label': str(job.label), 'state': str(job.state), 'is_final': bool(job.is_final), 'ok': bool(job.ok),
            'nack': bool(job.nack), 'error': str(job.error or ''), 'unchanged': bool(job.unchanged),
            'v2': bool(job.v2), 'rx_total': int(job.rx_total or 0), 'rx_bytes': int(job.rx_bytes or 0),
            'created': float(job.created), 'sent_at': float(job.sent_at or 0.0), 'done_at': float(job.done_at or 0.0),
            'eta': None if eta is None else float(eta),
            'cache_key': list(job.cache_key) if isinstance(job.cache_key, tuple) else None,
            'has_result': job.result is not None,
            'reason': str((job.result or {}).get('reason', '')) if isinstance(job.result, dict) else ''}


def _tx_stats(prp) -> dict:
    try:
        stats = prp.get_tx_stats()
    except (AttributeError, TypeError):
        return {}
    return {str(k): v for k, v in dict(stats or {}).items() if isinstance(v, (bool, int, float, str))}


@snapshot('prp.admin_jobs', role='admin', refresh_s=STATES_REFRESH_S, local_only=True)
def _admin_jobs(core):
    """ the admin jobs of the listed stations: {uid: {'jobs': [{token, id, sub_op, label, state, ok, error, eta,
    rx_bytes ...}], 'client': {admin_ok, remote_v2, run_cmd_ok, remote_stat_texts, link_rate, tx_stats}}} """
    out = {}
    for _ch, conn in sorted(_conns(core).items(), key=lambda kv: int(kv[0])):
        prp = link_prp(conn) if conn is not None else None
        client = getattr(prp, '_prp_admin_client', None)        # made by the first request of a window
        uid = str(getattr(prp, 'uid', '') or '')
        if client is None or not uid or uid in out:
            continue
        try:
            if not is_station(conn, prp):
                continue
            rate, measured = client.link_rate()
            out[uid] = {'jobs': [_job_row(client, j) for j in client.get_jobs()],
                        'client': {'admin_ok': client.admin_ok, 'remote_v2': client.remote_v2,
                                   'run_cmd_ok': client.run_cmd_ok,
                                   'remote_stat_texts': bool(client.remote_stat_texts()),
                                   'link_rate': [float(rate), bool(measured)], 'tx_stats': _tx_stats(prp)}}
        except (AttributeError, TypeError, KeyError, ValueError) as ex:
            log_throttled(logger, logging.WARNING, 'prp_ui_port_jobs',
                          f'PRP facade: admin jobs on channel {_ch} not readable ({type(ex).__name__})')
    return out


def _checked_key(key) -> tuple:
    """ the cache key of a tab: 1..4 texts of at most 256 characters -> the tuple the client uses """
    if not (isinstance(key, (list, tuple)) and 1 <= len(key) <= KEY_PARTS
            and all(isinstance(p, str) and len(p) <= KEY_PART_LEN for p in key)):
        raise ValueError(f'cache_key: 1..{KEY_PARTS} texts of at most {KEY_PART_LEN} characters')
    return tuple(key)


def _checked_token(token):
    if not isinstance(token, str) or not TOKEN.fullmatch(token):
        raise ValueError('token: 1..32 of A-Z a-z 0-9 _ -')
    return token


@command('prp.admin_request', role='admin', local_only=True, key='token',
         args=dict(ARGS, token=str, sub_op=str, args=(dict, {}), label=(str, ''), cache_key=(list, []),
                   expect_bytes=(int, 0), use_hash=(bool, True)))
def _admin_request(core, ch_id, uid, token, sub_op, args, label, cache_key, expect_bytes, use_hash):
    """ an admin request to the remote station; the job carries the window's token (prp.admin_jobs) """
    from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
    _checked_token(token)
    if sub_op not in ADMIN_SUB_OP:
        raise ValueError(f'unknown sub_op {sub_op!r}')
    if sub_op == 'SHELL':
        raise ValueError('SHELL: only signed by the core, prp.shell_client_send')      # PRIO 104 K6
    key = _checked_key(cache_key) if cache_key else None
    if not 0 <= expect_bytes <= 1 << 30:
        raise ValueError('expect_bytes out of range')
    if len(json.dumps(pack(args), separators=(',', ':'))) > ARGS_MAX:
        raise ValueError('args too large')
    if sub_op in WRITE_OPS and _has_masked(args):
        raise JobFailed('a masked value is never written back - change the value itself')
    prp = _target(core, ch_id, uid)
    client = _client(prp)
    if _job_of(client, token) is not None:
        raise ValueError('token in use')
    if key is not None:
        _cache_ops(client)[key] = sub_op
    job = client.request(sub_op, dict(args), label=label or sub_op, cache_key=key,
                         expect_bytes=expect_bytes or None, use_hash=use_hash)
    job.facade_token = token


@command('prp.admin_cancel', role='admin', local_only=True, key='token', args=dict(ARGS, token=str))
def _admin_cancel(core, ch_id, uid, token):
    """ cancels the admin job of a token (its answer is dropped) """
    client = _client(_target(core, ch_id, uid))
    job = _job_of(client, _checked_token(token))
    if job is None or not client.cancel(job.id):
        raise JobFailed('no open job')


@command('prp.cache_put', role='admin', local_only=True, key='cache_key',
         args=dict(ARGS, cache_key=list, value=object, wire_bytes=(int, 0)))
def _cache_put(core, ch_id, uid, cache_key, value, wire_bytes):
    """ the window's value for a cache key; for masked data (config, users) the core entry is dropped instead
    (a masked value never replaces the remote's real one: the next read fetches it again) """
    cache_key = _checked_key(cache_key)
    client = _client(_target(core, ch_id, uid))
    value = unpack(value)               # packed by the window (bytes, times)
    op = _cache_ops(client).get(cache_key)
    if op is None or op in MASKED_OPS or _has_masked(value):
        client.drop_cache(cache_key)
        return
    client.store_cache(cache_key, value, wire_bytes=wire_bytes)


def mask_text(text: str) -> str:
    """ S2: free text of the remote (logs, statistics, command output) with every IP address, host name and
    'password=...' value replaced """
    from prp.prp_admin.prp_admin_modules.prpAdminMod_log import scrub_secrets
    text = leaks.IPV4.sub(lambda m: MASK if all(int(p) <= 255 for p in m.groups()) else m.group(0), text)
    text = leaks.IPV6.sub(MASK, text)
    text = leaks.HOSTNAME.sub(MASK, text)
    return scrub_secrets(text.encode('utf-8', 'surrogateescape'))[0].decode('utf-8', 'surrogateescape')


def mask_texts(value, key=None, _depth=0):
    """ copy of value: secret and address keys as mask_remote, every text (and bytes) through mask_text """
    if _depth > DEPTH_MAX:
        return MASK
    if isinstance(value, dict):
        return {(mask_text(k) if isinstance(k, str) else k): mask_texts(v, k, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [mask_texts(v, None, _depth + 1) for v in value]
    if value in (None, '', b'') or isinstance(value, bool):
        return value
    if _secret_key(key) or _addr_key(key):
        return mask_remote(value, key)
    if isinstance(value, str):
        return mask_text(value)
    if isinstance(value, (bytes, bytearray)):
        return mask_text(bytes(value).decode('utf-8', 'surrogateescape')).encode('utf-8', 'surrogateescape')
    return value


def _masked_for(op, value):
    if op is None or op in MASKED_OPS:
        return mask_remote(value)
    if op in TEXT_OPS:
        from prp.prp_admin.prpAdmin_v2 import RAW_KEY
        if op == 'GET_LOGS' and isinstance(value, dict) and RAW_KEY in value:
            # a range of 'Logs holen' (op fetch): since R56 2b the core fetches and writes (prp.logs_fetch), the
            # range does not leave it - its length only
            out = mask_texts({k: v for k, v in value.items() if k != RAW_KEY})
            out['raw_len'] = len(value[RAW_KEY] or b'')
            return out
        return mask_texts(value)
    return value


@query('prp.admin_result', role='admin', slow=True, local_only=True, args=dict(ARGS, token=str))
def _admin_result(core, ch_id, uid, token):
    """ the result of a finished job (packed: streams.unpack; config, users, system info masked) """
    client = _client(_target(core, ch_id, uid))
    job = _job_of(client, _checked_token(token))
    if job is None:
        raise JobFailed('no such job')
    if not job.is_final:
        raise JobFailed('job not finished')
    result = job.result
    if job.sub_op == 'FILE_CHUNK_REQ' and isinstance(result, dict):
        from prp.prp_admin.prpAdmin_v2 import RAW_KEY
        raw = result.get(RAW_KEY, result.get('data')) or b''
        result = {k: v for k, v in result.items() if k not in (RAW_KEY, 'data')}
        result['raw_len'] = len(raw)        # the data stays in the core: prp.file_save writes it
    return pack(_masked_for(job.sub_op, result))


@query('prp.cache_keys', role='admin', local_only=True, args=dict(ARGS))
def _cache_keys(core, ch_id, uid):
    """ the cache keys of the station's admin client """
    client = _client(_target(core, ch_id, uid))
    with client._lock:
        keys = list(client._cache)
    return sorted(list(k) for k in keys if isinstance(k, tuple) and all(isinstance(p, str) for p in k))


@query('prp.cache', role='admin', slow=True, local_only=True, args=dict(ARGS, cache_key=list))
def _cache(core, ch_id, uid, cache_key):
    """ one cache entry {value, ts, wire_bytes} (packed; config, users, system info masked), None if not cached """
    cache_key = _checked_key(cache_key)
    client = _client(_target(core, ch_id, uid))
    entry = client.cached(cache_key)
    if entry is None:
        return None
    op = _cache_ops(client).get(cache_key)
    return {'value': pack(_masked_for(op, entry.get('value'))), 'ts': float(entry.get('ts') or 0.0),
            'wire_bytes': int(entry.get('wire_bytes') or 0)}


LOG_LINES_MAX = 200             # records per answer; 'more' asks again


@query('prp.log_lines', role='admin', local_only=True, args=dict(ARGS, seq=(int, 0)))
def _log_lines(core, ch_id, uid, seq):
    """ the live log records of the remote after seq: {seq, records (packed), more, rx_bytes, supported} """
    stream = getattr(_target(core, ch_id, uid), 'prp_log_stream', None)
    if stream is None:
        return {'seq': seq, 'records': [], 'more': False, 'rx_bytes': 0, 'supported': False}
    newest, recs = stream.rx_after(seq, LOG_LINES_MAX)
    more = len(recs) > LOG_LINES_MAX
    recs = recs[:LOG_LINES_MAX]
    return {'seq': recs[-1][0] if more else newest, 'records': pack([mask_texts(rec) for _s, rec in recs]),
            'more': more,
            'rx_bytes': int(stream.rx_bytes), 'supported': bool(stream.remote_supports())}


MON_LINES_MAX = 50              # frames per answer (a frame packs to about 1 kB); 'more' asks again
MON_LAST_MAX = 400              # frames the window shows when a station is chosen
MON_DROP = frozenset(('axip_add',))     # no address of the remote's AXIP peer leaves the core


# R62 (KOORDINATION>PRP-64): no password or clear text of PRP login frames (23/24) nor of PRP admin frames (27: the
# config, user data and logs of other stations, passwords included) leaves the core - neither as payload
# (prp.mon_lines) nor in the text (prp.mon_text). The decoded lines of such items go too; the header line stays
# (the decoder shows no nonce or hash). A frame whose PRP content cannot be read counts as one (fail closed).
MON_MASK_OPTS = frozenset((PRP_OPT_LOGIN_REQ, PRP_OPT_LOGIN_RESP, PRP_OPT_PRP_ADMIN))
MON_TEXT_MAX = 4000             # characters of the text of one frame
MON_CFG = {'aprs_dec': bool, 'nr_dec': bool, 'hex_out': bool, 'distance': bool, 'decoding': str, 'prp_dec': str}
MON_PRP_DEC = ('off', 'short', 'full')
# SECURITY>PRP-54 SOLL 1: mon_text renders in the tasker round (like mon_lines) - at most MON_LINES_MAX frames a call,
# and the answer within MON_TEXT_BUDGET (text and payload); the newest kept, the cut reported
MON_TEXT_BUDGET = 96 * 1024


def _clean_prp(conf) -> bool:
    """ the payload is PRP frames only, none of them login or admin (SECURITY>PRP-54 MUSS 1) """
    prp_mon = conf.get('prp_mon')
    if isinstance(prp_mon, dict):
        items = [it for it in prp_mon.get('items') or () if isinstance(it, dict)]
        return (bool(items) and not prp_mon.get('rest')
                and all(it.get('opt') is not None and it.get('opt') not in MON_MASK_OPTS for it in items))
    frames, rest = decode_prp_metadata(bytes(conf.get('payload') or b''))
    return bool(frames) and not rest and all(f.get('opt_id') not in MON_MASK_OPTS for f in frames)


def _masked_opts(conf) -> bool:
    """ the frame carries a PRP login or admin frame, or its PRP content cannot be read, or (SECURITY>PRP-54 MUSS 1)
    it is on a connection with PRP (MonRing marks prp_conn) and its payload is not clean PRP: a later fragment of a
    long admin answer carries neither the flag nor items """
    try:
        prp_mon = conf.get('prp_mon')
        if isinstance(prp_mon, dict):
            if any(isinstance(it, dict) and it.get('opt') in MON_MASK_OPTS for it in prp_mon.get('items') or ()):
                return True
        payload = bytes(conf.get('payload') or b'')
        if conf.get('prp_conn') and payload:
            return not _clean_prp(conf)
        if PRP_FLAG not in payload:
            return False
        frames, _rest = decode_prp_metadata(payload)
        return any(f.get('opt_id') in MON_MASK_OPTS for f in frames or ())
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('prp_ui_port_mon_mask', type(ex).__name__),
                      f'PRP facade: monitor frame not readable, payload masked ({type(ex).__name__})')
        return True


def _safe_frame(conf) -> dict:
    """ a copy of a monitor frame without the AXIP address and, for a PRP login / admin frame, without its
    payload and decoded lines (prp_masked = True) """
    out = {k: v for k, v in conf.items() if isinstance(k, str) and k not in MON_DROP}
    if not _masked_opts(conf):
        return out
    out['payload'] = b''
    out['prp_masked'] = True
    prp_mon = conf.get('prp_mon')
    if isinstance(prp_mon, dict):
        items = []
        for it in prp_mon.get('items') or ():
            if isinstance(it, dict):
                it = dict(it)
                info = it.get('info')
                if isinstance(info, dict):
                    it['info'] = {k: v for k, v in info.items() if k != 'lines'}
                it.pop('data', None)
                it.pop('text', None)
                items.append(it)
        out['prp_mon'] = dict(prp_mon, items=items, rest=b'')
    return out


def _plain_frame(conf) -> dict:
    """ a decoded monitor frame as packed plain data (_safe_frame); a value that is not plain is left out (logged
    once) """
    out = {}
    for k, v in _safe_frame(conf).items():
        if not isinstance(k, str) or k in MON_DROP:
            continue
        try:
            out[k] = pack(v)
        except TypeError as ex:
            log_throttled(logger, logging.WARNING, ('prp_ui_port_mon', k),
                          f'PRP facade: monitor field {k} left out ({ex})')
    return out


@query('prp.mon_lines', role='admin', local_only=True, args=dict(ARGS, seq=(int, 0), last=(int, 0)))
def _mon_lines(core, ch_id, uid, seq, last):
    """ the remote monitor frames after seq: {seq, frames (packed), more}; last=n: the last n frames instead """
    if not 0 <= last <= MON_LAST_MAX:
        raise ValueError(f'last: 0..{MON_LAST_MAX}')
    ring = getattr(_target(core, ch_id, uid), 'mon_ring', None)
    if ring is None:
        return {'seq': seq, 'frames': [], 'more': False}
    if last:
        newest, items = ring.last(last)
        return {'seq': newest, 'frames': [_plain_frame(c) for _s, c in items], 'more': False}
    newest, items = ring.after(seq, MON_LINES_MAX)
    more = len(items) > MON_LINES_MAX
    items = items[:MON_LINES_MAX]
    return {'seq': items[-1][0] if more else newest, 'frames': [_plain_frame(c) for _s, c in items], 'more': more}


def _mon_cfg(mon_cfg) -> dict:
    """ the settings of the monitor tab: known keys with their type only, else ValueError """
    if mon_cfg is None:
        return {}
    out = {}
    for k, v in mon_cfg.items():
        typ = MON_CFG.get(k)
        if typ is None:
            raise ValueError(f'mon_cfg: unknown key {str(k)[:20]!r}')
        if not isinstance(v, typ) or (typ is str and len(v) > 20):
            raise ValueError(f'mon_cfg: {k} must be {typ.__name__}')
        out[k] = v
    if out.get('prp_dec', 'short') not in MON_PRP_DEC:
        raise ValueError(f'mon_cfg: prp_dec one of {", ".join(MON_PRP_DEC)}')
    return out


def _mon_render(conf, cfg) -> str:
    """ the monitor text of one (safe) frame as the main monitor shows it, cut at MON_TEXT_MAX; '' if it fails """
    from ax25.ax25_util.ax25monitor import monitor_frame_inp
    from ax25.ax25_ft.pacsat.pb_rx import monitor_text
    from UserDB.UserDBmain import USER_DB
    from cfg.popt_config import POPT_CFG
    try:
        text = monitor_frame_inp(dict(conf), dict(cfg, port_name=f"P:{conf.get('port', 0)}",
                                                  own_loc=POPT_CFG.get_guiCFG_locator()),
                                 dist_fn=USER_DB.get_distance, pacsat_fn=monitor_text)
    except Exception as ex:         # foreign data: a broken frame must not stop the others
        log_throttled(logger, logging.WARNING, ('prp_ui_port_mon_text', type(ex).__name__),
                      f'PRP facade: monitor frame not rendered ({type(ex).__name__})')
        return ''
    text = str(text or '')
    return text if len(text) <= MON_TEXT_MAX else text[:MON_TEXT_MAX - 5] + ' ...\n'


@query('prp.mon_text', role='admin', local_only=True,
       args=dict(ARGS, seq=(int, 0), last=(int, 0), mon_cfg=(dict, None)))
def _mon_text(core, ch_id, uid, seq, last, mon_cfg):
    """ the remote monitor frames after seq with their monitor text: {seq, frames (packed), texts, more} - the
    limits of prp.mon_lines; last=n: the last n; mon_cfg: the tab's settings (MON_CFG) """
    cfg = _mon_cfg(mon_cfg)
    if not 0 <= last <= MON_LINES_MAX:
        raise ValueError(f'last: 0..{MON_LINES_MAX}')
    ring = getattr(_target(core, ch_id, uid), 'mon_ring', None)
    if ring is None:
        return {'seq': seq, 'frames': [], 'texts': [], 'more': False}
    if last:
        newest, items = ring.last(last)
        more = False
    else:
        newest, items = ring.after(seq, MON_LINES_MAX)
        more = len(items) > MON_LINES_MAX
        items = items[:MON_LINES_MAX]
        newest = items[-1][0] if more else newest
    rows = [(s, _safe_frame(c)) for s, c in items]
    rows = [(s, c, _mon_render(c, cfg)) for s, c in rows]
    cut, used, keep = False, 0, []
    for s, c, text in (reversed(rows) if last else rows):
        used += len(text) + 2 * len(c.get('payload') or b'') + 256
        if keep and used > MON_TEXT_BUDGET:
            cut = True
            break
        keep.append((s, c, text))
    if last:
        keep.reverse()
    elif cut:
        more, newest = True, keep[-1][0]
    return {'seq': newest, 'frames': [_plain_frame(c) for _s, c, _t in keep], 'texts': [t for _s, _c, t in keep],
            'more': more, 'cut': cut}
