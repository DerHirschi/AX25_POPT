"""
R56 step 1 (KOORDINATION>PRP-58): one PRP station of the admin window as the facade sees it. The window and its tabs
read the row of the snapshot prp.station_states and act through the prp.* commands (prp/prp_ui_port.py) - no
PRPremote, no connection, no core handler.

The tabs keep their reads (get_rem_states, get_rem_state_by_key, prp_state_manager.pending_states ...): this class
answers them from the row. What they send goes out as a command; until its effect shows in the snapshot (one core
round), the keys sent count as pending here.

Step 2a: the admin jobs and the cache are the ClientProxy's (client_proxy.py), the live log is read through the
query prp.log_lines (LogLines below). Step 2b: the remote monitor frames through prp.mon_lines (mon_since). Tk-free.
"""
import time
from types import SimpleNamespace

from core.ui_port.plain import thaw
from core.ui_port.streams import unpack
from gui.guiMain.ui_access import core_call_then, core_call_then_try, core_query, core_query_async
from prp.prp_const import PRP_OPT_LOGIN_RESP, PRP_OPT_STATE_UPDATE

LOCAL_PENDING_S = 1.0       # keys sent count as pending this long, or until the snapshot shows them pending/applied



def _mon_pairs(answer, seq: int):
    """ an answer of prp.mon_text -> (newest seq, [(frame dict, text)], more); none: (seq, [], False) """
    if not answer:
        return seq, [], False
    answer = thaw(answer)
    frames, texts = answer.get('frames') or [], answer.get('texts') or []
    pairs = [(unpack(f), t if isinstance(t, str) else '') for f, t in zip(frames, texts) if isinstance(f, dict)]
    return int(answer.get('seq', seq)), pairs, bool(answer.get('more'))

class StationProxy:
    def __init__(self, owner, row: dict):
        self._owner = owner             # the window: its root has the UiClient
        self.row = dict(row)
        self._sent = {}                 # key -> (value, monotonic time sent)
        self.on_failed = None           # callable(name, error): a command the core did not do

    # -- identity
    @property
    def uid(self):
        return str(self.row.get('uid'))

    @property
    def inst(self):
        return self.row.get('inst')

    @property
    def to_call_str(self):
        return str(self.row.get('call') or '')

    @property
    def ch_id(self) -> int:
        return int(self.row.get('ch_id') or 0)

    def update(self, row: dict):
        self.row = dict(row)
        now = time.monotonic()
        rem, pend = self.row.get('rem') or {}, set(self.row.get('pending') or ())
        self._sent = {k: (v, t) for k, (v, t) in self._sent.items()
                      if now - t < LOCAL_PENDING_S and k not in pend and rem.get(k) != v}

    # -- what the tabs read
    @property
    def is_handshake(self) -> bool:
        return bool(self.row.get('handshake'))

    @property
    def is_handshake_pending(self) -> bool:
        return bool(self.row.get('hs_pending'))

    @property
    def get_rem_states(self) -> dict:
        return dict(self.row.get('rem') or {})

    def get_rem_state_by_key(self, key):
        return (self.row.get('rem') or {}).get(key)

    @property
    def get_own_states(self) -> dict:
        return dict(self.row.get('own') or {})

    @property
    def prp_state_manager(self):
        pending = {}
        keys = set(self.row.get('pending') or ()) | set(self._sent)
        if keys:
            pending[PRP_OPT_STATE_UPDATE] = {k: True for k in sorted(keys)}
        if self.row.get('login_pending'):
            pending[PRP_OPT_LOGIN_RESP] = {}
        return SimpleNamespace(pending_states=pending)

    @property
    def prp_rx_processor(self):
        meta = self.row.get('last_pack_meta')
        return SimpleNamespace(last_pack_meta=tuple(meta) if meta else None)

    @property
    def prp_auth(self):
        return SimpleNamespace(login_refusal=str(self.row.get('login_refusal') or ''))

    @property
    def rem_mon_wish(self) -> dict:
        return dict(self.row.get('rem_mon_wish') or {})

    @rem_mon_wish.setter
    def rem_mon_wish(self, wish):
        wish = {k: list(v) if isinstance(v, tuple) else v for k, v in dict(wish).items()}
        if wish == self.rem_mon_wish:
            return
        self.row['rem_mon_wish'] = dict(wish)
        self._call('prp.rem_mon_wish', wish=wish)

    @property
    def prp_log_stream(self):
        """ the live log of the remote, read through the facade (prp.log_lines) """
        stream = getattr(self, '_log_lines', None)
        if stream is None:
            stream = self._log_lines = LogLines(self)
        return stream

    def mon_since(self, seq: int, last: int = 0):
        """ the remote monitor frames after seq (prp.mon_lines) -> (newest seq, [frame dicts], more);
        last=n: the last n frames instead """
        answer = core_query(self._owner, 'prp.mon_lines', ch_id=self.ch_id, uid=self.uid, seq=int(seq),
                            last=int(last))
        if not answer:
            return seq, [], False
        answer = thaw(answer)
        frames = [unpack(f) for f in answer.get('frames') or [] if isinstance(f, dict)]
        return int(answer.get('seq', seq)), frames, bool(answer.get('more'))

    def mon_text_since(self, seq: int, last: int = 0, mon_cfg=None):
        """ the same frames with their monitor text, rendered in the core (prp.mon_text, R62)
        -> (newest seq, [(frame dict, text)], more) """
        answer = core_query(self._owner, 'prp.mon_text', ch_id=self.ch_id, uid=self.uid, seq=int(seq),
                            last=int(last), mon_cfg=dict(mon_cfg or {}))
        return _mon_pairs(answer, seq)

    def mon_text_async(self, seq: int, done, mon_cfg=None) -> int:
        """ PRIO 167 / audit 122 C: the frames after seq without waiting (prp.mon_text over core_query_async);
        done(newest seq, [(frame dict, text)], more) in the Tk thread - a refusal gives (seq, [], False). The ticket,
        0 without a client (done does not come then) """
        def got(ok, _error, answer):
            done(*_mon_pairs(answer if ok else None, seq))
        return core_query_async(self._owner, 'prp.mon_text', got, ch_id=self.ch_id, uid=self.uid, seq=int(seq),
                                last=0, mon_cfg=dict(mon_cfg or {}))

    # -- what the window and the tabs do
    def _call(self, name, done=None, **args):
        def failed(ok, error):
            if done is not None:
                done(ok, error)
            elif not ok and callable(self.on_failed):
                self.on_failed(name, error)
        return core_call_then(self._owner, name, failed, ch_id=self.ch_id, uid=self.uid, **args)

    def manual_handshake(self):
        return bool(self._call('prp.handshake'))

    def cmd_disco(self):
        return bool(self._call('prp.disco'))

    def cmd_login_request(self, done=None):
        """ True if the command went to the core; done(ok, error) when it is done (error: e.g. no password) """
        return bool(self._call('prp.login', done))

    def cmd_logout(self):
        return bool(self._call('prp.logout'))

    def send_remote_state_update(self, updates: dict, own=False, expect=None) -> bool:
        """ as PRPremote: False if nothing differs from the remote state (nothing sent); expect {key: the remote
        value shown} - another value at the core is a conflict there (GCV-38), only keys that are sent go """
        rem = self.row.get('rem') or {}
        diff = {k: v for k, v in dict(updates).items() if rem.get(k) != (list(v) if isinstance(v, tuple) else v)}
        if not diff and not own:
            return False
        sent = dict(updates) if own else diff
        expect = {k: v for k, v in dict(expect or {}).items() if k in sent}
        if not (self._state_update_expect(sent, own, expect) if expect else
                self._call('prp.state_update', updates=sent, own=bool(own))):
            return False
        now = time.monotonic()
        for k, v in diff.items():
            self._sent[k] = (v, now)
        return True

    def _state_update_expect(self, sent: dict, own: bool, expect: dict) -> bool:
        """ GCV-38: prp.state_update with expect; a core older than GCV-38 refuses the argument (unknown argument
        'expect', at once or in its job_done) - then once more without it, as before (that core has no conflict
        check to keep). Any other refusal is a refusal """
        def plain():
            return self._call('prp.state_update', updates=sent, own=bool(own))

        def done(ok, error):
            if not ok and _old_core(error):
                plain()
            elif not ok and callable(self.on_failed):
                self.on_failed('prp.state_update', error)
        job, why = core_call_then_try(self._owner, 'prp.state_update', done, ch_id=self.ch_id, uid=self.uid,
                                      updates=sent, own=bool(own), expect=expect)
        if not job and _old_core(why):
            return bool(plain())
        return bool(job)

    def update_own_states(self, updates: dict) -> bool:
        """ the own states only, nothing sent (prp.state_update own_only) """
        own = self.row.setdefault('own', {})
        own.update(dict(updates))
        return bool(self._call('prp.state_update', updates=dict(updates), own_only=True))

    def set_cli_esc(self, value: bool) -> bool:
        """ CLI-ESC on both sides: own state and the remote's """
        own = self.row.setdefault('own', {})
        own['cli_esc'] = bool(value)
        return self.send_remote_state_update({'cli_esc': bool(value)}, own=True)



def _old_core(error) -> bool:
    """ GCV-38: the refusal of a core without expect in prp.state_update """
    text = str(error or '')
    return 'unknown argument' in text and 'expect' in text


class ChannelProxy(StationProxy):
    """ R56 2b: the PRP link of a channel as the side bar sees it (row of prp.chan_states). Any link of a user
    channel, also one the station list does not take (listed False): then only its handshake can be started
    (prp.chan_handshake), the other commands refuse it in the core. """
    @property
    def listed(self) -> bool:
        return bool(self.row.get('listed'))

    @property
    def is_handshake_pending(self):
        pending = self.row.get('hs_pending')
        return None if pending is None else bool(pending)      # None: the handshake failed

    def manual_handshake(self):
        """ a listed station as in the admin window (prp.handshake, its auto login as configured); any other link
        through prp.chan_handshake (handshake only, no login after it) """
        return bool(self._call('prp.handshake' if self.listed else 'prp.chan_handshake'))


class LogLines:
    """ the part of PRPLogStream the log tab reads (remote_supports, rx_since, rx_bytes), from prp.log_lines """
    def __init__(self, station):
        self._station = station
        self.rx_bytes = 0

    def remote_supports(self) -> bool:
        return bool(self._station.row.get('log_supported'))

    def rx_since(self, seq: int):
        """ -> (newest seq, [records after seq]); more than one answer holds: the rest comes on the next call """
        answer = core_query(self._station._owner, 'prp.log_lines', ch_id=self._station.ch_id, uid=self._station.uid,
                            seq=int(seq))
        if not answer:
            return seq, []
        answer = thaw(answer)
        self.rx_bytes = int(answer.get('rx_bytes') or 0)
        return int(answer.get('seq', seq)), list(unpack(answer.get('records') or []))
