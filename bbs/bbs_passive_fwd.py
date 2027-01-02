"""
Passive forward (PRIO 57, DEV-BBS/berichte/SKIZZE_PASSIVER_FORWARD.md, stage 1): the BBS listens to FBB
forward sessions between two listed stations on a shared channel and takes complete mails for itself.
- Never sends: it only gets copies of monitored frames (PoPTCore.add_monitor_listener), no connection,
  no port. A mail it has is answered '-' by the regular forward (bid in DB), so only the text is saved.
- Only sessions between two listed stations (both ends, base calls), only KISS ports and the AXIP port of
  PoPT's own MCast server (shared medium), never own calls.
  Off by default, the list is empty by default.
- Only what was heard without a gap: N(S) in order (repeats are dropped), N(R) of the other side must not
  confirm a frame we never heard. After a gap the rest of that block is dropped; the stream syncs again
  at the next proposal block (or FF/FQ) of the other side.
- Binary mails (FA) need the block checksum; with B1/B2 (both SIDs) also the CRC16 of the compressed data.
- Only B1/B2 mails with a passed CRC16 go on by themselves; every other passive mail (FB text, plain B) is
  held until the sysop releases it, bulletins too (R37 condition: a damaged mail must never spread).
- Only mails for us: private mail to the own BBS / local distributors / local users; bulletins as in the
  regular forward (reject table). Private mail is held by default (AX.25 senders can be faked).
- No routes and no UserDB entries from passive mails (like DPBox' monitor import).
FBB-B text mails (FB) are taken too.
Stage 1b: the plain ASCII forward (W0RLI/MBL: 'SP/SB ... $BID', answer OK/NO, subject line and text up to
^Z or /EX) between two stations that both sent a SID without the FBB pair 'F'. A user typing 'SP' by hand
sends no SID, so such a session is never taken. Text has no checksum: always held (R37 condition).
Port threads only copy into a bounded queue; the work is done in the BBS cron (main_cron, 2 s).
"""
import binascii
import logging
import re
import threading
import time
from collections import deque

from bbs.bbs_constant import FWD_RESP_OK, FWD_RESP_HLD
from bbs.bbs_hold import passive_reason, reason_log, reason_words
from bbs.bbs_service_mail import service_kind
from bbs.bbs_fnc import parse_forward_header, parse_fs_line, decode_fa_header
from bbs.bbs_fwd_connection import (MailSplitter, parse_rx_mail, rx_size, RX_ABS_MAX, known_other_bid,
                                    note_other_bids)
from bbs.bbs_fwd_pw import split_sid_line
from bbs.bbs_fwd_w0rli import parse_send_cmd, parse_response, is_prompt
from cfg.constant import KISSDEVICES
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger, BBS_LOG
from fnc.lzhuf import LZHUF_Comp, MAX_OUT_MAIL, MAX_S_MAIL

from bbs.bbs_passive_const import CFG_ON, CFG_CALLS, CFG_HOLD_P, base_call, norm_calls   # noqa: E402,F401

LISTEN_PORT_TYPES = KISSDEVICES         # shared medium only: AXIP/Telnet ports never hear other sessions
# R37 (user): the AXIP port of PoPT's own MCast server is a shared medium too, all members' frames pass it.
# Other AXIP ports (point to point, also MCast members) stay out: they cannot be told from a single link.
MCAST_PORT_TYP = 'AXIP'
MCAST_PORT_FLAG = 'parm_axip_Multicast'
Q_MAX        = 500                      # frames waiting for the cron
SESSIONS_MAX = 4                        # per port
BYTES_MAX    = 2_000_000                # buffered bytes of all sessions
IDLE_S       = 600                      # a session without frames is dropped
MAIL_SLACK   = 4096                     # a mail may be this much bigger than its proposal before we give up
PLAIN_MAX    = 250_000                  # stage 1b: a SEND command has no size; text longer than this is dropped
CFG_REFRESH_S = 10

_LOG_TAG = 'BBS-Passive: '
# drop reasons (statistics): counted, logged at INFO, never a sysop PN (the regular forward gets the mail)
DROP_GAP       = 'gap'
DROP_CHECKSUM  = 'checksum'
DROP_INCOMPLETE = 'incomplete'
DROP_LIMIT     = 'limit'
DROP_QUEUE     = 'queue'
DROP_HAVE      = 'have'
DROP_PARSE     = 'parse'
DROP_SERVICE   = 'service'        # NETX S1: a PN to NETX@ / WP@ this box (only the regular forward takes it)

_B1_RE = re.compile(r'B[12]')


MARK_HEARD = 'PF_HEARD:'          # pms_in_mark: a station of the heard session already has the mail


def _event(bbs, kind: str, partner: str, text: str, bid: str):
    """ PRIO 119 (b): one entry of the BBS event log (BBS.note_event), never raises """
    note = getattr(bbs, 'note_event', None)
    if not callable(note):
        return
    try:
        note(kind, partner, text, bid)
    except Exception as ex:     # noqa: BLE001 - the event log never stops the passive forward
        logger.debug(_LOG_TAG + f"event: {ex!r}")


def heard_marks(*calls) -> list:
    """ Marks for both ends of a heard session: never offer the mail back to them (R37, stage A finding) """
    return sorted({MARK_HEARD + base_call(c) for c in calls if base_call(c)})


def heard_calls(marks) -> list:
    """ Base calls from the marks of a mail (pms_in_mark) """
    return sorted({m[len(MARK_HEARD):] for m in (marks or []) if str(m).startswith(MARK_HEARD)})


def listen_port(port_conf: dict) -> bool:
    """ KISS ports, and the AXIP port that serves PoPT's own MCast (shared medium); never other AXIP/Telnet """
    port_typ = port_conf.get('parm_PortTyp', '')
    if port_typ in LISTEN_PORT_TYPES:
        return True
    return port_typ == MCAST_PORT_TYP and bool(port_conf.get(MCAST_PORT_FLAG, False))


def sid_features(line: str) -> str:
    """ '[FBB-7.0.10-AB1FHMRX$]' -> 'AB1FHMRX$' ('' if the line is no SID) """
    split = split_sid_line(line)
    sid = split[0] if split else line
    sid = sid.strip()
    if not (sid.startswith('[') and sid.endswith(']') and sid.endswith('$]')):
        return ''
    return sid[1:-1].split('-')[-1]


def decode_passive_bin(raw: bytes, crc16: bool):
    """ FBB binary mail (SOH header, STX blocks, EOT checksum) -> (title, text) or None.
        B1/B2 (crc16): the compressed data starts with the CRC16 (XMODEM, little endian) of the rest. """
    try:
        head = decode_fa_header(raw)
    except (ValueError, IndexError, UnicodeDecodeError):
        return None
    if int(head.get('offset', 0) or 0) != 0:
        return None                     # the start is missing (resume)
    data = bytes(head.get('compressed_data', b''))
    if crc16:
        if len(data) < 6:
            return None
        if binascii.crc_hqx(data[2:], 0) != int.from_bytes(data[:2], 'little'):
            return None
        data = data[2:]
    if len(data) < 5:
        return None
    size = int.from_bytes(data[:4], 'little')
    try:
        text = LZHUF_Comp().decode(data, max_out=MAX_OUT_MAIL, max_s=MAX_S_MAIL)
    except Exception:                   # broken data: any error of the decoder means "drop it"
        return None
    if not text or len(text) != size:
        return None
    return head.get('title', b''), bytes(text)


class _Entry:
    """ One accepted proposal of a block: sent in full (+), sent from an offset (skip), wanted by us """
    __slots__ = ('prop', 'full', 'wanted', 'hold', 'plain')

    def __init__(self, prop, full: bool, wanted: bool, hold: bool, plain=False):
        self.prop, self.full, self.wanted, self.hold = prop, full, wanted, hold
        self.plain = plain          # stage 1b: W0RLI/MBL text mail (no size, no checksum)


class _Dir:
    """ One direction of a monitored session: L2 order (N(S)/N(R)) and the FBB text/mail stream """

    def __init__(self, call: str, modulo: int):
        self.call     = call
        self.modulo   = modulo
        self.expect   = 0           # next N(S)
        self.acked    = 0           # last N(R) heard from the other side
        self.hist     = {}          # N(S) -> payload of the last modulo-1 frames (repeats, also of confirmed
                                    # frames: the sender may have missed the confirmation)
        self.order    = deque()     # N(S) of hist, oldest first
        self.buf      = b''
        self.splitter = MailSplitter()      # R72: an I frame reads the buffer on, not again
        self.broken   = False       # gap: drop everything until the other side's next block / FF / FQ
        self.features = ''          # SID features
        self.sid      = False       # a SID was heard from this side (stage 1b needs both)
        self.plain    = False       # pending holds a W0RLI/MBL SEND command (stage 1b), not FBB proposals
        self.props    = []          # FA/FB lines of the block being received
        self.pending  = None        # proposals after F>, waiting for the other side's FS
        self.mails    = []          # _Entry list after FS: the mails of this block, in order

    # --- layer 2
    def on_i(self, ns: int, payload: bytes) -> bool:
        """ True: new data in order. A repeat (same N(S), same data as heard last) is dropped, anything
            else is a gap. Modulo 8 cannot tell a repeat from a frame 8 further on by N(S) alone: equal
            data of both is the rest risk, caught by N(R) (on_ack) and by the checksum of binary mail. """
        if ns == self.expect:
            self._remember(ns, payload)
            self.expect = (ns + 1) % self.modulo
            return True
        if ns in self.hist and self.hist[ns] == payload:
            return False
        self.gap()
        self.expect = (ns + 1) % self.modulo
        self.hist, self.order = {}, deque()
        self._remember(ns, payload)
        return False

    def _remember(self, ns: int, payload: bytes):
        if ns in self.hist:
            self.order.remove(ns)
        self.hist[ns] = payload
        self.order.append(ns)
        while len(self.order) > self.modulo - 1:
            self.hist.pop(self.order.popleft(), None)

    def on_ack(self, nr: int):
        """ N(R) of the other side: frames up to nr-1 arrived there. Confirming a frame we never heard is a gap. """
        outstanding = (self.expect - self.acked) % self.modulo
        advance = (nr - self.acked) % self.modulo
        if advance > outstanding:
            self.gap()
            self.expect = nr
            self.hist, self.order = {}, deque()
        self.acked = nr

    # --- FBB
    def gap(self):
        if not self.broken and (self.buf or self.mails or self.pending or self.props):
            self.drop_mails(DROP_GAP)
        self.broken = True
        self.buf = b''
        self.props = []
        self.pending = None
        self.plain = False

    def drop_mails(self, reason):
        for entry in self.mails:
            if entry.wanted and entry.full:
                _STATS.drop(reason, entry.prop.get('bid_mid', ''))
        self.mails = []

    def resync(self):
        """ The other side starts its own block (or FF/FQ): our mails are over """
        if self.mails:
            self.drop_mails(DROP_INCOMPLETE)
        self.broken = False
        self.buf = b''
        self.props = []
        self.pending = None
        self.plain = False


class _Stats:
    def __init__(self):
        self._lock = threading.Lock()
        self.counts = {}

    def add(self, key: str, val=1):
        with self._lock:
            self.counts[key] = self.counts.get(key, 0) + val

    def drop(self, reason: str, bid=''):
        self.add('drop_' + reason)
        BBS_LOG.info(_LOG_TAG + f"dropped ({reason}) {bid}")

    def get(self) -> dict:
        with self._lock:
            return dict(self.counts)


_STATS = _Stats()


class _Session:
    def __init__(self, port_id: int, a: str, b: str, modulo: int, now: float):
        self.port_id = port_id
        self.dirs = {a: _Dir(a, modulo), b: _Dir(b, modulo)}
        self.last = now

    def other(self, call: str) -> _Dir:
        for key, d in self.dirs.items():
            if key != call:
                return d
        raise KeyError(call)

    def size(self) -> int:
        return sum(len(d.buf) for d in self.dirs.values())


class PassiveForward:
    """ Owned by the BBS. on_frame: port threads (cheap). cron: BBS main_cron. """

    def __init__(self, bbs):
        self._bbs       = bbs
        self._q         = deque()
        self._sessions  = {}            # (port, call a, call b) -> _Session (calls with SSID, sorted)
        self._on        = False
        self._calls     = frozenset()
        self._own       = frozenset()
        self._hooked    = None          # core we are registered at
        self._cfg_t     = 0.0
        self.stored     = []            # BIDs stored by the passive forward (newest last, max. 50)

    # --- settings
    def refresh(self, now=None, force=False):
        now = time.time() if now is None else now
        if not force and now < self._cfg_t:
            return
        self._cfg_t = now + CFG_REFRESH_S
        cfg = getattr(self._bbs, '_pms_cfg', {}) or {}
        on = bool(cfg.get(CFG_ON, False))
        calls = frozenset(norm_calls(cfg.get(CFG_CALLS, [])))
        own = {base_call(cfg.get('user', ''))}
        try:
            from cfg.popt_config import POPT_CFG
            own.update(base_call(c) for c in POPT_CFG.get_all_stationCalls())
        except Exception as ex:         # config not readable: own calls stay as before (logged)
            logger.debug(_LOG_TAG + f"own calls: {ex!r}")
        own.discard('')
        self._own = frozenset(own)
        self._calls = calls - self._own
        self._on = bool(on and len(self._calls) >= 2)
        self._hook(self._on)
        if not self._on and self._sessions:
            self._sessions.clear()

    def _hook(self, on: bool):
        core = getattr(self._bbs, '_port_handler', None)
        if on and self._hooked is None:
            add = getattr(core, 'add_monitor_listener', None)
            if add is not None:
                add(self.on_frame)
                self._hooked = core
                BBS_LOG.info(_LOG_TAG + f"listening, stations: {' '.join(sorted(self._calls))}")
        elif not on and self._hooked is not None:
            remove = getattr(self._hooked, 'remove_monitor_listener', None)
            if remove is not None:
                remove(self.on_frame)
            self._hooked = None
            self._q.clear()
            BBS_LOG.info(_LOG_TAG + 'stopped')

    def close(self):
        self._hook(False)
        self._sessions.clear()

    @staticmethod
    def stats() -> dict:
        return _STATS.get()

    # --- port thread
    def on_frame(self, conf: dict):
        """ Monitor listener (port thread, must not block): copy what may belong to a listed session """
        if not self._on or conf.get('tx'):
            return
        try:
            if not listen_port(conf.get('port_conf') or {}):
                return
            frm, to = str(conf.get('from_call_str', '')), str(conf.get('to_call_str', ''))
            calls = self._calls
            if base_call(frm) not in calls or base_call(to) not in calls:
                return
            ctl = str(conf.get('ctl_flag', ''))
            payload = b''
            if ctl == 'I':
                if str(conf.get('pid_hex', '')).lower() != '0xf0':
                    return
                payload = bytes(conf.get('payload', b''))
            elif ctl not in ('SABM', 'SABME', 'DISC', 'DM', 'FRMR', 'RR', 'RNR', 'REJ'):
                return
            item = (int(conf.get('port', conf.get('port_id', -1))), frm, to, ctl,
                    int(conf.get('ctl_ns', 0)), int(conf.get('ctl_nr', 0)),
                    int(conf.get('modulo', 8) or 8), payload)
        except (TypeError, ValueError, AttributeError):
            return
        if len(self._q) >= Q_MAX:
            _STATS.add('drop_' + DROP_QUEUE)
            log_throttled(BBS_LOG, logging.WARNING, ('passive_fwd', 'queue'), _LOG_TAG + 'queue full, frame dropped')
            return
        self._q.append(item)

    # --- BBS cron
    def cron(self, now=None):
        now = time.time() if now is None else now
        self.refresh(now)
        if not self._on:
            return
        while self._q:
            try:
                item = self._q.popleft()
            except IndexError:
                break
            try:
                self._frame(item, now)
            except Exception:
                logger.exception(_LOG_TAG + 'frame')
        for key, sess in list(self._sessions.items()):
            if now - sess.last > IDLE_S:
                self._end(key, DROP_INCOMPLETE)

    def _end(self, key, reason):
        sess = self._sessions.pop(key, None)
        if sess is None:
            return
        for d in sess.dirs.values():
            if d.mails or d.buf:
                d.drop_mails(reason)

    def _key(self, port_id, frm, to):
        a, b = sorted((frm, to))
        return port_id, a, b

    def _frame(self, item, now):
        port_id, frm, to, ctl, ns, nr, modulo, payload = item
        key = self._key(port_id, frm, to)
        if ctl in ('SABM', 'SABME'):
            self._end(key, DROP_INCOMPLETE)
            on_port = [k for k in self._sessions if k[0] == port_id]
            if len(on_port) >= SESSIONS_MAX:
                oldest = min(on_port, key=lambda k: self._sessions[k].last)
                self._end(oldest, DROP_LIMIT)
            self._sessions[key] = _Session(port_id, frm, to, 128 if ctl == 'SABME' else 8, now)
            return
        sess = self._sessions.get(key)
        if sess is None:
            return                      # we never step into a running session
        sess.last = now
        if ctl in ('DISC', 'DM', 'FRMR'):
            self._end(key, DROP_INCOMPLETE)
            return
        here, there = sess.dirs[frm], sess.other(frm)
        # N(R) confirms the other direction (I and S frames)
        there.on_ack(nr % there.modulo)
        if ctl != 'I':
            return
        if here.on_i(ns % here.modulo, payload) and not here.broken:
            here.buf += payload
            self._parse(sess, here, there)
            if there.buf and there.mails and not there.broken:
                self._parse(sess, there, here)      # an FS of ours released mails already buffered there
        if sum(s.size() for s in self._sessions.values()) > BYTES_MAX:
            self._end(max(self._sessions, key=lambda k: self._sessions[k].size()), DROP_LIMIT)

    # --- FBB stream
    def _parse(self, sess, here: _Dir, there: _Dir):
        while here.buf and not here.broken:
            if here.mails:
                entry = here.mails[0]
                mail, rest = here.splitter.split(here.buf, bin_mode=bool(entry.prop.get('bin_mode')))
                if not mail:
                    size = rx_size(entry.prop)       # SECURITY>BBS-82: bounded whatever the proposal says
                    limit = min(max(size, 0), RX_ABS_MAX) * 2 + MAIL_SLACK
                    if entry.plain:
                        limit = PLAIN_MAX
                    if len(here.buf) > limit:
                        here.drop_mails(DROP_LIMIT)
                        here.broken = True
                        here.buf = b''
                    return
                here.buf = rest
                here.mails.pop(0)
                if entry.plain and entry.wanted and len(mail) > PLAIN_MAX:
                    _STATS.drop(DROP_LIMIT, entry.prop.get('bid_mid', ''))
                    continue
                if entry.full and entry.wanted:
                    self._take(sess, here, there, entry, mail)
                continue
            if here.pending is not None:
                return                  # mails follow only after the other side's FS
            idx = -1
            for sep in (b'\r', b'\n'):
                pos = here.buf.find(sep)
                if pos >= 0 and (idx < 0 or pos < idx):
                    idx = pos
            if idx < 0:
                if len(here.buf) > 1024:
                    here.buf = here.buf[-256:]      # no line end: text we do not need
                return
            line = here.buf[:idx].decode('latin-1', 'replace').strip()
            here.buf = here.buf[idx + 1:]
            self._line(here, there, line)

    def _line(self, here: _Dir, there: _Dir, line: str):
        if not line:
            return
        if line.startswith('['):
            feats = sid_features(line)
            if feats:
                here.features = feats
                here.sid = True
            return
        if here.sid and there.sid and not ('F' in here.features and 'F' in there.features):
            if self._plain(here, there, line):
                return
        head = line[:2].upper()
        if head in ('FA', 'FB'):
            if not here.props:
                there.resync()          # the other side's mails are over
            here.props.append(line)
            return
        if line.startswith('F>'):
            props, here.props = here.props, []
            if not ('F' in here.features and 'F' in there.features):
                return                  # no FBB handshake heard
            here.pending = [parse_forward_header(p) for p in props]
            return
        if head == 'FS':
            self._fs(there, line)
            return
        if head in ('FF', 'FQ'):
            there.resync()

    def _plain(self, here: _Dir, there: _Dir, line: str) -> bool:
        """ Stage 1b, W0RLI/MBL: True if the line belonged to it. 'S[PBT] ...' of this side waits for the
            other side's answer; OK (or H) of this side releases the other side's one text mail. """
        prop = parse_send_cmd(line, here.call)
        if prop is not None:
            there.resync()              # the other side's mails are over
            here.props = []
            here.pending = [prop]
            here.plain = True
            return True
        if is_prompt(line):
            # the answer is the next line that is no prompt. The receiver prompts again only after the whole
            # mail: after a gap in it, the other side's next SEND command is read again.
            if there.broken and not there.plain:
                there.resync()
            return True
        if there.pending is None or not there.plain:
            return False
        pending, there.pending, there.plain = there.pending, None, False
        if parse_response(line) not in (FWD_RESP_OK, FWD_RESP_HLD):
            return True                 # NO / REJ / LATER / anything else: no text follows
        prop = pending[0]
        wanted, hold = self._wanted(prop)
        there.mails = [_Entry(prop, True, wanted, hold, plain=True)]
        return True

    def _fs(self, sender: _Dir, line: str):
        """ FS of this side answers the other side's (sender's) pending proposals """
        pending, sender.pending = sender.pending, None
        if pending is None:
            return
        tokens = parse_fs_line(line)
        if len(tokens) != len(pending):
            sender.broken = True        # cannot tell which mails follow
            return
        mails = []
        for prop, (code, offset) in zip(pending, tokens):
            if code == '!':
                sent, full = True, not offset
            else:
                sent, full = code in ('+', 'Y', 'H'), True
            if not sent:
                continue
            wanted, hold = self._wanted(prop) if (prop and full) else (False, False)
            mails.append(_Entry(prop or {}, full, wanted, hold))
        sender.mails = mails

    # --- decisions (BBS thread)
    def _wanted(self, prop: dict):
        """ (wanted, hold) for a proposal: for us, not known, not rejected """
        bbs = self._bbs
        typ = prop.get('message_type', '')
        bid = str(prop.get('bid_mid', ''))
        if typ not in ('P', 'B') or not bid:
            return False, False
        if not 0 <= rx_size(prop) <= RX_ABS_MAX:
            return False, False                 # SECURITY>BBS-82: as the box itself refuses it
        if typ == 'P' and not self._for_us(prop):
            return False, False
        try:
            if bbs.is_bid_in_db(bid) != FWD_RESP_OK:
                return False, False
            rej = bbs.check_reject_tab(prop)
        except Exception:
            logger.exception(_LOG_TAG + f"check {bid}")
            return False, False
        if rej and rej != FWD_RESP_HLD:
            return False, False
        cfg = getattr(bbs, '_pms_cfg', {}) or {}
        hold = bool(rej == FWD_RESP_HLD or (typ == 'P' and cfg.get(CFG_HOLD_P, True)))
        return True, hold

    def _for_us(self, prop: dict) -> bool:
        cfg = getattr(self._bbs, '_pms_cfg', {}) or {}
        local = {base_call(cfg.get('user', ''))} | {str(c).upper() for c in cfg.get('local_dist', []) or []}
        local.discard('')
        to_bbs = str(prop.get('recipient_bbs', '')).upper().split('.')[0]
        if to_bbs and to_bbs in local:
            return True
        try:
            from cfg.popt_config import POPT_CFG
            from cfg.constant import CLI_TYP_SYSOP
            users = {base_call(c) for c in POPT_CFG.get_stat_CFGs_by_typ(CLI_TYP_SYSOP)}
        except Exception as ex:         # no station config: only the BBS address counts
            logger.debug(_LOG_TAG + f"local users: {ex!r}")
            users = set()
        return bool(not to_bbs and base_call(prop.get('receiver', '')) in users)

    def _take(self, sess, here: _Dir, there: _Dir, entry: _Entry, mail: bytes):
        prop = dict(entry.prop)
        bid = str(prop.get('bid_mid', ''))
        bbs = self._bbs
        crc16 = False
        if prop.get('bin_mode'):
            crc16 = bool(_B1_RE.search(here.features) and _B1_RE.search(there.features))
            res = decode_passive_bin(mail, crc16)
            if res is None:
                _STATS.drop(DROP_CHECKSUM, bid)
                return
            prop['subject'], text = res
        else:
            text = mail
        # R37 condition: only a mail with a passed CRC16 (B1/B2) may go on by itself. Text mails (FB) and plain
        # B (8 bit block sum only) are always held, bulletins too: a damaged mail must never spread, and a held
        # mail is forwarded only after the sysop released it (flag 'H' -> '$').
        hold = bool(entry.hold or not crc16)
        try:
            # the regular forward may have been faster, or receives it right now
            receiving = (bbs.is_incoming_fwd_bid(bid) if hasattr(bbs, 'is_incoming_fwd_bid')
                         else bid in (bbs.get_incoming_fwd_bids() or []))     # R66: upper case, as the BID table
            if bbs.is_bid_in_db(bid) != FWD_RESP_OK or receiving:
                _STATS.drop(DROP_HAVE, bid)
                return
            headers = {bid: prop}
            _bid, path_data, _from, _text = parse_rx_mail(headers, text, _LOG_TAG)
            msg = headers[bid]
            if known_other_bid(bbs, msg):
                _STATS.drop(DROP_HAVE, bid)     # R83-1 C1: here already under another BID of its R: lines
                return
            cfg = getattr(bbs, '_pms_cfg', {}) or {}
            if service_kind(msg, str(cfg.get('user', '') or '')):
                # bbs_netx.md 3.9.1: the service intake takes mails only from a partner's forward session
                _STATS.drop(DROP_SERVICE, bid)
                return
            msg['fwd_path'] = []        # no routes from passive mails
            msg['hold'] = hold
            if hold:
                msg['flag'] = 'H'
                msg['hold_reason'] = passive_reason(bbs, prop, crc16)     # R41: shown to the sysop
            elif cfg.get('enable_fwd', True):
                msg['flag'] = '$'
            db = bbs.get_db()
            if not db.bbs_insert_msg_fm_fwd(dict(msg)):
                _STATS.drop(DROP_PARSE, bid)
                return
            # both stations of the heard session have it already (sender and receiver): never offer it back
            db.bbs_add_in_marks(bid, heard_marks(here.call, there.call))
            if hasattr(bbs, 'note_rx_bid'):
                bbs.note_rx_bid(bid)
                note_other_bids(bbs, msg)
            if hasattr(bbs, 'note_rx_mail'):
                bbs.note_rx_mail(msg)       # PRIO 88: 7plus parts (held mails are skipped there)
            if hasattr(bbs, 'note_rx_path'):     # PRIO 58c: edges between the boxes only (it never reached us)
                bbs.note_rx_path([e.get('path_str', '') for e in path_data or ()], typ=prop.get('message_type', ''),
                                 passive=True)
        except Exception:
            logger.exception(_LOG_TAG + f"store {bid}")
            _STATS.drop(DROP_PARSE, bid)
            return
        _STATS.add('rx_' + str(prop.get('message_type', '')))
        if entry.plain:
            _STATS.add('rx_plain')
        self.stored = (self.stored + [bid])[-50:]
        BBS_LOG.info(_LOG_TAG + f"stored {bid} ({prop.get('message_type', '')}, {len(text)} bytes, "
                                f"{here.call}>{there.call}, port {sess.port_id}{', held' if hold else ''})")
        if hold:        # PRIO 119 (a): the reason in words, not only 'held'
            BBS_LOG.info(_LOG_TAG + f"{bid} {reason_log(msg.get('hold_reason', ''))}")
        _event(bbs, 'passive', here.call, f"{here.call}>{there.call}: stored {prop.get('message_type', '')}, "
                                          f"{len(text)} bytes, port {sess.port_id}", bid)
        if hold:
            _event(bbs, 'hold', here.call, reason_words(msg.get('hold_reason', '')), bid)
        try:
            bbs.get_port_handler().api.set_pmsMailAlarm(True)
        except Exception as ex:         # no GUI/core in headless or tests: the mail is stored anyway
            logger.debug(_LOG_TAG + f"mail alarm: {ex!r}")
