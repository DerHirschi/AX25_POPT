"""
Remote GUI (R71, KOORDINATION; protocol doc/protokolle/fern_gui.md, client interface GUI>WEB-11 / WEB>GUI-9): the
Tk-free model of the connect dialog and of the connection state the main window shows.

- A profile is host, port, TLS and call of one core - never the password (fern_gui 4.1: the dialog asks every time;
  no system password store, KOORDINATION R71). Another address than this computer only with TLS (fern_gui 2).
- The GUI keeps, per core address, the profile and the pinned SHA-256 fingerprint of the core's certificate
  (fern_gui 11), in one file on the GUI's computer (ProfileStore). Written whole and atomically; keys that are no
  profile field never get in (a password handed in by mistake is dropped, never written).
- The client's answers: login errors by their class in front (error_kind), connection states (STATES) and the
  reasons of a lost login (WHY_KEYS), all as string keys of cfg/string_tab_remote.py. Unavailable (503: listener
  closing, remote lock, core going down) is shown without asking the password again; Refused (403, host not on
  the list) is a set-up error (WEB>GUI-9 a).
Python >= 3.8, standard library and cfg / gui.settings.web_model only.
"""
import json
import os
import re
import tempfile
import time

from gui.remote_connect.nogui_model import start_pick
from gui.settings.web_model import is_loopback, valid_host

DEFAULT_PORT = 10083            # cfg/web_cfg: the listener 'gui'
FIELDS = ('host', 'port', 'tls', 'call')
FILE_NAME = 'remote_gui.json'

# client states (WEB>GUI-9): connected / events_lost work; lost needs the password again; closed: logged out
# TB-FG-2 (DEV-Web 060947b21): resuming - the control connection broke, the client takes the login up again on a
# new one (no password); read only meanwhile, then connected (resumed) or lost
STATES = ('connecting', 'connected', 'events_lost', 'resuming', 'lost', 'closed')
WORKING = ('connected', 'events_lost')
# login errors by class (fern_gui 7 and the client's own); the order of the check does not matter
ERROR_KINDS = {'AuthFailed': 'auth', 'ProtocolMismatch': 'proto', 'Unavailable': 'unavailable',
               'Refused': 'refused', 'NoConnection': 'no_conn', 'CertUnknown': 'cert_unknown',
               'CertChanged': 'cert_changed'}
# PRIO 135: 'Refused' by what the listener or the client says - each its own text instead of "host name not
# allowed" for all (web/gui_listener.HOST_REFUSED, NetClient's plain-address refusal, api 'too many remote GUIs')
REFUSED_KINDS = (('host name not allowed', 'refused_host'), ('without TLS only', 'refused_plain'),
                 ('too many remote GUIs', 'refused_full'))
# why a login ended (client_state, state lost); anything else: the general text
# (R72 hunt: the listener says 'max_age', not 'max'; the client adds cert_changed, unavailable and ended -
# core/ui_port/net/api.ENDED_WHY and NetClient._lost, a test keeps them covered)
WHY_KEYS = {'connection_closed': 'rcon_why_closed', 'password_changed': 'rcon_why_password',
            'account_changed': 'rcon_why_account', 'remote_off': 'rcon_why_remote_off', 'idle': 'rcon_why_idle',
            'max': 'rcon_why_max', 'max_age': 'rcon_why_max', 'replaced': 'rcon_why_replaced',
            'listener_stop': 'rcon_why_unavailable', 'unavailable': 'rcon_why_unavailable',
            'cert_changed': 'rcon_why_cert', 'resume_misuse': 'rcon_why_resume_misuse'}
WHY_OTHER = ('logout', 'check_failed', 'ended')     # said with the general text (rcon_why_other)
_FP = re.compile(r'^[0-9a-f]{64}\Z')
LOCK_WAIT_S = 2.0           # SECURITY-450 KANN 1: read again and replace under one lock file (two remote windows)
LOCK_STALE_S = 10.0         # a lock older than this was left by a process that died: taken over
LOCK_STEP_S = 0.02


def key_of(host: str, port) -> str:
    """ the core address a profile and a pin belong to: host in lower case, port; IPv6 in brackets """
    host = str(host or '').strip().lower()
    if ':' in host and not host.startswith('['):
        host = f'[{host}]'
    return f'{host}:{int(port)}'


def address_of(key: str) -> tuple:
    """ (host, port) of a key of key_of ('host:port', '[::1]:port'); ('', 0) for anything else """
    host, _sep, port = str(key or '').rpartition(':')
    try:
        port = int(port)
    except ValueError:
        return '', 0
    return host[1:-1] if host.startswith('[') and host.endswith(']') else host, port


def profile_of(store, key: str) -> dict:
    """ the stored profile of a core address for the dialog; only a pin there: its address with TLS (a pin is a
        TLS certificate) """
    prof = store.profiles.get(key)
    if prof:
        return dict(prof)
    host, port = address_of(key)
    return {'host': host, 'port': port or DEFAULT_PORT, 'tls': True, 'call': ''}


def check(profile) -> list:
    """ [(field, string key)] of what keeps the profile from connecting; [] = fine """
    errors = []
    host = str(profile.get('host', '') or '').strip()
    if not valid_host(host):
        errors.append(('host', 'rcon_err_host'))
    try:
        port = int(profile.get('port'))
        ok = 1 <= port <= 65535 and not isinstance(profile.get('port'), bool)
    except (TypeError, ValueError):
        ok = False
    if not ok:
        errors.append(('port', 'rcon_err_port'))
    if not _valid_call(profile.get('call', '')):
        errors.append(('call', 'rcon_err_call'))
    return errors


PLAIN_FILE = 'remote_gui_plain.json'    # WEB-68 "remember for this target": next to the profiles (FILE_NAME)


def plain_may_warn(profile) -> bool:
    """ KOORDINATION>GUI-2-129 (N199, user 29.12. 03:45): a profile without TLS outside this computer - the dialog
    asks plain_is_public before the connect (in the background: a name is resolved). Before: a public address
    without TLS was refused in check() (rcon_err_tls); now it connects after a warning """
    host = str(profile.get('host', '') or '').strip()
    return bool(host) and valid_host(host) and not is_loopback(host) and not profile.get('tls')


def plain_is_public(host: str, port: int) -> bool:
    """ the facade's check (DEV-Web, core/ui_port/net/client.py): True = without TLS the password would leave the
    home network (also a name that does not resolve, any error). Blocks while a name resolves: not in the Tk thread """
    try:
        from core.ui_port.net.client import plain_is_public as check_public  # the facade (test_ui_port_arch_s2)
    except ImportError:
        return True         # a version without it: warn rather than not
    try:
        return bool(check_public(host, int(port)))
    except Exception:       # noqa: BLE001 - any error: warn
        return True


def plain_consent(store):
    """ the remembered targets (PlainConsent of the facade) in the folder of the profile file; None without it """
    try:
        from core.ui_port.net.client import PlainConsent
    except ImportError:
        return None
    folder = os.path.dirname(getattr(store, 'path', '') or '')
    if not folder:
        from cfg.constant import CFG_data_path
        folder = CFG_data_path
    try:
        return PlainConsent(os.path.join(folder, PLAIN_FILE))
    except Exception:       # noqa: BLE001 - not readable: nothing remembered, the warning comes
        return None


def _valid_call(call) -> bool:
    from cfg.notify_cfg import valid_call
    return valid_call(str(call or '').strip())


def clean(profile) -> dict:
    """ the profile as stored: only FIELDS, typed; never a password """
    return {'host': str(profile.get('host', '') or '').strip(), 'port': int(profile.get('port') or DEFAULT_PORT),
            'tls': bool(profile.get('tls')), 'call': str(profile.get('call', '') or '').strip().upper()}


def norm_fingerprint(text) -> str:
    """ a SHA-256 fingerprint as 64 lower hex digits ('' if it is none): colons and blanks may be in it """
    fp = re.sub(r'[\s:]', '', str(text or '')).lower()
    return fp if _FP.match(fp) else ''


def show_fingerprint(fp: str) -> str:
    """ for the user to compare: AB:CD:... in two lines of 16 pairs """
    fp = norm_fingerprint(fp)
    pairs = [fp[i:i + 2].upper() for i in range(0, len(fp), 2)]
    return '\n'.join(':'.join(pairs[i:i + 16]) for i in range(0, len(pairs), 16))


def error_kind(error) -> str:
    """ the kind of a login error of the client (its class in front, 'Class: text'); 'other' for the rest """
    head, _sep, text = str(error or '').partition(':')
    kind = ERROR_KINDS.get(head.strip(), 'other')
    if kind == 'refused':
        for marker, sub in REFUSED_KINDS:
            if marker in text:
                return sub
    return kind


def error_key(error) -> str:
    return f'rcon_err_{error_kind(error)}'


def why_key(why) -> str:
    return WHY_KEYS.get(str(why or ''), 'rcon_why_other')


def asks_password(state: str, why: str = '') -> bool:
    """ the dialog must ask for the password again: the login is gone (fern_gui 4.2 - the token died with the
        control connection); events_lost heals itself, closed was the user's own logout. Not after cert_changed:
        logging in again on this client never takes a certificate (SECURITY-448 SOLL 1) - the click opens a new
        connect instead, where the user compares the new fingerprint """
    return state == 'lost' and why != 'cert_changed'


SHORT_MAX = 28                  # characters of the status line entry (the bar must not grow at 1280x720)


def status_text(tr, state: str, call: str = '', role: str = '', remote_system=None, server: str = '') -> tuple:
    """ (short, full) for the main window's status line: the short entry ('⇄ MD2ABC admin', '⚠ disconnected')
        and the tooltip with server, role, system access and state """
    if state not in STATES:
        state = 'closed'
    role_txt = tr(f'rcon_role_{role}') if role in ('admin', 'operator', 'viewer') else str(role or '-')
    if state in WORKING:
        short = f"⇄ {call} {role_txt}".strip() + (' ⟳' if state == 'events_lost' else '')
    elif state in ('connecting', 'resuming'):
        short = f"… {tr('rcon_st_' + state)}"
    else:
        short = f"⚠ {tr('rcon_st_' + state)}"
    if len(short) > SHORT_MAX:
        short = short[:SHORT_MAX - 1].rstrip() + '…'
    sys_txt = '-' if remote_system is None else tr('rcon_sys_on' if remote_system else 'rcon_sys_off')
    full = tr('rcon_tip').format(call or '-', server or '-', role_txt, sys_txt, tr('rcon_st_' + state))
    return short, full


def read_only(state: str) -> bool:
    """ the window shows but sends nothing: not connected (KOORDINATION R71: marked as disconnected) """
    return state not in WORKING


def _start_choice_on(value) -> bool:
    """ KOORDINATION>GUI-2-138 (user 29.12., replaces N200 F3): off from the factory - only a stored True switches
    the start choice on; a missing or broken value is off """
    return value is True


START_COUNTDOWN_S = 20          # N200 F2: the start choice starts the station locally after this
START_COUNTDOWN_MAX_S = 600


def _countdown_s(value) -> int:
    """ N200 F2: seconds until the start choice starts locally, 0 = off (waits); a broken value: the default """
    if isinstance(value, bool) or not isinstance(value, int):
        return START_COUNTDOWN_S
    return min(max(value, 0), START_COUNTDOWN_MAX_S)


# N200: settings of this computer as client in remote_gui.json (not the station config: a client-only computer
# may have no station, and a remote admin never changes them over cfg.set). name -> normaliser (value or None)
def _on_unless_false(value) -> bool:
    """ PRIO 184 (rest a): the line wrap switches of a remote window (gui/guiMain/frames/text_wrap) - on unless
    stored off """
    return value is not False


SETTINGS = {'start_choice': _start_choice_on, 'start_countdown_s': _countdown_s,
            'start_pick': start_pick,          # PRIO 160 (user F3): 'headless' - the countdown starts without GUI
            'qso_wrap': _on_unless_false, 'mon_wrap': _on_unless_false}


class ProfileStore:
    """ the remote GUI's own file (fern_gui 11): {'profiles': {key: profile}, 'pins': {key: fingerprint},
        'last': key, 'settings': {name: value} (N200, SETTINGS)}. load() never raises (a broken file: empty, logged by
        the caller); save() writes it whole.
        Two --remote windows may run at once (KOORDINATION GUI-437 A): save() reads the file again and lays only this
        window's own changes over it (put, set_pin, drop_pin, remove) - a pin the other window took is never lost """

    def __init__(self, path: str = ''):
        if not path:
            from cfg.constant import CFG_data_path
            path = os.path.join(CFG_data_path, FILE_NAME)
        self.path = path
        self.profiles, self.pins, self.last = {}, {}, ''
        self._put, self._pinned, self._dropped = set(), set(), set()     # this window's changes since load()
        self._removed = set()           # profiles deleted in this window (KOORDINATION D8)
        self.settings, self._set = {}, set()    # N200: settings of this computer as client (SETTINGS), changed here

    def setting(self, name: str):
        """ N200: a setting of SETTINGS, its default when missing or broken """
        return SETTINGS[name](self.settings.get(name))

    def set_setting(self, name: str, value):
        self.settings[name] = SETTINGS[name](value)
        self._set.add(name)

    def load(self) -> bool:
        try:
            with open(self.path, encoding='utf-8') as f:
                data = json.load(f)
        except (OSError, ValueError):
            return False
        if not isinstance(data, dict):
            return False
        profiles = data.get('profiles') if isinstance(data.get('profiles'), dict) else {}
        self.profiles = {}
        for key, prof in profiles.items():
            if isinstance(prof, dict):
                try:
                    self.profiles[str(key)] = clean(prof)
                except (TypeError, ValueError):
                    continue
        pins = data.get('pins') if isinstance(data.get('pins'), dict) else {}
        self.pins = {str(k): norm_fingerprint(v) for k, v in pins.items() if norm_fingerprint(v)}
        self.last = str(data.get('last') or '') if data.get('last') in self.profiles else ''
        raw = data.get('settings') if isinstance(data.get('settings'), dict) else {}
        self.settings = {k: SETTINGS[k](raw[k]) for k in SETTINGS if k in raw}
        return True

    def put(self, profile) -> str:
        """ the profile used last (connected): stored without password -> its key """
        prof = clean(profile)
        key = key_of(prof['host'], prof['port'])
        self.profiles[key] = prof
        self.last = key
        self._put.add(key)
        self._removed.discard(key)
        return key

    def keys(self) -> list:
        """ the stored core addresses (profiles and pins), sorted """
        return sorted(set(self.profiles) | set(self.pins))

    def has(self, key: str) -> bool:
        return key in self.profiles or key in self.pins

    def remove(self, key: str) -> bool:
        """ KOORDINATION D8: the profile and the pinned fingerprint of one core address forgotten (the user
            confirmed it); the next connect there asks for the certificate again like the first. False: nothing
            stored for it """
        had = self.has(key)
        self.profiles.pop(key, None)
        self._put.discard(key)
        self._removed.add(key)
        self.drop_pin(key)
        if self.last == key:
            self.last = ''
        return had

    def last_profile(self) -> dict:
        return dict(self.profiles.get(self.last) or {'host': '127.0.0.1', 'port': DEFAULT_PORT, 'tls': False,
                                                     'call': ''})

    def pin_of(self, key: str) -> str:
        return self.pins.get(key, '')

    def set_pin(self, key: str, fingerprint) -> bool:
        """ after the user confirmed the fingerprint (first connect or an accepted change) """
        fp = norm_fingerprint(fingerprint)
        if not fp:
            return False
        self.pins[key] = fp
        self._pinned.add(key)
        self._dropped.discard(key)
        return True

    def drop_pin(self, key: str):
        self.pins.pop(key, None)
        self._dropped.add(key)
        self._pinned.discard(key)

    def _merge_disk(self):
        """ the file as it is now (another window may have written it) with this window's changes laid over it """
        disk = ProfileStore(self.path)
        if not disk.load():
            return                  # no file or a broken one: what this window holds is all there is
        profiles, pins = dict(disk.profiles), dict(disk.pins)
        for key in self._put:
            profiles[key] = self.profiles[key]
        for key in self._removed:
            profiles.pop(key, None)
        for key in self._pinned:
            pins[key] = self.pins[key]
        for key in self._dropped:
            pins.pop(key, None)
        self.profiles, self.pins = profiles, pins
        self.settings = dict(disk.settings, **{k: self.settings[k] for k in self._set})
        if self.last not in self._put:
            self.last = disk.last or self.last
        if self.last not in self.profiles:
            self.last = ''              # removed here (or the other window's last is gone)

    def save(self):
        """ the whole file, atomically (raises OSError: the caller says it was not kept). Reading it again and
            replacing it run under the lock file <file>.lock, so two windows saving at once never lose a pin
            (SECURITY-450 KANN 1/2); no lock within LOCK_WAIT_S: saved anyway (the worst case is a new certificate
            question, nothing is taken silently) """
        folder = os.path.dirname(os.path.abspath(self.path))
        os.makedirs(folder, exist_ok=True)
        locked = self._lock()
        try:
            self._write()
        finally:
            if locked:
                self._unlock()

    @property
    def lock_path(self) -> str:
        return self.path + '.lock'

    def _lock(self, wait_s: float = None) -> bool:
        wait_s = LOCK_WAIT_S if wait_s is None else wait_s
        end = time.monotonic() + wait_s
        while True:
            try:
                os.close(os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
                return True
            except FileExistsError:
                try:
                    if time.time() - os.path.getmtime(self.lock_path) > LOCK_STALE_S:
                        os.unlink(self.lock_path)       # left by a process that died
                        continue
                except OSError:
                    pass                                # the other window just let it go: try again below
            except OSError:
                return False                            # no lock file possible here: save without
            if time.monotonic() >= end:
                return False
            time.sleep(LOCK_STEP_S)

    def _unlock(self):
        try:
            os.unlink(self.lock_path)
        except OSError:
            pass        # already gone (taken over as stale): nothing to free

    def _write(self):
        self._merge_disk()
        data = {'profiles': {k: clean(p) for k, p in self.profiles.items()}, 'pins': dict(self.pins),
                'last': self.last, 'settings': {k: self.settings[k] for k in sorted(self.settings)}}
        folder = os.path.dirname(os.path.abspath(self.path))
        fd, tmp = tempfile.mkstemp(prefix='.remote_gui.', dir=folder)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=1, sort_keys=True)
            os.replace(tmp, self.path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass        # the temp file is gone already: nothing left to clean
            raise
