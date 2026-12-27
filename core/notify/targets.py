"""
Targets of the notification interface (Headless S2). A target gets ready text and
says whether it was delivered; the hub (core/notify/hub.py) does grouping, throttling,
retries and the privacy filter. 'telegram' (S6), 'pr_mail' (local BBS mail) and 'popup' (GUI window)
are built in, more through register_target_type().

A target's send() runs in the notify worker thread, never in the port or GUI thread.
It may block, but at most a few seconds (own timeout). Tk-free.
"""
import re

from cfg.log_helpers import mask_host, safe_text
from cfg.logger_config import logger

_IPV4_RE = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
_IPV6_RE = re.compile(r'(?<![\w:])(?=[0-9A-Fa-f:]*::|(?:[0-9A-Fa-f]{1,4}:){7})'
                      r'[0-9A-Fa-f:]{2,39}(?:%\w+)?(?![\w:])')
LOG_LINE_MAX = 300      # characters of one notification in the log


def mask_ips(text: str) -> str:
    """ Every IPv4/IPv6 address in the text replaced by mask_host(address) """
    text = _IPV4_RE.sub(lambda m: mask_host(m.group(0)), str(text or ''))
    return _IPV6_RE.sub(lambda m: mask_host(m.group(0)), text)


class TargetBusy(Exception):
    """ send() raises it when the service cannot take the message now (rate limit, outage, refused token):
    the hub keeps the message and tries again after `wait` seconds. Not counted as an attempt, so an outage
    does not use up the attempts; a long one is bounded by the outbox (the oldest goes, logged). """
    def __init__(self, reason: str, wait: float):
        super().__init__(reason)
        self.reason = str(reason)
        self.wait = float(wait)


class TargetRejected(Exception):
    """ send() raises it when the service refuses this message for good (e.g. Telegram 400 for the text):
    the hub drops it at once instead of trying three more times. """
    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = str(reason)


class NotifyTarget:
    """ Base class. cfg: the target's section of the 'notify' config """
    min_gap_s = 1.0         # least time between two messages of this target
    local     = False       # False = leaves this station (Telegram, mail): details without plain IPs
    skip_categories = frozenset()   # categories never sent to this target (e.g. mail about mail)
    waiting_problems = frozenset()  # problem() texts the target waits out: logged as INFO (the messages stay)

    def __init__(self, name: str, cfg: dict):
        self.name = name
        self.cfg  = dict(cfg or {})

    def problem(self) -> str:
        """ '' = ready, else why the target can't send (shown in the log once) """
        return ''

    def send(self, text: str) -> bool:
        """ True = delivered, False = failed (the hub retries up to MAX_TRIES). May raise TargetBusy or
        TargetRejected; any other exception counts as a failed attempt. """
        raise NotImplementedError

    def dropped(self, text: str):
        """ The hub gave this message up (last attempt failed, or pushed out of a full outbox): forget any
        per-message state kept for retries. Never raises. """

    def close(self):
        pass


class LogTarget(NotifyTarget):
    """ Writes the notification into the PoPT log (always available; also for tests).
        Log lines on INFO and higher carry no plain IP (audit N4): masked here, one line,
        no control characters from texts that came over the air or the network. """
    min_gap_s = 0.0
    local     = True

    def send(self, text: str) -> bool:
        line = ' | '.join(mask_ips(part) for part in str(text or '').split('\n'))
        logger.info(f"Notify: {safe_text(line, LOG_LINE_MAX)}")
        return True


TARGET_TYPES = {
    'log': LogTarget,
}


def register_target_type(name: str, cls):
    TARGET_TYPES[name] = cls


def _builtin(type_name):
    """ Built-in types loaded on first use (no network modules at import time) """
    if type_name == 'telegram':
        from core.notify.telegram import TelegramTarget
        return TelegramTarget
    if type_name == 'pr_mail':
        from core.notify.bbs_mail import PrMailTarget
        return PrMailTarget
    if type_name == 'popup':
        from core.notify.popup import PopupTarget
        return PopupTarget
    return None


def make_target(name: str, cfg: dict):
    """ Target object for a config entry, None if the type is unknown """
    type_name = str(cfg.get('type', name)) if isinstance(cfg, dict) else name
    cls = TARGET_TYPES.get(type_name) or _builtin(type_name)
    if cls is None:
        return None
    return cls(name, cfg)
