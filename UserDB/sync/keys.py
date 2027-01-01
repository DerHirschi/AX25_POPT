"""UDS1 partners and HMAC keys (S3a, doc/protokolle/userdb_sync.md 6; plan DEV-UserDB PLAN_UDS1_S3 E1-E4).

data/UserDB_sync_keys.json, mode 0600, written atomically; a file of its own (the cursor file may break harmlessly,
the keys may not):

    {"v": 1, "partners": {"<CALL>": {"cap": "W", "enabled": true, "key": "<hex>", "key_expected": true}}}

- A partner is registered by the sysop. Offers and requests are taken only from registered, enabled partners.
- cap: the rank cap of the partner's data (merge.effective_cap); never M or U.
- key: 32..64 hex characters (16..32 bytes). It never leaves this module except as bytes for uds1.sign / decode:
  key_set() tells "set yes/no" only; the one exception is new_key(), whose caller shows it once for the exchange
  outside the radio (E3).
- key_expected: once a key was set for a partner it stays True until the sysop clears the key on purpose. If the
  file breaks and the key is gone, the partner is refused (E2) instead of syncing without a signature.

A broken file: WARNING, it is moved aside as <file>.broken-<ts> (the old keys stay for the sysop), no partners, and
partners registered from then on expect a key until the sysop sets or clears one (load_failed; "an error never
means allowed"). Every change is written to a copy first and taken over only when the file is written. Tk-free.
"""
import json
import os
import re
import copy
import secrets
import threading
import time

from cfg.cfg_fnc import write_file_atomic
from cfg.constant import CFG_data_path
from cfg.logger_config import logger
from UserDB.sync import uds1

KEYS_FILE = 'UserDB_sync_keys.json'
CAPS = tuple(r for r in uds1.RANKS if r not in 'MU')     # a foreign source is never sysop / station itself
DEFAULT_CAP = 'W'
KEY_MIN_HEX = 32
KEY_MAX_HEX = 64
NEW_KEY_BYTES = 32
PARTNERS_MAX = 200
_HEX_RE = re.compile(r'[0-9a-f]+')     # fullmatch: no '\n' (R73)


class KeyError_(ValueError):
    """ a refused value; .reason is the error key of the facade """

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def norm_call(call) -> str:
    """ the partner call as used on the link (upper case, SSID allowed), else KeyError_('call') """
    text = str(call or '').strip().upper()
    if not uds1.valid_call(text):
        raise KeyError_('call')
    return text


def norm_key(key) -> str:
    """ a key as the sysop typed it (spaces, ':' and '-' allowed as separators, any case) -> lower hex """
    text = re.sub(r'[\s:\-]', '', str(key or '')).lower()
    if not KEY_MIN_HEX <= len(text) <= KEY_MAX_HEX or len(text) % 2 or not _HEX_RE.fullmatch(text):
        raise KeyError_('key')
    return text


class SyncPartners:
    def __init__(self, path: str = ''):
        self.path = path or os.path.join(CFG_data_path, KEYS_FILE)
        self._lock = threading.Lock()
        self.load_failed = False            # the file was broken at start: new partners expect a key (SOLL 3)
        self.aside_failed = False           # ... and could not be moved aside: never written over (SECURITY-28)
        self._partners = self._load()

    # ------------------------------------------------------------------ file
    def _load(self) -> dict:
        """ the partners of the file. Broken = unreadable, no JSON, or valid JSON of a wrong form (no object, partners
            no object, a bad call, a missing field or one of a wrong type, more than PARTNERS_MAX): fail closed
            (KOORDINATION 26.12. MUSS, SECURITY>KOORDINATION-356) - moved aside as .broken-<time>, load_failed (new
            partners expect a key, the window says so), never written over """
        try:
            with open(self.path, encoding='utf-8') as f:
                raw = json.load(f)
        except FileNotFoundError:
            return {}
        except (OSError, ValueError) as e:
            return self._broken(type(e).__name__)
        self._private(self.path)
        out, why = self._parse(raw)
        if why:
            return self._broken(why)
        return out

    @staticmethod
    def _parse(raw):
        """ (partners, '') or ({}, why) """
        partners = raw.get('partners') if isinstance(raw, dict) else None
        if not isinstance(partners, dict):
            return {}, 'form'
        if len(partners) > PARTNERS_MAX:
            return {}, 'too many partners'
        out = {}
        for call, item in partners.items():
            if not isinstance(call, str) or not uds1.valid_call(call) or not isinstance(item, dict):
                return {}, 'entry'
            cap, enabled, expected, key = (item.get(k) for k in ('cap', 'enabled', 'key_expected', 'key'))
            if cap not in CAPS or not isinstance(enabled, bool) or not isinstance(expected, bool) \
                    or not isinstance(key, str):
                return {}, 'field'
            try:
                key = norm_key(key) if key else ''
            except KeyError_:
                return {}, 'key'
            out[call] = {'cap': cap, 'enabled': enabled, 'key_expected': expected, 'key': key}
            if item.get('apply_mail_direct') is True:
                out[call]['apply_mail_direct'] = True
        return out, ''

    def _broken(self, why: str) -> dict:
        self.load_failed = True
        aside = f'{self.path}.broken-{int(time.time())}'
        try:
            os.replace(self.path, aside)        # keep the old keys for the sysop, never overwrite them
            self._private(aside)
        except OSError:
            aside = ''
            self.aside_failed = True
        logger.warning(f"User-DB sync: {os.path.basename(self.path)} broken ({why}), "
                       f"no sync partners until they are registered again"
                       + (f"; kept as {os.path.basename(aside)}" if aside else '; could not be moved aside'))
        return {}

    @staticmethod
    def _private(path: str):
        """ SECURITY>KOORDINATION-356 SOLL 2: the key file (and its .broken copy) readable by its owner only """
        if os.name != 'posix':
            return
        try:
            mode = os.stat(path).st_mode & 0o777
            if mode & 0o077:
                os.chmod(path, 0o600)
                logger.warning(f"User-DB sync: {os.path.basename(path)} was readable by others (mode "
                               f"{mode:o}), set to 600")
        except OSError as ex:
            logger.warning(f"User-DB sync: mode of {os.path.basename(path)} not checked or set "
                           f"({type(ex).__name__}) - check it by hand")

    def _commit(self, partners: dict):
        """ under the lock: writes partners (a changed copy) and takes it over only when the file is written -
            memory and file never differ (SOLL 2); a failed write -> KeyError_('save'), nothing changed """
        if self.aside_failed:
            if os.path.exists(self.path):
                logger.error(f"User-DB sync: {os.path.basename(self.path)} is broken and could not be moved aside; "
                             f"save it by hand and remove it, then change the partners again")
                raise KeyError_('save')
            self.aside_failed = False
        data = json.dumps({'v': 1, 'partners': partners}, sort_keys=True, indent=1).encode('utf-8')
        try:
            write_file_atomic(self.path, lambda f: f.write(data), mode=0o600)
        except OSError as ex:
            logger.error(f"User-DB sync: {os.path.basename(self.path)} not written ({type(ex).__name__}), "
                         f"change not taken")
            raise KeyError_('save')
        self._partners = partners

    # ------------------------------------------------------------------ partners
    def set_partner(self, call, cap: str = DEFAULT_CAP, enabled: bool = True, apply_mail_direct=None) -> str:
        """ register or change a partner; the call as normalized. apply_mail_direct (PRIO 122 S4, N11, default
            off): signed mail data of this partner written without preview; None keeps it """
        call = norm_call(call)
        if cap not in CAPS:
            raise KeyError_('cap')
        with self._lock:
            if call not in self._partners and len(self._partners) >= PARTNERS_MAX:
                raise KeyError_('full')
            new = copy.deepcopy(self._partners)
            ent = new.setdefault(call, {'key': '', 'key_expected': self.load_failed})
            ent['cap'], ent['enabled'] = cap, bool(enabled)
            if apply_mail_direct is not None:
                ent['apply_mail_direct'] = bool(apply_mail_direct)
            self._commit(new)
        return call

    def remove(self, call) -> bool:
        call = norm_call(call)
        with self._lock:
            if call not in self._partners:
                return False
            new = copy.deepcopy(self._partners)
            del new[call]
            self._commit(new)
        return True

    def resolve(self, call) -> str:
        """ R83-1 B8 (KOORDINATION>CORE-353, rule as B1): the registry key of the call on the link - the call itself
            when it is registered (a partner set with its SSID comes first), else the partner without SSID for any
            SSID of its call (key, rank, on/off and cursor of that entry), else the call as given (not a partner) """
        try:
            call = norm_call(call)
        except KeyError_:
            return str(call or '').strip().upper()
        base = call.split('-', 1)[0]
        with self._lock:
            if call in self._partners or base == call or base not in self._partners:
                return call
        return base

    def get(self, call) -> dict:
        """ {call, cap, enabled, key_set, key_expected} of a partner, {} if not registered - never the key.
            R83-1 B8: an SSID call finds the partner without SSID (resolve); 'call' is the registry key """
        try:
            call = self.resolve(norm_call(call))
        except KeyError_:
            return {}
        with self._lock:
            ent = self._partners.get(call)
            if ent is None:
                return {}
            return {'call': call, 'cap': ent['cap'], 'enabled': ent['enabled'], 'key_set': bool(ent['key']),
                    'key_expected': ent['key_expected'], 'apply_mail_direct': ent.get('apply_mail_direct') is True}

    def list(self) -> list:
        with self._lock:
            calls = sorted(self._partners)
        return [self.get(c) for c in calls]

    def accepts(self, call) -> bool:
        """ a registered, enabled partner whose key is there if one is expected (E2) """
        info = self.get(call)
        return bool(info) and info['enabled'] and (info['key_set'] or not info['key_expected'])

    # ------------------------------------------------------------------ keys
    def set_key(self, call, key) -> str:
        """ stores the key of a registered partner (normalized); from now on its signature is mandatory """
        call, key = norm_call(call), norm_key(key)
        with self._lock:
            if call not in self._partners:
                raise KeyError_('not-partner')
            new = copy.deepcopy(self._partners)
            new[call]['key'], new[call]['key_expected'] = key, True
            self._commit(new)
        return call

    def new_key(self, call) -> str:
        """ makes, stores and returns a new random key (hex) - the only time it is handed out (E3) """
        key = secrets.token_hex(NEW_KEY_BYTES)
        self.set_key(call, key)
        return key

    def clear_key(self, call) -> bool:
        """ the sysop removes the key on purpose: no signature expected any more """
        call = norm_call(call)
        with self._lock:
            if call not in self._partners:
                return False
            new = copy.deepcopy(self._partners)
            new[call]['key'], new[call]['key_expected'] = '', False
            self._commit(new)
        return True

    def key_bytes(self, call):
        """ the key as bytes for uds1.sign / uds1.decode, None without one """
        try:
            call = self.resolve(norm_call(call))          # R83-1 B8: the key of the partner without SSID too
        except KeyError_:
            return None
        with self._lock:
            ent = self._partners.get(call)
            return bytes.fromhex(ent['key']) if ent and ent['key'] else None

    def cap(self, call) -> str:
        return self.get(call).get('cap', DEFAULT_CAP)
