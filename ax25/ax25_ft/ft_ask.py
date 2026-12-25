"""
Accept question for incoming files (DEV-FileTransfer S6, SKIZZE_FT_GUI section 3, ft_cfg rx_policy 'ask').

The core never waits for the GUI: a transfer that needs an answer registers an AskRequest and keeps its protocol
in a waiting state (AutoBIN: no #OK# yet, YAPP: no RF after HD, DIDADIT: no START after INFO). The protocol asks
again on every cron pass (FileTransport.accept_rx) until the operator answered or the deadline passed; then
rx_policy_headless decides.

    set_available(True/False)  a front end (GUI accept bar) appears / goes: counted, so the bar of the main
                               window and the one in the FT manager do not switch each other off. With none
                               'ask' falls back to rx_policy_headless at once (headless start, tests)
    front_end(id, True/False)  a front end of the facade (ft.ask_available) on its own, with a lease of
                               FRONT_LEASE_S: one that breaks away without False is gone after it
    request(...)               core thread: new question (one per transfer)
    pending()                  GUI (any thread): list of snapshot dicts of the open questions
    answer(ask_id, accept, remember=None)   GUI: the decision; remember 'allow' / 'deny' also puts the call on
                               rx_allow_calls / rx_deny_calls (only for a checked call, see AskRequest.direct)
    close(req)                 core thread: the transfer ended or took the answer

The GUI reads snapshots only (copies), never the FileTransport (thread rule of F1.6).
"""
import itertools
import threading
import time

from cfg.logger_config import logger
from cfg.log_helpers import safe_text

DEFAULT_TIMEOUT_S = 60
MAX_PENDING = 50            # open questions at once; more are answered by the headless policy

_lock = threading.Lock()
_available = 0              # number of front ends that can answer
_pending = {}               # ask_id -> AskRequest
_ids = itertools.count(1)


def _now() -> float:
    return time.monotonic()


class AskRequest:
    def __init__(self, call: str, direct: bool, name: str, size, proto: str, ch_index: int, port_id: int,
                 timeout_s: int, guest: bool = False):
        self.ask_id = next(_ids)
        self.call = call                # peer as shown (to_call_str), may be text of a node connect
        self.direct = bool(direct)      # True: call checked (L2), 'always' / 'never' may remember it
        self.guest = bool(guest)        # telnet guest: call only claimed (shown as such, never direct)
        if self.guest:
            self.direct = False
        self.name = name
        self.size = size
        self.proto = proto
        self.ch_index = int(ch_index or 0)
        self.port_id = int(port_id if port_id is not None else -1)
        self.created = time.time()
        self.timeout_s = int(timeout_s)
        self._deadline = _now() + self.timeout_s
        self.decision = None            # None: open, True / False: answered
        self.remember = None            # 'allow' / 'deny': the operator wants the call remembered

    def expired(self) -> bool:
        return self.decision is None and _now() >= self._deadline

    def remaining(self) -> int:
        return max(0, int(round(self._deadline - _now())))

    def snapshot(self) -> dict:
        return dict(ask_id=self.ask_id, call=self.call, direct=self.direct, guest=self.guest, name=self.name,
                    size=self.size,
                    proto=self.proto, ch_index=self.ch_index, port_id=self.port_id, created=self.created,
                    remaining=self.remaining(), timeout_s=self.timeout_s)


FRONT_LEASE_S = 30          # a front end that said nothing for this long counts as gone (crash, lost link)
MAX_FRONTS = 32
_fronts = {}                # front end id -> monotonic deadline (Security-291 K2: each one on its own)


def set_available(flag: bool):
    """ a front end in this process (count; the facade uses front_end() with an id and a lease) """
    global _available
    with _lock:
        _available = _available + 1 if flag else max(0, _available - 1)


def front_end(front_id: str, flag: bool, lease_s: float = FRONT_LEASE_S) -> bool:
    """ a front end that can answer says it is there (flag, again within lease_s) or gone; False: too many """
    now = _now()
    with _lock:
        for key in [k for k, end in _fronts.items() if end <= now]:
            del _fronts[key]
        if not flag:
            _fronts.pop(front_id, None)
            return True
        if front_id not in _fronts and len(_fronts) >= MAX_FRONTS:
            return False
        _fronts[front_id] = now + lease_s
        return True


def available() -> bool:
    with _lock:
        return _available > 0 or any(end > _now() for end in _fronts.values())


def request(call, direct, name, size, proto, ch_index=0, port_id=-1, timeout_s=DEFAULT_TIMEOUT_S, guest=False):
    """ new question, or None (no front end, or too many open): the caller uses the headless policy """
    if not available():
        return None
    with _lock:
        if len(_pending) >= MAX_PENDING:
            logger.warning("FT: too many open accept questions, the headless policy decides")
            return None
        req = AskRequest(str(call or ''), direct, str(name or ''), size, str(proto or ''), ch_index, port_id,
                         timeout_s, guest)
        _pending[req.ask_id] = req
    logger.info(f"FT: asking the operator: {safe_text(req.call)!r}{' (telnet guest, unconfirmed)' if req.guest else ''} wants to send {safe_text(req.name)!r} "
                f"({size} bytes, {proto}), {req.timeout_s} s")
    return req


def pending() -> list:
    with _lock:
        reqs = [r for r in _pending.values() if r.decision is None and not r.expired()]
    return [r.snapshot() for r in sorted(reqs, key=lambda r: r.ask_id)]


def answer(ask_id: int, accept: bool, remember=None) -> bool:
    """ GUI: True if the question was still open. remember: None, 'allow' or 'deny' """
    with _lock:
        req = _pending.get(ask_id)
        if req is None or req.decision is not None or req.expired():
            return False
        req.decision = bool(accept)
        req.remember = remember if remember in ('allow', 'deny') and req.direct else None
    if req.remember:
        remember_call(req.call, req.remember == 'allow')
    return True


def close(req):
    if req is None:
        return
    with _lock:
        _pending.pop(req.ask_id, None)


def clear():
    """ tests """
    with _lock:
        _pending.clear()
        _fronts.clear()


def remember_call(call: str, allow: bool) -> bool:
    """ put the call (without SSID) on rx_allow_calls or rx_deny_calls and off the other list """
    from cfg.popt_config import POPT_CFG
    from cfg.ft_cfg import FT_CFG_LOCK, base_call
    base = base_call(call)
    if not base:
        return False
    try:
        with FT_CFG_LOCK:                   # the settings tab writes ft_cfg too
            cfg = POPT_CFG.get_ft_cfg()
            allow_l = [c for c in cfg.get('rx_allow_calls', []) if c != base]
            deny_l = [c for c in cfg.get('rx_deny_calls', []) if c != base]
            (allow_l if allow else deny_l).append(base)
            cfg['rx_allow_calls'], cfg['rx_deny_calls'] = allow_l, deny_l
            POPT_CFG.set_ft_cfg(cfg)
        POPT_CFG.request_save()             # on disk soon (writer thread): a crash must not lose the answer
    except Exception as ex:
        logger.warning(f"FT: cannot remember {base!r}: {ex!r}")
        return False
    logger.info(f"FT: {base} {'accepted' if allow else 'refused'} from now on (rx_"
                f"{'allow' if allow else 'deny'}_calls)")
    return True
