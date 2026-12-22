"""
Telegram as notification target (Headless S6, stage 1; user decisions H11, Q8).

Stage 1 = notifications + /status, nothing else. The bot connects out only (HTTPS to the
Bot API, long polling): no open port, works behind NAT. Standard library only
(urllib + ssl + json), Python >= 3.8.

Target config (POPT_CFG 'notify' -> targets -> 'telegram'):
    enabled     on/off
    token       bot token from @BotFather. A secret: never logged, never exported
                without --with-secrets (key name 'token', cfg/cfg_transfer.py)
    chat_ids    allowed chats (numbers). Messages only go there; commands only from there
    commands    answer /status (long polling), default on
    api_url     only for tests: http(s)://127.0.0.1:<port>. Otherwise only https://api.telegram.org
                (the token goes into the URL). Never taken over by a config import
                (cfg/cfg_transfer.py IMPORT_LOCAL_KEYS)

Privacy: the hub sends only the short text unless 'details' is on. Telegram bot chats are
not end-to-end encrypted: Telegram sees every message.
Messages from unknown chats are ignored and logged (rate limited) without their text.
The /status thread survives every error: network and API errors, broken answers and odd
updates are logged (without token) and polling goes on after a growing pause (POLL_BACKOFF_S).

Sending, by the answer of the Bot API (notify bug hunt N1):
    429 Too Many Requests   wait retry_after (TargetBusy: the hub keeps the message, no attempt used up)
    no answer, 5xx          Telegram not reachable: wait OUTAGE_WAIT_S (growing), messages wait in the outbox
    401/404                 token refused: the target reports a problem for TOKEN_RETRY_S, messages wait
    403, 400 chat not found the chat blocked/removed the bot: that chat is left out for CHAT_RETRY_S, the others
                            get the message (before: every message tried 4 times and held all chats for 3.5 min)
    other 400               the text itself is refused: dropped at once (TargetRejected)
"""
import http.client
import json
import logging
import re
import ssl
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

from cfg.log_helpers import Throttle, log_throttled, mask_host
from cfg.logger_config import logger
from core.notify.targets import NotifyTarget, TargetBusy, TargetRejected

API_BASE       = 'https://api.telegram.org'
HTTP_TIMEOUT_S = 10
POLL_TIMEOUT_S = 25             # long polling: the server holds the request up to this time
POLL_BACKOFF_S = (5, 15, 30, 60, 120, 300)   # pause after 1st, 2nd, ... polling error in a row
MAX_MSG_LEN    = 4000           # Telegram limit is 4096 characters
UNKNOWN_LOG_S  = 600            # at most one log line about unknown chats in this time (all chats together)
TOKEN_RE       = re.compile(r'^\d{3,15}:[A-Za-z0-9_-]{30,64}$')
_LOOPBACK      = ('127.0.0.1', 'localhost', '::1', '[::1]')
OUTAGE_WAIT_S  = (30, 60, 120, 300)     # Telegram not reachable: wait before the next try (1st, 2nd, ... in a row)
TOKEN_RETRY_S  = 600                    # token refused (401/404): try again after this time (it may be fixed)
CHAT_RETRY_S   = 3600                   # chat refused the bot (403, chat not found): left out for this time
GROUP_GAP_S    = 3.0                    # group chats: Telegram allows about 20 messages a minute
_API_HOST      = 'api.telegram.org'


def valid_token(token) -> bool:
    return isinstance(token, str) and bool(TOKEN_RE.match(token))


def parse_chat_ids(value) -> list:
    """ [int] from a list or a comma separated text; invalid entries are left out """
    if isinstance(value, (str, int)):
        value = str(value).replace(';', ',').split(',')
    ret = []
    for item in value or ():
        try:
            chat = int(str(item).strip())
        except (TypeError, ValueError):
            continue
        if chat and chat not in ret:
            ret.append(chat)
    return ret


def mask_chat(chat) -> str:
    """ Chat id for log lines: 'tg-' + 6 hex of the installation's host mask (not traceable without the key) """
    return 'tg-' + mask_host(f'telegram:{chat}')[5:]


def api_url_ok(base: str) -> bool:
    """ https://api.telegram.org, or http(s) to loopback (tests). Nothing else: the token is in the URL """
    try:
        parts = urllib.parse.urlsplit(base)
    except ValueError:
        return False
    host = (parts.hostname or '').lower()
    if parts.scheme == 'https' and host == _API_HOST:
        return True
    return parts.scheme in ('http', 'https') and host in _LOOPBACK


class TelegramError(RuntimeError):
    """ An error of one Bot API call. code: HTTP/API error code, None = no answer (network). Text without token """
    def __init__(self, text: str, code=None, desc: str = '', retry_after=None):
        super().__init__(text)
        self.code = code
        self.desc = str(desc or '')
        self.retry_after = retry_after

    def chat_refused(self) -> bool:
        """ this chat will not take messages from the bot (blocked, kicked, deleted, unknown id) """
        return self.code == 403 or (self.code == 400 and 'chat not found' in self.desc.lower())

    def token_refused(self) -> bool:
        return self.code in (401, 404)

    def unreachable(self) -> bool:
        return self.code is None or self.code >= 500


def _retry_after(answer) -> int:
    try:
        value = int((answer.get('parameters') or {}).get('retry_after'))
    except (AttributeError, TypeError, ValueError):
        return 0
    return value if value > 0 else 0


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """ The token is part of the URL: never follow a redirect to another place """
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class TelegramAPI:
    """ The few Bot API calls stage 1 needs. Errors never contain the token """
    def __init__(self, token: str, api_url: str = '', timeout: float = HTTP_TIMEOUT_S):
        self._token   = token or ''
        self._base    = (api_url or API_BASE).rstrip('/')
        self._timeout = timeout
        self._opener  = urllib.request.build_opener(
            _NoRedirect, urllib.request.HTTPSHandler(context=ssl.create_default_context()))

    def _clean(self, text) -> str:
        text = str(text)
        return text.replace(self._token, '<token>') if self._token else text

    def call(self, method: str, params: dict, timeout=None) -> dict:
        """ Returns the 'result' or raises RuntimeError (text without token) """
        url = f'{self._base}/bot{self._token}/{method}'
        data = json.dumps(params).encode('utf-8')
        req = urllib.request.Request(url, data=data, headers={'Content-Type': 'application/json'})
        try:
            with self._opener.open(req, timeout=timeout or self._timeout) as resp:
                body = resp.read(1024 * 1024)
        except urllib.error.HTTPError as ex:
            try:
                answer = json.loads(ex.read(4096).decode('utf-8', 'replace'))
            except (ValueError, OSError, AttributeError, http.client.HTTPException):
                answer = {}
            answer = answer if isinstance(answer, dict) else {}
            desc = self._clean(str(answer.get('description', '') or '')[:200])
            raise TelegramError(self._clean(f'HTTP {ex.code} {desc}'.strip()), code=ex.code, desc=desc,
                                retry_after=_retry_after(answer)) from None
        except (urllib.error.URLError, OSError, ValueError, http.client.HTTPException) as ex:
            raise TelegramError(self._clean(f'{type(ex).__name__}: {getattr(ex, "reason", ex)}')) from None
        try:
            answer = json.loads(body.decode('utf-8', 'replace'))
        except ValueError:
            raise TelegramError('no JSON answer') from None
        if not isinstance(answer, dict) or not answer.get('ok'):
            desc = self._clean(str(answer.get('description', '') or '')[:200]) if isinstance(answer, dict) else ''
            code = answer.get('error_code') if isinstance(answer, dict) else None
            code = code if isinstance(code, int) and not isinstance(code, bool) else 0
            raise TelegramError(f'API error {desc}'.strip(), code=code, desc=desc,
                                retry_after=_retry_after(answer) if isinstance(answer, dict) else 0)
        return answer.get('result')

    def send_message(self, chat_id: int, text: str):
        return self.call('sendMessage', {'chat_id': chat_id, 'text': text[:MAX_MSG_LEN],
                                         'disable_web_page_preview': True})

    def get_updates(self, offset: int, timeout: int = POLL_TIMEOUT_S) -> list:
        result = self.call('getUpdates', {'offset': offset, 'timeout': timeout, 'allowed_updates': ['message']},
                           timeout=timeout + HTTP_TIMEOUT_S)
        return result if isinstance(result, list) else []


class TelegramTarget(NotifyTarget):
    min_gap_s = 1.0             # Telegram: about one message per second and chat

    def __init__(self, name: str, cfg: dict, api=None, clock=time.monotonic):
        super().__init__(name, cfg)
        self.token    = str(self.cfg.get('token') or '')
        self.chat_ids = parse_chat_ids(self.cfg.get('chat_ids'))
        self.api_url  = str(self.cfg.get('api_url') or '')
        self._api     = api or TelegramAPI(self.token, self.api_url)
        self._clock   = clock
        self._done    = (None, set())   # (text, chats that already have it): no double sends on retry
        self._hub     = None
        self._poller  = None
        self._refused = {}              # chat -> time until it is left out (403, chat not found)
        self._token_refused_until = 0.0
        self._outages = 0               # failed sends in a row because Telegram did not answer
        if any(chat < 0 for chat in self.chat_ids):
            self.min_gap_s = GROUP_GAP_S    # a group chat takes about 20 messages a minute

    def problem(self) -> str:
        if not valid_token(self.token):
            return 'no valid bot token'
        if not self.chat_ids:
            return 'no chat id'
        if self.api_url and not api_url_ok(self.api_url):
            return 'api_url not allowed'
        now = self._clock()
        if now < self._token_refused_until:
            return 'bot token refused by Telegram (check it in the settings)'
        if all(self._refused.get(chat, 0.0) > now for chat in self.chat_ids):
            return 'every chat refused the bot (blocked, removed or unknown chat id)'
        return ''

    def send(self, text: str) -> bool:
        if self.problem():
            return False
        now = self._clock()
        done = self._done[1] if self._done[0] == text else set()
        self._done = (text, done)
        ok = True
        for chat in self.chat_ids:
            if chat in done or self._refused.get(chat, 0.0) > now:
                continue
            try:
                self._api.send_message(chat, text)
                done.add(chat)
            except TelegramError as ex:
                if ex.chat_refused():
                    self._refuse_chat(chat, ex, now)
                    continue
                self._failed(ex, now)               # raises TargetBusy / TargetRejected, or returns
                ok = False
            except RuntimeError as ex:  # one try of one chat: the hub retries and logs the final drop (N2)
                logger.debug(f"Notify: telegram: {ex}")
                ok = False
        if ok and not done:
            # every chat refused the bot in this round: keep the message (problem() says why)
            raise TargetBusy('every chat refused the bot', CHAT_RETRY_S)
        if ok:
            if self._outages:
                logger.info(f"Notify: telegram reachable again (after {self._outages} failed tries)")
            self._outages = 0
            self._done = (None, set())
        return ok

    def _failed(self, ex, now):
        """ one failed call of a chat that has not refused the bot """
        if ex.code == 429:
            raise TargetBusy('Telegram rate limit', ex.retry_after or 5)
        if ex.token_refused():
            self._token_refused_until = now + TOKEN_RETRY_S
            logger.warning(f"Notify: telegram: bot token refused ({ex}); next try in {TOKEN_RETRY_S // 60} min")
            raise TargetBusy('bot token refused', TOKEN_RETRY_S)
        if ex.unreachable():
            wait = OUTAGE_WAIT_S[min(self._outages, len(OUTAGE_WAIT_S) - 1)]
            self._outages += 1
            if self._outages == 1:
                logger.warning(f"Notify: telegram not reachable ({ex}); messages wait")
            raise TargetBusy('Telegram not reachable', wait)
        if ex.code == 400:
            raise TargetRejected(f'Telegram: {ex.desc or ex}')
        logger.debug(f"Notify: telegram: {ex}")      # anything else: an attempt, the hub retries

    def _refuse_chat(self, chat, ex, now):
        self._refused[chat] = now + CHAT_RETRY_S
        log_throttled(logger, logging.WARNING, ('notify', 'telegram', 'refused', chat),
                      f"Notify: telegram: chat {mask_chat(chat)} refuses the bot ({ex.desc or ex.code}); "
                      f"left out for {CHAT_RETRY_S // 60} min")

    def dropped(self, text: str):
        """ the hub gave text up: a later message with the same text goes to every chat again (S15) """
        if self._done[0] == text:
            self._done = (None, set())

    # -- /status (long polling)
    def attach(self, hub):
        """ Called by the hub after creation: start the command poller if wanted """
        self._hub = hub
        if self.cfg.get('commands', True) and not self.problem():
            self._poller = TelegramPoller(self._api, self.chat_ids, hub.status_text)
            self._poller.start()

    def close(self):
        if self._poller is not None:
            self._poller.stop()
            self._poller = None


class TelegramPoller:
    """ getUpdates loop in its own thread: /status from allowed chats, everything else ignored """
    COMMANDS = ('/status', '/start', '/help')

    def __init__(self, api, chat_ids, status_text, clock=time.monotonic):
        self._api        = api
        self._chats      = set(chat_ids)
        self._status     = status_text
        self._clock      = clock
        self._offset     = 0
        self._stop       = threading.Event()
        self._thread     = None
        self._unknown    = Throttle(UNKNOWN_LOG_S, clock=lambda: self._clock())
        self.answered    = 0
        self.ignored     = 0
        self.errors      = 0

    def start(self):
        self._thread = threading.Thread(target=self._run, name='Notify-Telegram', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 2.0):
        """ Does not wait for a running long poll: the thread is a daemon and ends with it """
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout)

    def _wait(self, seconds: float):
        self._stop.wait(seconds)

    def _clean(self, ex) -> str:
        clean = getattr(self._api, '_clean', None)
        text = f'{type(ex).__name__}: {ex}' if not isinstance(ex, RuntimeError) else str(ex)
        return clean(text) if callable(clean) else type(ex).__name__

    def _run(self):
        errors = 0
        while not self._stop.is_set():
            t0 = self._clock()
            try:
                updates = self._api.get_updates(self._offset)
                if not isinstance(updates, list):
                    raise RuntimeError('getUpdates: no list')
            except Exception as ex:     # the thread must never end on an error (R22b)
                pause = POLL_BACKOFF_S[min(errors, len(POLL_BACKOFF_S) - 1)]
                pause = max(pause, min(getattr(ex, 'retry_after', 0) or 0, POLL_BACKOFF_S[-1]))   # 429
                errors += 1
                self.errors += 1
                logger.warning(f"Notify: telegram poll: {self._clean(ex)} (next try in {pause} s)")
                self._wait(pause)
                continue
            errors = 0
            self.handle(updates)
            if not updates and self._clock() - t0 < 1.0:
                self._wait(1.0)             # a server that does not hold the long poll: no busy loop

    def handle(self, updates: list):
        """ Never raises: a broken update is skipped, the others are handled """
        for upd in updates or ():
            if not isinstance(upd, dict):
                continue
            try:
                self._offset = max(self._offset, int(upd.get('update_id', 0)) + 1)
            except (TypeError, ValueError, OverflowError):
                continue
            try:
                self._handle_one(upd)
            except Exception as ex:     # e.g. status text failed: log, go on with the next update
                self.errors += 1
                logger.warning(f"Notify: telegram update skipped: {self._clean(ex)}")

    def _handle_one(self, upd: dict):
        msg = upd.get('message')
        if not isinstance(msg, dict):
            return
        chat_obj = msg.get('chat')
        chat = chat_obj.get('id') if isinstance(chat_obj, dict) else None
        if isinstance(chat, bool) or not isinstance(chat, int):
            chat = None
        if chat not in self._chats:
            self._log_unknown(chat)
            return
        text = msg.get('text')
        text = text.strip() if isinstance(text, str) else ''
        cmd = text.split()[0].split('@')[0].lower() if text else ''
        if cmd not in self.COMMANDS:
            return
        answer = self._status() if cmd == '/status' else 'PoPT: /status'
        try:
            self._api.send_message(chat, str(answer))
            self.answered += 1
        except RuntimeError as ex:
            log_throttled(logger, logging.WARNING, ('notify', 'telegram', 'answer'), f"Notify: telegram answer: {ex}")

    def _log_unknown(self, chat):
        """ Unknown senders: one INFO line per UNKNOWN_LOG_S for all of them, the chat id only masked
            (a personal id, audit N3); many senders give no flood. """
        self.ignored += 1
        ok, suppressed = self._unknown.allow('unknown')
        if ok:
            more = f", +{suppressed} more" if suppressed else ''
            logger.info(f"Notify: telegram: message from unknown chat {mask_chat(chat)} ignored"
                        f"{more} ({self.ignored} in all)")
