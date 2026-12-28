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
share_private_enabled private files (PRIO 109): FS shows a station the files of data/ft_share_private/<CALL>/ as
                    PRIVAT/ - only after the SYS login with a proven call, never over YAPP RI; the sysop fills the
                    folders (FS RELEASE <call> <file> TO <target>). Private is not confidential. Off by default
ftp_anon_enabled    PRIO 145 FTP over the NET/ROM IP (ax25/ax25_ft/ftp, doc/protokolle/ftp_ipoax25.md): anonymous
                    (USER anonymous / ftp) may read the file area, nothing else. Off by default; the server switch
                    and port are routing['ip']['servers']['ftp']
ftp_plain_enabled   F1: the telnet password in plain text as an FTP login besides the one-time codes. Off by default;
                    the password goes readable over radio - a warning when it is switched on, an audit line, the brake
ftp_lan_enabled     F5: FTP also on the home network (ax25/ax25_ft/ftp/ftp_lan.py): own switch, off by default; only
                    sources in the private nets, the same login. ftp_lan_bind: an IPv4 address of this computer
                    (127.0.0.1 by default), ftp_lan_port: 1024..65533 (0 = none); data ports are port + 1, + 2.
                    Bind and port stay local (import), the switch is never switched on by an import
ftp_dele_enabled    F6: DELE of own uploads in /UPLOAD/ (at most 20 per session). On by default
ftp_idle_s          idle time of an FTP session, 120..3600 s (radio: never shorter)
ftp_pasv_ports      the passive data ports (1024..65535, at most 4); empty: control port + 1 and + 2
ftp_call_kb_per_hour  KB one logged-in call may fetch per hour over FTP (airtime)
ftp_anon_kb_per_hour  KB all anonymous FTP sessions together may fetch per hour
ftp_call_up_kb_per_hour  KB one call may upload per hour over FTP (counted into the total too)
ftp_total_kb_per_hour KB the FTP server sends per hour in all
activity_timeout_s  a transfer (RX and TX) without any progress for this long is aborted, 0 = never.
                    Progress: data received, data handed to the link, the link's send buffer shrinking.
                    Never less than 3 x the send pause (param_wait); a paused transfer does not time out.
bin_abort_drain_s   #BIN# receiver, after our own abort: a sender that ignores '#ABORT#' (FBB BGET) sends the rest
                    anyway. Discard at most the announced rest bytes, until 'BIN-TX OK' or this long without data;
                    0 = off (the rest is QSO text as before). DIDADIT receiver (after our abort or timeout):
                    blocks still on the way, not timed, up to text of the peer, a new transfer or the disconnect;
                    0 = off
bin_tx_ok_line      #BIN# sender: 'BIN-TX OK #<crc>' line at the end ('on' / 'off' / 'auto': not to
                    stations of type BBS/NODE/... in the user DB; Anhang A1.5)
pb_rx_enabled       PACSAT broadcast (doc/protokolle/PACSAT_BROADCAST.md): collect file broadcast frames (PID 0xBB to
                    QST-1) heard on the ports of pb_rx_ports; complete, checked files go to data/ft_pacsat/in/<CALL>/.
                    Never sends anything. Off from the factory.
pb_monitor          monitor: describe PACSAT frames (file id, offset, length, CRC; requests; directory frames)
pb_rx_ports         port ids PACSAT frames are collected on ([] = none)
pb_rx_allow_calls   PACSAT: if not empty, only files of these servers (calls without SSID)
pb_rx_deny_calls    PACSAT: never files of these servers
pb_rx_max_size_kb   PACSAT: largest file (header file size) in KiB, 1..PB_MAX_SIZE_KB
pb_rx_deny_types    PACSAT: file types (header item 0x08) never kept, default 6/7 (MS-DOS .exe/.com)
pb_rx_max_active    PACSAT: files collected at the same time
pb_store_budget_mb  PACSAT: part files plus received files at most this many MiB
pb_part_keep_days   PACSAT: a file that got no new piece for this many days is dropped
pb_req_enabled      PACSAT stage 2: ask the server for missing pieces (one UI request frame, NAK suppression,
                    limits; spec 3.5) on the ports of pb_req_ports. Off from the factory; needs pb_rx_enabled
pb_req_ports        port ids requests may be sent on ([] = none)
pb_req_max_per_hour PACSAT: requests per port in any 3600 s at most
pb_req_min_gap_s    PACSAT: seconds between two requests for the same file at least
pb_req_dest         PACSAT: request destination per server, entries 'SERVER=DEST' (call with or without SSID;
                    the call as heard is looked up first, then its base call); [] = to the broadcasting call
pb_quiet_s          PACSAT: send (requests, server) only after this many seconds without a foreign frame
pb_tx_enabled       PACSAT stage 3: broadcast the files of data/ft_pacsat/out/ (UI to QST-1, PID 0xBB; spec 3.6) on
                    the ports of pb_tx_ports, with quiet time, bursts of MaxFrame and an air-time cap; a port without
                    parm_baud never broadcasts. Off from the factory
pb_tx_ports         port ids the server broadcasts on ([] = none)
pb_tx_max_size_kb   PACSAT server: largest file in KiB
pb_tx_max_files     PACSAT server: files in the rotation at most (the oldest of the out folder first)
pb_tx_pfh_every     PACSAT server: the file header again after this many pieces
pb_tx_airtime_pct   PACSAT server: share of the air time in any 10 minutes at most, per port
pb_tx_hole_gap_s    PACSAT server: a requested byte at most once in this many seconds
pb_tx_req_per_call_h PACSAT server: requests served per call and hour at most (more: dropped, security event)
pb_tx_path          PACSAT server: digipeater path ('' = none; at most 2 calls)
pb_tx_dir           PACSAT server: directory frames (PID 0xBD, as TNN) before each rotation of a file
pb_tx_hours         PACSAT server: send window 'HH-HH' local time (over midnight allowed), '' = always; any other
                    text is kept and means never (fail-closed, hours_ok() tells it)
pb_tx_user_max_kb   R72 PRIO 110 FS PACSAT (right pacsat_tx): largest file a user puts into the broadcast, KiB (also
                    pb_tx_max_size_kb)
pb_tx_user_per_day  FS PACSAT: puts per base call and day (withdrawing gives nothing back)
pb_tx_user_max_files FS PACSAT: user files in the out folder together (at most pb_tx_max_files - 1: the sysop keeps one)
pb_tx_user_total_kb FS PACSAT: bytes of all user files in the out folder together, KiB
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
PB_MAX_SIZE_KB = 16 * 1024 - 1     # PACSAT: 24-bit offsets, files below 16 MiB
PB_MAX_PORT = 9                     # cfg.constant.MAX_PORTS - 1 (not imported here: ft_cfg stays light; a test checks)
PB_MAX_PORTS = 10                   # entries of pb_rx_ports
FTP_PASV_MAX = 4                    # PRIO 145: passive data ports of the FTP server
PB_MAX_TYPES = 32                   # entries of pb_rx_deny_types
PB_MAX_DEST = 32                    # entries of pb_req_dest
PB_MAX_PATH = 2                     # digipeaters of pb_tx_path
PB_HOURS_KEEP = 16                  # characters of a broken pb_tx_hours kept (read as never, setup_check names it)
_HOURS_RE = re.compile(r'([01]?[0-9]|2[0-3])-([01]?[0-9]|2[0-4])')      # all three: fullmatch, not '$'
_CALL_SSID_RE = re.compile(r'(?=.*[A-Z])[A-Z0-9]{2,6}(-([0-9]|1[0-5]))?')
_CALL_RE = re.compile(r'(?=.*[A-Z])[A-Z0-9]{2,6}')    # AX.25 call: 2..6 chars, a letter (NOCALL too)


# (min, max) of every number key; normalize_ft_cfg clamps to these, a value outside falls back to the
# default. The settings tab and cfg/schema/ft.py (DEV-Config) read the limits from here.
# read-modify-write of ft_cfg from more than one place (accept bar 'always'/'never' in any thread, settings tab):
# hold this lock around get_ft_cfg() ... set_ft_cfg() so neither loses the other's change (R22c SOLL-1)
class _LazyRLock:
    """ an RLock built on first use, so importing this module holds no lock (pure import, R60; like
        cfg.log_helpers). dict.setdefault is atomic: two threads at the first use get the same lock """

    __slots__ = ('__dict__',)

    def _get(self):
        lock = self.__dict__.get('lock')
        return lock if lock is not None else self.__dict__.setdefault('lock', threading.RLock())

    def acquire(self, blocking: bool = True, timeout: float = -1) -> bool:
        return self._get().acquire(blocking, timeout)

    def release(self):
        self._get().release()

    def __enter__(self):
        return self._get().__enter__()

    def __exit__(self, *exc):
        return self._get().__exit__(*exc)


FT_CFG_LOCK = _LazyRLock()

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
    'bin_abort_drain_s': (0, 300),
    'activity_timeout_s': (0, 86400),
    'share_upload_max_file_kb': (1, MAX_SIZE_KB),
    'share_upload_call_kb': (1, MAX_SIZE_KB),
    'share_upload_total_kb': (1, MAX_SIZE_KB),
    # PRIO 145 FTP over the NET/ROM IP
    'ftp_idle_s': (120, 3600),
    'ftp_lan_port': (0, 65533),       # 0 = none; 1..1023 are refused (normalize: 0)
    'ftp_call_kb_per_hour': (1, MAX_SIZE_KB),
    'ftp_anon_kb_per_hour': (1, MAX_SIZE_KB),
    'ftp_call_up_kb_per_hour': (1, MAX_SIZE_KB),
    'ftp_total_kb_per_hour': (1, MAX_SIZE_KB),
    # PACSAT broadcast reception (doc/protokolle/PACSAT_BROADCAST.md, stage 1)
    'pb_rx_max_size_kb': (1, PB_MAX_SIZE_KB),
    'pb_rx_max_active': (1, 256),
    'pb_store_budget_mb': (1, 4096),
    'pb_part_keep_days': (1, 365),
    # stage 2, hole requests (spec 3.5)
    'pb_req_max_per_hour': (1, 30),
    'pb_req_min_gap_s': (60, 3600),
    'pb_quiet_s': (1, 120),
    # stage 3, the server (spec 3.6)
    'pb_tx_max_size_kb': (1, PB_MAX_SIZE_KB),
    'pb_tx_max_files': (1, 64),
    'pb_tx_pfh_every': (4, 256),
    'pb_tx_airtime_pct': (1, 50),
    'pb_tx_hole_gap_s': (10, 3600),
    'pb_tx_req_per_call_h': (1, 120),
    # R72 PRIO 110 FS PACSAT (pb_user.py)
    'pb_tx_user_max_kb': (1, PB_MAX_SIZE_KB),
    'pb_tx_user_per_day': (1, 100),
    'pb_tx_user_max_files': (1, 63),
    'pb_tx_user_total_kb': (1, 64 * 1024),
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
        bin_abort_drain_s=15,
        yappc=True,
        didadit_timeout_s=120,
        didadit_timeout_ip_s=60,
        didadit_blocksize=2048,     # 1200 Bd: about 17 s per block
        didadit_blocksize_ip=4096,  # as OpenBCM
        didadit_resume_back=512,
        didadit_compress=True,
        didadit_compress_types=['gzip'],
        share_enabled=False,
        share_max_file_kb=1024,
        share_gets_per_hour=10,
        share_yapp_ri=False,
        share_upload_enabled=False,
        share_private_enabled=False,
        share_upload_max_file_kb=1024,
        share_upload_call_kb=4096,
        share_upload_total_kb=32768,
        ftp_anon_enabled=False,     # PRIO 145: FTP over the NET/ROM IP, anonymous read only
        ftp_plain_enabled=False,    # F1: telnet password in plain text over radio
        ftp_dele_enabled=True,      # F6: DELE of own uploads
        ftp_lan_enabled=False,      # F5: the home network way
        ftp_lan_bind='127.0.0.1',
        ftp_lan_port=0,
        ftp_idle_s=300,
        ftp_pasv_ports=[],
        ftp_call_kb_per_hour=256,   # 1200 Bd: about an hour of airtime
        ftp_anon_kb_per_hour=64,
        ftp_call_up_kb_per_hour=128,   # uploads of one call (PLAN-PROTOKOLL S7), in the total too
        ftp_total_kb_per_hour=512,
        comp_allow_peer=True,       # the peer may switch COMP on (like WinSTOP); per station: UserDB comp_peer
        comp_family='sp',           # COMP without a name: 'sp' (//COMP) or 'top' (#HUF#)
        # PACSAT broadcast reception (stage 1): all off, no port
        pb_rx_enabled=False,
        pb_monitor=False,
        pb_rx_ports=[],
        pb_rx_allow_calls=[],
        pb_rx_deny_calls=[],
        pb_rx_max_size_kb=2048,
        pb_rx_deny_types=[6, 7],    # MS-DOS .exe / .com
        pb_rx_max_active=32,
        pb_store_budget_mb=50,
        pb_part_keep_days=3,        # as the PB ground program
        # PACSAT hole requests (stage 2): off, no port
        pb_req_enabled=False,
        pb_req_ports=[],
        pb_req_max_per_hour=6,
        pb_req_min_gap_s=300,
        pb_req_dest=[],
        pb_quiet_s=5,
        # PACSAT server (stage 3): off, no port
        pb_tx_enabled=False,
        pb_tx_ports=[],
        pb_tx_max_size_kb=2048,
        pb_tx_max_files=16,
        pb_tx_pfh_every=32,
        pb_tx_airtime_pct=20,
        pb_tx_hole_gap_s=60,
        pb_tx_req_per_call_h=12,
        pb_tx_path='',
        pb_tx_dir=False,
        pb_tx_hours='',
        # FS PACSAT (R72 PRIO 110): limits of the users with the right pacsat_tx (KOORDINATION>FILETRANSFER-64)
        pb_tx_user_max_kb=256,
        pb_tx_user_per_day=3,
        pb_tx_user_max_files=4,
        pb_tx_user_total_kb=1024,
    )


def base_call(call) -> str:
    """ 'md1abc-7' -> 'MD1ABC'; '' if it is no call """
    if not isinstance(call, str):
        return ''
    call = call.strip().upper().split('-')[0]
    if _CALL_RE.fullmatch(call):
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


def _int_list(raw, lo: int, hi: int, max_len: int) -> list:
    """ ints within [lo, hi], each once, in order, at most max_len; anything else is left out """
    if not isinstance(raw, (list, tuple)):
        return []
    ret = []
    for item in raw:
        if isinstance(item, bool) or not isinstance(item, int) or not lo <= item <= hi or item in ret:
            continue
        ret.append(item)
        if len(ret) >= max_len:
            break
    return ret


def didadit_link_cfg(cfg: dict, port_cfg=None) -> tuple:
    """
    (blocksize, timeout_s) of DIDADIT for a port (WinSTOP: Afu/CB apart, here radio/IP). The kind comes from
    cfg/port_kind.py: 'Port counts as' of the port, else its type - so each port can be set to radio or IP.
    Without a port config (no port, tests): the radio values.
    """
    cfg = cfg if isinstance(cfg, dict) else {}
    default = getNew_ft_cfg()
    ip = isinstance(port_cfg, dict) and port_kind(port_cfg) == KIND_IP
    sfx = '_ip' if ip else ''
    blocksize = cfg.get('didadit_blocksize' + sfx, default['didadit_blocksize' + sfx])
    timeout_s = cfg.get('didadit_timeout_ip_s' if ip else 'didadit_timeout_s',
                        default['didadit_timeout_ip_s' if ip else 'didadit_timeout_s'])
    return blocksize, timeout_s


def _ipv4(value, default: str) -> str:
    import ipaddress
    try:
        return str(ipaddress.IPv4Address(str(value).strip()))
    except (ValueError, TypeError):
        return default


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
    ret['share_private_enabled'] = raw.get('share_private_enabled') \
        if isinstance(raw.get('share_private_enabled'), bool) else default['share_private_enabled']
    for key in ('share_upload_max_file_kb', 'share_upload_call_kb', 'share_upload_total_kb'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])      # never 0 = unlimited
    ret['ftp_anon_enabled'] = raw.get('ftp_anon_enabled') is True
    ret['ftp_plain_enabled'] = raw.get('ftp_plain_enabled') is True
    ret['ftp_dele_enabled'] = raw.get('ftp_dele_enabled', True) is not False
    ret['ftp_lan_enabled'] = raw.get('ftp_lan_enabled') is True
    ret['ftp_lan_bind'] = _ipv4(raw.get('ftp_lan_bind'), default['ftp_lan_bind'])
    lan_port = raw.get('ftp_lan_port', 0)
    ret['ftp_lan_port'] = (lan_port if isinstance(lan_port, int) and not isinstance(lan_port, bool)
                           and 1024 <= lan_port <= 65533 else 0)
    for key in ('ftp_idle_s', 'ftp_call_kb_per_hour', 'ftp_anon_kb_per_hour', 'ftp_call_up_kb_per_hour',
                'ftp_total_kb_per_hour'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])      # never 0 = unlimited
    ret['ftp_pasv_ports'] = _int_list(raw.get('ftp_pasv_ports'), 1024, 65535, FTP_PASV_MAX)
    ret['didadit_timeout_s'] = _int(raw.get('didadit_timeout_s'), default['didadit_timeout_s'], *RANGES['didadit_timeout_s'])
    for key in ('didadit_timeout_ip_s', 'didadit_blocksize', 'didadit_blocksize_ip', 'didadit_resume_back'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])
    types = raw.get('didadit_compress_types')
    ret['didadit_compress_types'] = [t for t in DIDADIT_COMPRESS_TYPES if t in types] \
        if isinstance(types, list) else list(default['didadit_compress_types'])
    ret['yapp_timeout_s'] = _int(raw.get('yapp_timeout_s'), default['yapp_timeout_s'], *RANGES['yapp_timeout_s'])
    ret['bin_abort_drain_s'] = _int(raw.get('bin_abort_drain_s'), default['bin_abort_drain_s'],
                                    *RANGES['bin_abort_drain_s'])
    ret['activity_timeout_s'] = _int(raw.get('activity_timeout_s'), default['activity_timeout_s'], *RANGES['activity_timeout_s'])
    ret['comp_allow_peer'] = raw.get('comp_allow_peer') if isinstance(raw.get('comp_allow_peer'), bool) \
        else default['comp_allow_peer']
    ret['comp_family'] = raw.get('comp_family') if raw.get('comp_family') in ('sp', 'top') else default['comp_family']
    rx_dir = raw.get('rx_dir')
    ret['rx_dir'] = rx_dir if isinstance(rx_dir, str) and '\x00' not in rx_dir else default['rx_dir']
    for key in ('pb_rx_enabled', 'pb_monitor'):
        ret[key] = raw.get(key) if isinstance(raw.get(key), bool) else default[key]
    ret['pb_rx_ports'] = _int_list(raw.get('pb_rx_ports'), 0, PB_MAX_PORT, PB_MAX_PORTS)
    ret['pb_rx_allow_calls'] = _calls(raw.get('pb_rx_allow_calls'))
    ret['pb_rx_deny_calls'] = _calls(raw.get('pb_rx_deny_calls'))
    types = raw.get('pb_rx_deny_types')
    ret['pb_rx_deny_types'] = _int_list(types, 0, 255, PB_MAX_TYPES) if isinstance(types, (list, tuple)) \
        else list(default['pb_rx_deny_types'])
    for key in ('pb_rx_max_size_kb', 'pb_rx_max_active', 'pb_store_budget_mb', 'pb_part_keep_days'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])
    ret['pb_req_enabled'] = raw.get('pb_req_enabled') if isinstance(raw.get('pb_req_enabled'), bool) \
        else default['pb_req_enabled']
    ret['pb_req_ports'] = _int_list(raw.get('pb_req_ports'), 0, PB_MAX_PORT, PB_MAX_PORTS)
    for key in ('pb_req_max_per_hour', 'pb_req_min_gap_s', 'pb_quiet_s'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])
    ret['pb_req_dest'] = dest_entries(raw.get('pb_req_dest'))
    for key in ('pb_tx_enabled', 'pb_tx_dir'):
        ret[key] = raw.get(key) if isinstance(raw.get(key), bool) else default[key]
    ret['pb_tx_ports'] = _int_list(raw.get('pb_tx_ports'), 0, PB_MAX_PORT, PB_MAX_PORTS)
    for key in ('pb_tx_max_size_kb', 'pb_tx_max_files', 'pb_tx_pfh_every', 'pb_tx_airtime_pct',
                'pb_tx_hole_gap_s', 'pb_tx_req_per_call_h', 'pb_tx_user_max_kb', 'pb_tx_user_per_day',
                'pb_tx_user_max_files', 'pb_tx_user_total_kb'):
        ret[key] = _int(raw.get(key), default[key], *RANGES[key])
    ret['pb_tx_path'] = tx_path(raw.get('pb_tx_path'))
    ret['pb_tx_hours'] = tx_hours(raw.get('pb_tx_hours'))
    return ret


def tx_hours(raw) -> str:
    """ pb_tx_hours: 'HH-HH' or '' (= always). Anything else is kept (cut to PB_HOURS_KEEP printable characters),
        so that the server reads it as never (pb_tx.in_hours, fail-closed) and setup_check can name it; before R71
        a broken window such as '22:00-06:00' became '' and the server sent around the clock (Plan-Wizard M4) """
    if raw is None:
        return ''
    text = ''.join(c for c in str(raw).strip() if c.isprintable())[:PB_HOURS_KEEP]
    return text


def hours_ok(spec) -> bool:
    """ pb_tx_hours is '' or a valid 'HH-HH' (else the server never sends) """
    spec = str(spec or '').strip()
    return not spec or bool(_HOURS_RE.fullmatch(spec))


def tx_path(raw) -> str:
    """ pb_tx_path: up to PB_MAX_PATH digipeater calls (SSID allowed), space separated; anything else = '' """
    if not isinstance(raw, str):
        return ''
    calls = raw.upper().split()
    if len(calls) > PB_MAX_PATH or not all(_CALL_SSID_RE.fullmatch(c) for c in calls):
        return ''
    return ' '.join(calls)


def dest_entries(raw) -> list:
    """ pb_req_dest: ['SERVER=DEST', ...] with calls (SSID allowed), upper case, each server once, at most
        PB_MAX_DEST; anything else is left out """
    if not isinstance(raw, (list, tuple)):
        return []
    ret, seen = [], set()
    for item in raw:
        if not isinstance(item, str) or item.count('=') != 1:
            continue
        server, dest = (part.strip().upper() for part in item.split('='))
        if not _CALL_SSID_RE.fullmatch(server) or not _CALL_SSID_RE.fullmatch(dest) or server in seen:
            continue
        seen.add(server)
        ret.append(f'{server}={dest}')
        if len(ret) >= PB_MAX_DEST:
            break
    return ret
