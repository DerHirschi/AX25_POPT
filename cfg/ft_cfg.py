"""
File transfer settings (DEV-FileTransfer S1, safe reception; keys after
DEV-FileTransfer/berichte/BERICHT_SETTINGS_TAB.md E.7, receive part only).
Tk-free, no imports from ax25/.

    POPT_CFG.get_ft_cfg() -> {'rx_enabled': True, 'rx_policy': 'ask', ...}

rx_enabled          detect incoming transfers (#BIN#, YAPP SI) at all; off: the data stays QSO text
rx_policy           'always' | 'ask' | 'known' | 'never'
                    'ask' needs an accept handler (GUI, ft_ask, S6); without one
                    rx_policy_headless applies
rx_policy_headless  policy when 'ask' cannot be asked or nobody answers in time: 'always' | 'known' | 'never'
rx_ask_timeout_s    'ask': the operator has this long to answer (10..600 s), then rx_policy_headless decides
history_max         transfers kept in the history (data/ft_history.json), 10..5000
history_days        history entries older than this are dropped, 1..365
rx_allow_calls      calls (without SSID) accepted by 'known'; 'ask' accepts them at once while a handler
                    can ask (never asked), without one rx_policy_headless decides ('known'/'always'
                    accept, 'never' rejects them too); at most MAX_CALLS. Checked against the L2
                    call of the connection; via a node the peer is 'unknown'. A convenience filter,
                    no authentication (AX.25 calls can be spoofed).
rx_deny_calls       calls (without SSID) never accepted, before every policy (L2 call and the call
                    named by '*** connected to')
rx_max_size_kb      largest announced/received file in KiB, 0 = no limit (1..MAX_SIZE_KB)
rx_min_free_mb      reject/stop when less than this would stay free on the target disk
                    (at least 10 MB are always kept free, ft_rx_guard.MIN_FREE_FLOOR_MB)
rx_batch_max_files  files per transfer session (YAPP sends several files after one SI), 1..1000
rx_batch_max_kb     KiB per transfer session, 0 = no limit besides rx_max_size_kb per file
rx_part_keep_days   '.part' files of aborted transfers older than this are removed, 0 = keep
rx_part_max         at most this many '.part' files are kept (oldest removed first), 0 = no limit
didadit_resume_back DIDADIT continues an AutoBIN fragment of the same station, name and size (WinSTOP): this many
                    bytes at its end are received again (reconnect text may stand there), 0..65536
rx_resume           continue an aborted transfer where it stopped (#BIN# with '?' of the sender; same station,
                    name, size, date and CRC; the partial file waits in <rx_dir>/.popt_ft/)
                    YAPP: only with the extended header (date), RE 256 bytes before the end (fbb)
yappc               YAPP receiver: answer RT (YappC, checksum per data packet) to an extended header
yapp_timeout_s      YAPP Tc (crash timer): no answer for this long in a waiting state -> cancel, 0 = never
didadit_timeout_s   DIDADIT on a radio port: no answer for this long -> the awaited block again (5 times), then
                    abort; 0 = never
didadit_timeout_ip_s  the same on an IP port (AXIP, Telnet, ...; cfg/port_kind.py, 'Port counts as' wins)
didadit_blocksize   DIDADIT block size on a radio port (64..8192; the receiver may ask for less)
didadit_blocksize_ip  the same on an IP port
didadit_port        per port, wins over the port kind: {'<port nr>': {'blocksize': n, 'timeout_s': n}},
                    either key may be missing (then the port kind value); config only, no settings field
didadit_compress    DIDADIT: offer compression (sender) / take it (receiver); stored is always the original file
didadit_compress_types  the types for that (ax25/ax25_ft/ft_compress.py): 'gzip' (default), 'LZH' (FBB LZHUF,
                    up to 512 KiB) and 'LZMA' are not yet checked against WinSTOP (OPEN), off by default
share_enabled       file area (CLI 'FS'): connected stations list and fetch files of data/ft_share/ (read only,
                    fixed folder, created by the sysop). Off by default
share_max_file_kb   largest file the area sends, 1..SHARE_MAX_KB (8192); 0 = SHARE_MAX_KB, never unlimited
share_gets_per_hour files one station may fetch from the area per hour
share_yapp_ri       YAPP RI (05 02 filespec, 'YAPP server'): a station that may use FS fetches a file of the
                    area by its path from the root, same limits as FS YGET. Off by default
share_upload_enabled uploads to the file area (FS PUT/YPUT/BPUT/DPUT): only after the SYS login, into the
                    quarantine data/ft_share_upload/<CALL>/; a sysop releases them (FS RELEASE). Off by default
share_upload_max_file_kb largest uploaded file, 1..MAX_SIZE_KB
share_upload_call_kb uploads of one call in the quarantine together, 1..MAX_SIZE_KB
share_upload_total_kb whole quarantine, 1..MAX_SIZE_KB
activity_timeout_s  a transfer (RX and TX) without any progress for this long is aborted, 0 = never.
                    Progress: data received, data handed to the link, the link's send buffer shrinking.
                    Never less than 3 x the send pause (param_wait); a paused transfer does not time out.
bin_tx_ok_line      #BIN# sender: 'BIN-TX OK #<crc>' line at the end ('on' / 'off' / 'auto': not to
                    stations of type BBS/NODE/... in the user DB; Anhang A1.5)
rx_dir              target directory; '' = CFG_ft_downloads (ft_downloads/ in the PoPT directory).
                    Machine-local: not exported, an import keeps it (cfg/schema LOCAL_FIELDS, cfg_transfer NOT_EXPORTED_SUBKEYS)

Allow everything (user decision N48): set ft_cfg.rx_policy = 'always' locally (ft_cfg is a local-only
section, not writable by PRP-Admin / web; until the settings tab: config export/import)
(size limit, safe names and no overwriting still apply).

Always active, not an option: file names reduced to a safe base name, files received
into '<name>.part' and renamed when complete, existing files never overwritten.
Unknown keys are kept (settings of a newer PoPT); invalid values fall back to the default.
"""
import re
import threading

from cfg.port_kind import port_kind, KIND_IP

RX_POLICIES = ('always', 'ask', 'known', 'never')
RX_POLICIES_HEADLESS = ('always', 'known', 'never')
BIN_TX_OK_LINE = ('auto', 'on', 'off')
DIDADIT_COMPRESS_TYPES = ('gzip', 'LZH', 'LZMA')     # as ft_compress.KNOWN_NAMES (no import from ax25/ here)
MAX_CALLS = 500
MAX_SIZE_KB = 4 * 1024 * 1024       # 4 GiB
MAX_FREE_MB = 1024 * 1024
SHARE_MAX_KB = 8 * 1024             # file area: largest file ever sent (8 MiB, read into RAM)
_CALL_RE = re.compile(r'^(?=.*[A-Z])[A-Z0-9]{2,6}$')    # AX.25 call: 2..6 chars, a letter (NOCALL too)


# (min, max) of every number key; normalize_ft_cfg clamps to these, a value outside falls back to the
# default. The settings tab and cfg/schema/ft.py (DEV-Config) read the limits from here.
# read-modify-write of ft_cfg from more than one place (accept bar 'always'/'never' in any thread, settings tab):
# hold this lock around get_ft_cfg() ... set_ft_cfg() so neither loses the other's change (R22c SOLL-1)
FT_CFG_LOCK = threading.RLock()

RANGES = {
    'rx_ask_timeout_s': (10, 600),
    'history_max': (10, 5000),
    'history_days': (1, 365),
    'rx_max_size_kb': (0, MAX_SIZE_KB),
    'rx_min_free_mb': (0, MAX_FREE_MB),
    'rx_batch_max_files': (1, 1000),
    'rx_batch_max_kb': (0, MAX_SIZE_KB),
    'rx_part_keep_days': (0, 3650),
    'rx_part_max': (0, 10000),
    'share_max_file_kb': (0, SHARE_MAX_KB),
    'share_gets_per_hour': (1, 1000),
    'didadit_timeout_s': (0, 3600),
    'didadit_timeout_ip_s': (0, 3600),
    'didadit_blocksize': (64, 8192),
    'didadit_resume_back': (0, 65536),
    'didadit_blocksize_ip': (64, 8192),
    'yapp_timeout_s': (0, 3600),
    'activity_timeout_s': (0, 86400),
    'share_upload_max_file_kb': (1, MAX_SIZE_KB),
    'share_upload_call_kb': (1, MAX_SIZE_KB),
    'share_upload_total_kb': (1, MAX_SIZE_KB),
}


def getNew_ft_cfg() -> dict:
    return dict(
        rx_enabled=True,
        rx_policy='ask',
        rx_policy_headless='known',
        rx_ask_timeout_s=60,
        history_max=200,
        history_days=30,
        rx_allow_calls=[],
        rx_deny_calls=[],
        rx_max_size_kb=1024,
        rx_min_free_mb=50,
        rx_batch_max_files=20,
        rx_batch_max_kb=4096,
        rx_part_keep_days=14,
        rx_part_max=50,
        rx_dir='',
        activity_timeout_s=600,
        bin_tx_ok_line='auto',
        rx_resume=True,
        yapp_timeout_s=120,
        yappc=True,
        didadit_timeout_s=120,
        didadit_timeout_ip_s=60,
        didadit_blocksize=2048,     # 1200 Bd: about 17 s per block
        didadit_blocksize_ip=4096,  # as OpenBCM
        didadit_port={},
        didadit_resume_back=512,
        didadit_compress=True,
        didadit_compress_types=['gzip'],
        share_enabled=False,
        share_max_file_kb=1024,
        share_gets_per_hour=10,
        share_yapp_ri=False,
        share_upload_enabled=False,
        share_upload_max_file_kb=1024,
        share_upload_call_kb=4096,
        share_upload_total_kb=32768,
    )


def base_call(call) -> str:
    """ 'md1abc-7' -> 'MD1ABC'; '' if it is no call """
    if not isinstance(call, str):
        return ''
    call = call.strip().upper().split('-')[0]
    if _CALL_RE.match(call):
        return call
    return ''


def _calls(raw) -> list:
    if not isinstance(raw, (list, tuple, set)):
        return []
    ret = []
    for call in raw:
        call = base_call(call)
        if call and call not in ret:
            ret.append(call)
        if len(ret) >= MAX_CALLS:
            break
    return ret


def _int(raw, default: int, lo: int, hi: int) -> int:
    if isinstance(raw, bool):
        return default
    try:
        val = int(raw)
    except (TypeError, ValueError):
        return default
    if lo <= val <= hi:
        return val
    return default


MAX_PORT_ENTRIES = 64


def _didadit_port(raw) -> dict:
    """ didadit_port: {'<port nr>': {'blocksize': n, 'timeout_s': n}}; invalid entries and values are dropped """
    ret = {}
    if not isinstance(raw, dict):
        return ret
    for port, ent in raw.items():
        port = str(port).strip()
        if not port.isdigit() or not isinstance(ent, dict) or len(ret) >= MAX_PORT_ENTRIES:
            continue
        val = {}
        for key, rng in (('blocksize', RANGES['didadit_blocksize']), ('timeout_s', RANGES['didadit_timeout_s'])):
            num = _int(ent.get(key), None, *rng)
            if num is not None:
                val[key] = num
        if val:
            ret[str(int(port))] = val
    return ret


def didadit_link_cfg(cfg: dict, port_cfg=None) -> tuple:
    """
    (blocksize, timeout_s) of DIDADIT for a port (WinSTOP: Afu/CB apart, here radio/IP):
    didadit_port[<port nr>] first, then the port kind (cfg/port_kind.py: 'Port counts as', else the port type).
    Without a port config (no port, tests): the radio values.
    """
    cfg = cfg if isinstance(cfg, dict) else {}
    default = getNew_ft_cfg()
    ip = isinstance(port_cfg, dict) and port_kind(port_cfg) == KIND_IP
    sfx = '_ip' if ip else ''
    blocksize = cfg.get('didadit_blocksize' + sfx, default['didadit_blocksize' + sfx])
    timeout_s = cfg.get('didadit_timeout_ip_s' if ip else 'didadit_timeout_s',
                        default['didadit_timeout_ip_s' if ip else 'didadit_timeout_s'])
    if isinstance(port_cfg, dict):
        ent = (cfg.get('didadit_port') or {}).get(str(port_cfg.get('parm_PortNr', '')), {})
        blocksize = ent.get('blocksize', blocksize)
        timeout_s = ent.get('timeout_s', timeout_s)
    return blocksize, timeout_s


def normalize_ft_cfg(raw) -> dict:
    """ a valid copy of raw; never raises """
    default = getNew_ft_cfg()
    if not isinstance(raw, dict):
        return default
    ret = dict(raw)       # keeps unknown keys
    ret['rx_enabled'] = raw.get('rx_enabled') if isinstance(raw.get('rx_enabled'), bool) \
        else default['rx_enabled']
    pol = raw.get('rx_policy')
    ret['rx_policy'] = pol if pol in RX_POLICIES else default['rx_policy']
    pol = raw.get('rx_policy_headless')
    ret['rx_policy_headless'] = pol if pol in RX_POLICIES_HEADLESS else default['rx_policy_headless']
    ret['rx_ask_timeout_s'] = _int(raw.get('rx_ask_timeout_s'), default['rx_ask_timeout_s'], *RANGES['rx_ask_timeout_s'])
    ret['history_max'] = _int(raw.get('history_max'), default['history_max'], *RANGES['history_max'])
    ret['history_days'] = _int(raw.get('history_days'), default['history_days'], *RANGES['history_days'])
    ret['rx_allow_calls'] = _calls(raw.get('rx_allow_calls'))
    ret['rx_deny_calls'] = _calls(raw.get('rx_deny_calls'))
    ret['rx_max_size_kb'] = _int(raw.get('rx_max_size_kb'), default['rx_max_size_kb'], *RANGES['rx_max_size_kb'])
    ret['rx_min_free_mb'] = _int(raw.get('rx_min_free_mb'), default['rx_min_free_mb'], *RANGES['rx_min_free_mb'])
    ret['rx_batch_max_files'] = _int(raw.get('rx_batch_max_files'), default['rx_batch_max_files'], *RANGES['rx_batch_max_files'])
    ret['rx_batch_max_kb'] = _int(raw.get('rx_batch_max_kb'), default['rx_batch_max_kb'], *RANGES['rx_batch_max_kb'])
    ret['rx_part_keep_days'] = _int(raw.get('rx_part_keep_days'), default['rx_part_keep_days'], *RANGES['rx_part_keep_days'])
    ret['rx_part_max'] = _int(raw.get('rx_part_max'), default['rx_part_max'], *RANGES['rx_part_max'])
    ret['bin_tx_ok_line'] = raw.get('bin_tx_ok_line') if raw.get('bin_tx_ok_line') in BIN_TX_OK_LINE \
        else default['bin_tx_ok_line']
    ret['rx_resume'] = raw.get('rx_resume') if isinstance(raw.get('rx_resume'), bool) else default['rx_resume']
    ret['yappc'] = raw.get('yappc') if isinstance(raw.get('yappc'), bool) else default['yappc']
    ret['didadit_compress'] = raw.get('didadit_compress') if isinstance(raw.get('didadit_compress'), bool) \
        else default['didadit_compress']
    ret['share_enabled'] = raw.get('share_enabled') if isinstance(raw.get('share_enabled'), bool) \
        else default['share_enabled']
    ret['share_max_file_kb'] = _int(raw.get('share_max_file_kb'), default['share_max_file_kb'], *RANGES['share_max_file_kb']) \
        or SHARE_MAX_KB             # 0 = the highest value, never 'no limit' (review R19e FT-S7)
    ret['share_gets_per_hour'] = _int(raw.get('share_gets_per_hour'), default['share_gets_per_hour'], *RANGES['share_gets_per_hour'])
    ret['share_yapp_ri'] = raw.get('share_yapp_ri') if isinstance(raw.get('share_yapp_ri'), bool) \
        else default['share_yapp_ri']
    ret['share_upload_enabled'] = raw.get('share_upload_enabled') \
        if isinstance(raw.get('share_upload_enabled'), bool) else default['share_upload_enabled']
    for key in ('share_upload_max_file_kb', 'share_upload_call_kb', 'share_upload_total_kb'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])      # never 0 = unlimited
    ret['didadit_timeout_s'] = _int(raw.get('didadit_timeout_s'), default['didadit_timeout_s'], *RANGES['didadit_timeout_s'])
    for key in ('didadit_timeout_ip_s', 'didadit_blocksize', 'didadit_blocksize_ip', 'didadit_resume_back'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])
    ret['didadit_port'] = _didadit_port(raw.get('didadit_port'))
    types = raw.get('didadit_compress_types')
    ret['didadit_compress_types'] = [t for t in DIDADIT_COMPRESS_TYPES if t in types] \
        if isinstance(types, list) else list(default['didadit_compress_types'])
    ret['yapp_timeout_s'] = _int(raw.get('yapp_timeout_s'), default['yapp_timeout_s'], *RANGES['yapp_timeout_s'])
    ret['activity_timeout_s'] = _int(raw.get('activity_timeout_s'), default['activity_timeout_s'], *RANGES['activity_timeout_s'])
    rx_dir = raw.get('rx_dir')
    ret['rx_dir'] = rx_dir if isinstance(rx_dir, str) and '\x00' not in rx_dir else default['rx_dir']
    return ret
