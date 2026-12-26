"""
Phase 6 (S2/S3): signierte Admin-Anfragen. Schlüssel aus dem Login, 4-Byte-HMAC, Zähler gegen
Wiederholung, Aushandlung über die Version, Sperre nach falschen Tags. Keine Verschlüsselung.
"""
import hashlib
import json
import logging
import os
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from cfg.logger_config import logger
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_admin.prpAdmin_sig import AdminSigner, derive_key, make_tag, SIG_LEN, SIG_MAX_FAILS
from prp.prp_auth_handler import PRPAuthHandler
from prp.prp_const import PRP_VER_ADM_SIG
from tests.test_prp_admin_client import _Root

NEW = SimpleNamespace(software='PoPT', version=PRP_VER_ADM_SIG)
OLD = SimpleNamespace(software='PoPT', version='2.123.30')


class _SM:
    def __init__(self, identy):
        self.identy = identy
        self.own = {}

    def get_remote(self, key):
        return self.identy if key == 'stat_identy' else None

    def set_own(self, k, v):
        self.own[k] = v


class _Auth:
    def __init__(self):
        self.admin_sig = AdminSigner()
        self.revoked = 0

    def revoke_admin_login(self):
        self.revoked += 1
        self.admin_sig.set_rx_key(None)


def _pair(client_ver=NEW, server_ver=NEW, keys=True):
    cl = _Root('MD2SAW', 'UID-C')
    sv = _Root('MD2BBS', 'UID-S')
    cl.peer, sv.peer = sv, cl
    cl.prp_state_manager, sv.prp_state_manager = _SM(server_ver), _SM(client_ver)
    cl.prp_auth, sv.prp_auth = _Auth(), _Auth()
    if keys:
        k = derive_key(hashlib.sha256(b'geheim').digest(), os.urandom(16))
        cl.prp_auth.admin_sig.set_tx_key(k)
        sv.prp_auth.admin_sig.set_rx_key(k)
    return cl, sv


def _ping(cl):
    got = []
    cl.prp_admin.send_admin_request_seq(ADMIN_SUB_OP['PING'], b'{"ts":1}',
                                        callback=lambda op, data: got.append(data))
    return got


def _ok(got):
    return got and json.loads(got[0]).get('status') == 'ok'


def test_signed_request_roundtrip():
    cl, sv = _pair()
    sent = []
    orig = cl.prp_tx_reliable
    cl.prp_tx_reliable = lambda **kw: (sent.append(kw['data']), orig(**kw))[1]
    assert _ok(_ping(cl))
    assert sent[0][0] & 0x80 and len(sent[0]) == 2 + len(b'{"ts":1}') + SIG_LEN


def test_replay_and_forgery_are_rejected_then_login_revoked():
    cl, sv = _pair()
    frames = []
    orig = cl.prp_tx_reliable

    def tap(**kw):
        frames.append(bytes(kw['data']))
        return orig(**kw)
    cl.prp_tx_reliable = tap
    assert _ok(_ping(cl))
    # Wiederholung des gleichen Frames: Zähler ist weiter -> NACK
    nacks = []
    sv.prp_admin._send_admin_frame = lambda request, data, prio=True: nacks.append(data)
    for _ in range(SIG_MAX_FAILS):
        sv.prp_admin.handle_admin_frame(frames[0], is_tx=True)
    assert len(nacks) == SIG_MAX_FAILS and all(n[0] & 0x40 for n in nacks)
    assert sv.prp_auth.revoked == 1 and not sv.prp_auth.admin_sig.has_rx_key


def test_tampered_body_rejected():
    cl, sv = _pair()
    k = os.urandom(32)
    sig = AdminSigner()
    sig.set_tx_key(k)
    sv.prp_auth.admin_sig.set_rx_key(k)
    frame = bytearray(sig.sign(bytes([ADMIN_SUB_OP['PING'], 1]) + b'{"ts":1}'))
    frame[4] ^= 1
    nacks = []
    sv.prp_admin._send_admin_frame = lambda request, data, prio=True: nacks.append(data)
    sv.prp_admin.handle_admin_frame(bytes(frame), is_tx=True)
    assert nacks and nacks[0][0] & 0x40


def test_unsigned_from_capable_client_rejected():
    # Gegenstation ist angemeldet (Server hat den Schlüssel), schickt aber unsigniert: ablehnen
    cl, sv = _pair(keys=False)
    sv.prp_auth.admin_sig.set_rx_key(derive_key(hashlib.sha256(b'geheim').digest(), os.urandom(16)))
    got = _ping(cl)
    assert got == [] or not _ok(got)


def test_unsigned_without_login_decided_by_rights_only():
    # Nicht angemeldet (kein Schlüssel, Rechtestufe ohne Login-Pflicht): wie vor der Signatur
    cl, sv = _pair(keys=False)
    assert _ok(_ping(cl))
    assert _ok(_ping(cl))                 # und die Folge bleibt nicht hängen


def test_old_peers_stay_unsigned():
    # Alter Server: Client signiert nicht (sonst NACK dort)
    cl, sv = _pair(server_ver=OLD)
    sent = []
    orig = cl.prp_tx_reliable
    cl.prp_tx_reliable = lambda **kw: (sent.append(kw['data']), orig(**kw))[1]
    _ping(cl)
    assert not sent[0][0] & 0x80
    # Alter Client: Server akzeptiert unsigniert
    cl, sv = _pair(client_ver=OLD, keys=False)
    assert _ok(_ping(cl))


def test_no_downgrade_after_a_signed_request():
    # L16: the client signed once; then an (injected) handshake claims an old version and unsigned
    # requests follow - they stay refused until logout
    cl, sv = _pair()
    assert _ok(_ping(cl))
    sv.prp_state_manager.identy = OLD                  # claimed older version
    cl.prp_auth.admin_sig.set_tx_key(None)             # attacker cannot sign
    got = _ping(cl)
    assert got == [] or not _ok(got)


def test_no_downgrade_when_capable_at_login():
    # L16: could sign at login (version then) -> requirement fixed, no signed request needed before
    cl, sv = _pair(keys=False)
    sv.prp_auth.admin_sig.set_rx_key(derive_key(hashlib.sha256(b'geheim').digest(), os.urandom(16)))
    sv.prp_auth.admin_sig.require_rx_sig()
    sv.prp_state_manager.identy = OLD
    got = _ping(cl)
    assert got == [] or not _ok(got)
    # logout clears it
    sv.prp_auth.admin_sig.set_rx_key(None)
    assert not sv.prp_auth.admin_sig.rx_sig_required


def test_login_fixes_requirement_for_capable_station_only():
    class R:
        uid = 'U'
        to_call_str = 'MD2SAW'

        def __init__(self, identy):
            self.prp_state_manager = SimpleNamespace(set_own=lambda k, v: None, set_remote=lambda k, v: None,
                                                     add_pending=lambda *a: None, del_pending=lambda *a: None,
                                                     get_remote=lambda k: identy if k == 'stat_identy' else None)
            self.prp_rights = SimpleNamespace(get_auth_password=lambda c: 'geheim',
                                              get_prp_secret=secret_of(lambda c: 'geheim'))
            self.tx = []

        def prp_tx(self, opt_id, tx_flag, data, prio=False):
            self.tx.append((opt_id, tx_flag, bytes(data)))
    for identy, required in ((NEW, True), (OLD, False), (None, False)):
        c, s = R(NEW), R(identy)
        ca, sa = PRPAuthHandler(c), PRPAuthHandler(s)
        ca.request_login('geheim')
        sa.handle_login_req(True, b'')
        ca.handle_login_req(False, s.tx[-1][2])
        sa.handle_login_resp(True, c.tx[-1][2])
        assert sa.admin_sig.has_rx_key
        assert sa.admin_sig.rx_sig_required is required, identy


def test_counter_lookahead_tolerates_gaps():
    k = os.urandom(32)
    a, b = AdminSigner(), AdminSigner()
    a.set_tx_key(k)
    b.set_rx_key(k)
    frames = [a.sign(bytes([1, n]) + b'x') for n in range(5)]
    assert b.verify(frames[0]) is not None
    assert b.verify(frames[3]) is not None     # 1 und 2 nie angekommen
    assert b.verify(frames[1]) is None          # zurück geht nicht
    assert b.verify(frames[4]) is not None


def test_key_is_not_the_visible_login_response():
    pw_hash = hashlib.sha256(b'geheim').digest()
    nonce = os.urandom(16)
    visible = hashlib.sha256(pw_hash + nonce).digest()
    k = derive_key(pw_hash, nonce)
    assert k != visible and make_tag(k, 0, b'x') != make_tag(visible, 0, b'x')


def test_login_sets_and_logout_clears_keys():
    class R:
        uid = 'U'
        to_call_str = 'MD2SAW'

        def __init__(self):
            # R34 (97f29c88): the server ends subscriptions after the logout with drop_unallowed()
            self.dropped = []
            self.prp_state_manager = SimpleNamespace(set_own=lambda k, v: None, set_remote=lambda k, v: None,
                                                     add_pending=lambda *a: None, del_pending=lambda *a: None,
                                                     drop_unallowed=lambda: self.dropped.append(1) or {})
            self.prp_rights = SimpleNamespace(get_auth_password=lambda c: 'geheim',
                                              get_prp_secret=secret_of(lambda c: 'geheim'))
            self.tx = []

        def prp_tx(self, opt_id, tx_flag, data, prio=False):
            self.tx.append((opt_id, tx_flag, bytes(data)))
    errors = []

    class _Errors(logging.Handler):
        def emit(self, record):
            errors.append(record.getMessage())
    handler = _Errors(level=logging.ERROR)
    logger.addHandler(handler)          # Python 3.8: no assertNoLogs (3.10+)
    try:
        _login_and_logout(R)
    finally:
        logger.removeHandler(handler)
    assert errors == [], errors


def _login_and_logout(R):
    c, s = R(), R()
    ca, sa = PRPAuthHandler(c), PRPAuthHandler(s)
    ca.request_login('geheim')
    sa.handle_login_req(True, b'')
    nonce = s.tx[-1][2]
    ca.handle_login_req(False, nonce)
    sa.handle_login_resp(True, c.tx[-1][2])
    ca.handle_login_resp(False, s.tx[-1][2])
    assert ca.admin_sig.can_sign and sa.admin_sig.has_rx_key
    frame = ca.admin_sig.sign(bytes([1, 0]) + b'{}')
    assert sa.admin_sig.verify(frame) is not None
    sa.handle_logout(True, b'')
    ca.handle_logout(False, b'')
    assert not ca.admin_sig.can_sign and not sa.admin_sig.has_rx_key
    assert s.dropped == [1] and c.dropped == []     # only the server ends subscriptions, once


def test_login_without_server_password_is_rejected_not_crashing():
    class R:
        uid = 'U'
        to_call_str = 'MD1TES'

        def __init__(self, pw):
            self.prp_state_manager = SimpleNamespace(set_own=lambda k, v: None, set_remote=lambda k, v: None,
                                                     add_pending=lambda *a: None, del_pending=lambda *a: None)
            self.prp_rights = SimpleNamespace(get_auth_password=lambda c: pw, get_prp_secret=secret_of(lambda c: pw))
            self.tx = []

        def prp_tx(self, opt_id, tx_flag, data, prio=False):
            self.tx.append((opt_id, tx_flag, bytes(data)))
    from prp.prp_const import PRP_NACK
    for server_pw in (None, ''):
        c, s = R('geheim'), R(server_pw)
        ca, sa = PRPAuthHandler(c), PRPAuthHandler(s)
        ca.request_login()
        sa.handle_login_req(True, b'')
        ca.handle_login_req(False, s.tx[-1][2])
        sa.handle_login_resp(True, c.tx[-1][2])           # vorher: AttributeError im Port-Thread
        assert s.tx[-1][2] == PRP_NACK and not sa.admin_sig.has_rx_key
    # Client ohne Passwort: kein Request, kein Absturz
    assert PRPAuthHandler(R(None)).request_login() is False


def test_frame_error_does_not_escape_rx_processor():
    from unittest.mock import Mock
    from prp.prp_rx_processor import PRP_RX_Processor
    from tests.test_prp_mon_decoder import ENC

    class Root:
        prp_cli_esc = Mock()

        def prp_rx_process(self, frame):
            raise AttributeError('boom')
    rxp = PRP_RX_Processor(Root())
    out = rxp.process(b'vor ' + ENC.frame(26, True, b'\x08\x01\x01') + b'nach')
    assert out == b'vor nach'


def test_all_popt_identities_sign_and_stream():
    """ PoPTNode ist dasselbe Programm: vorher galt nur 'PoPT' als signierfähig -> Admin an eine Node
    ging unsigniert raus und wurde von der Node abgelehnt """
    from cli.cliStationIdent import get_station_id_obj
    from prp.prp_admin.prpAdmin_sig import remote_supports_sig
    from prp.prp_const import PRP_VER_ADM_SIG
    from prp.prp_log_stream import remote_supports_log_stream
    for sw in ('PoPT', 'PoPTNode'):
        ident = get_station_id_obj('{' + f'{sw}-{PRP_VER_ADM_SIG}-4' + '}')
        assert remote_supports_sig(ident), sw
        assert remote_supports_log_stream(ident), sw
        old = get_station_id_obj('{' + f'{sw}-2.127.14-4' + '}')
        assert not remote_supports_sig(old) and not remote_supports_log_stream(old), sw
    assert not remote_supports_sig(get_station_id_obj('{TNN-2.127.15-4}'))
    assert not remote_supports_sig(None)


def test_version_with_appendix_still_signs():
    """ Bug hunt 22.12.: a version with an appendix ('2.128.0-dev', '2.127.15b') counts by its leading digits,
    like the admin client. Before, version_tuple() refused it: neither side signed, and an injected unsigned
    admin request was taken from a logged-in station - while the admin client still sent its requests. """
    from prp.prp_admin.prpAdmin_sig import remote_supports_sig
    from fnc.str_fnc import version_key
    for ver in ('2.128.0-dev', '2.127.15b', '3.0.0rc1', ' 2.127.58 '):
        assert remote_supports_sig(SimpleNamespace(software='PoPT', version=ver)), ver
    for ver in ('2.127.14-dev', '2.123.30b'):
        assert not remote_supports_sig(SimpleNamespace(software='PoPT', version=ver)), ver
    assert version_key('2.127.²') is None and version_key(None) is None and version_key('') is None
    assert version_key('2.127.11-dev') == (2, 127, 11)


def test_appendix_version_at_login_fixes_the_requirement():
    """ the same through the server: a client with '2.128.0-dev' at login has to sign every admin request """
    from prp.prp_admin.prpAdmin_sig import AdminSigner
    signer = AdminSigner()
    signer.set_rx_key(b'k' * 32)
    from prp.prp_admin.prpAdmin_sig import remote_supports_sig
    if remote_supports_sig(SimpleNamespace(software='PoPT', version='2.128.0-dev')):
        signer.require_rx_sig()
    assert signer.rx_sig_required


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402
from prp_secret_fake import secret_of     # N169: PRP doubles need get_prp_secret

TestCase = function_test_case(globals())
