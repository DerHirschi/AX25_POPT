import time
from types import SimpleNamespace
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from UserDB.rights_manager import PRPRightsManager
from cfg.default_config import getNew_PRP_cfg
from cfg.popt_config import POPT_CFG
from prp.prp_const import PRP_NACK
from prp.prp_handshake_handler import PRPHandshakeHandler
from prp.prp_remote import PRPremote
from prp.prp_state_manager import PRPStateManager


class _FakeUserDB:
    def __init__(self, entries):
        self._entries = entries

    def get_entry(self, call_str, add_new=False):
        return self._entries.get(call_str)


class _FakePortHandler:
    def __init__(self, entries):
        self.userDB = _FakeUserDB(entries)


class _FakeIdent:
    def __init__(self, id_str):
        self.id_str = id_str
        self.software = 'PoPT'
        self.version = '2.123.64'


class _FakeCLI:
    cli_name = 'USER'       # PRIO 171: a sysop station (CLI_TYP_SYSOP) - only it sends a handshake on its own

    def __init__(self):
        self.ident = _FakeIdent('{PoPT-2.123.64-4}')

    def get_own_stat_identy(self):
        return self.ident


class _FakeRights:
    def __init__(self, handshake_always=False, cli_esc_always=True, timeout=90):
        self.handshake_always = handshake_always
        self.cli_esc_always = cli_esc_always
        self.timeout = timeout

    def get_prp_handshake_always(self, call_str):
        return self.handshake_always

    def get_prp_cli_esc_always(self, call_str):
        return self.cli_esc_always

    def get_prp_handshake_timeout(self):
        return self.timeout

    def is_remote_access_allowed(self, call_str):
        return True


class _FakePRPRoot:
    def __init__(self, handshake_always=False, cli_esc_always=True, timeout=90):
        self.uid = 'TEST-1'
        self.to_call_str = 'DL1ABC'
        self.prp_rights = _FakeRights(handshake_always, cli_esc_always, timeout)
        self.prp_state_manager = PRPStateManager(self)
        self.cli = _FakeCLI()
        self.ui_events = None
        self.auto_login = Mock(return_value=True)
        self.tx = []

    def prp_tx(self, **kwargs):
        self.tx.append(kwargs)
        return True


def restore_prp_cfg():
    old_cfg = dict(POPT_CFG.prp_cfg)
    yield
    POPT_CFG.set_prp_cfg(old_cfg)


def test_prp_cfg_defaults():
    cfg = getNew_PRP_cfg()
    assert cfg['handshake_always'] is False
    assert cfg['cli_esc_always'] is True
    assert 60 <= cfg['handshake_timeout'] <= 120


def test_prp_rights_user_override_and_global_fallback(restore_prp_cfg):
    POPT_CFG.set_prp_cfg(dict(
        handshake_always=False,
        cli_esc_always=True,
        handshake_timeout=90,
    ))
    entry = SimpleNamespace(
        prp_handshake_always=None,
        prp_cli_esc_always=None,
        prp_auto_login=False,
    )
    manager = PRPRightsManager(_FakePortHandler({'DL1ABC': entry}))

    assert manager.get_prp_handshake_always('DL1ABC') is False
    assert manager.get_prp_cli_esc_always('DL1ABC') is True

    entry.prp_handshake_always = True
    entry.prp_cli_esc_always = False
    entry.prp_auto_login = True

    assert manager.get_prp_handshake_always('DL1ABC') is True
    assert manager.get_prp_cli_esc_always('DL1ABC') is False
    assert manager.get_prp_auto_login('DL1ABC') is True


def test_prp_handshake_timeout_is_clamped(restore_prp_cfg):
    manager = PRPRightsManager(_FakePortHandler({}))

    POPT_CFG.set_prp_cfg(dict(handshake_timeout=5))
    assert manager.get_prp_handshake_timeout() == 60

    POPT_CFG.set_prp_cfg(dict(handshake_timeout=9999))
    assert manager.get_prp_handshake_timeout() == 3600


def test_disabled_handshake_suppresses_outgoing_for_all_peers(restore_prp_cfg):
    for software in ('PoPT', 'WinSTOP'):
        remote_identy = SimpleNamespace(software=software, version='1.0')
        root = _FakePRPRoot(handshake_always=False)
        handler = PRPHandshakeHandler(root)

        handler.init_from_cli(remote_identy)

        assert root.tx == []
        assert handler.is_pending is False
        assert root.prp_state_manager.get_remote('stat_identy') is None


def test_enabled_handshake_forces_all_peers(restore_prp_cfg):
    for software in ('PoPT', 'WinSTOP'):
        remote_identy = SimpleNamespace(software=software, version='1.0')
        root = _FakePRPRoot(handshake_always=True)
        handler = PRPHandshakeHandler(root)

        handler.init_from_cli(remote_identy)

        assert len(root.tx) == 1
        assert root.tx[0]['opt_id'] == 20
        assert handler.is_pending is True


def test_incoming_handshake_is_answered_when_outgoing_disabled(restore_prp_cfg):
    root = _FakePRPRoot(handshake_always=False)
    handler = PRPHandshakeHandler(root)

    handler.handle_cmd(b'{PoPT-2.123.64-4}\x00')

    assert len(root.tx) == 1
    assert root.tx[0]['opt_id'] == 20
    assert root.tx[0]['tx_flag'] is False
    assert handler.is_completed is True


def test_forced_cli_esc_is_added_to_handshake_states(restore_prp_cfg):
    root = _FakePRPRoot(handshake_always=True, cli_esc_always=True)
    handler = PRPHandshakeHandler(root)

    handler.initiate(short_format=False)

    identy, states = root.tx[0]['data'].split(b'\x00', 1)
    assert identy == b'{PoPT-2.123.64-4}'
    assert root.prp_state_manager.decode_payload(states)['cli_esc'] is True


def test_handshake_timeout_clears_pending_state(restore_prp_cfg):
    root = _FakePRPRoot(timeout=60)
    handler = PRPHandshakeHandler(root)
    root.prp_state_manager.set_remote('stat_identy', _FakeIdent('{PoPT-2.123.64-4}'))
    handler._pending = True
    handler._pending_since = time.monotonic() - 61

    handler.tasker()

    assert handler.is_pending is False
    assert root.prp_state_manager.get_remote('stat_identy') is None


def test_auto_login_only_when_enabled_and_password_available():
    prp = PRPremote.__new__(PRPremote)
    prp._handshake = SimpleNamespace(is_completed=True)
    prp._prp_auth = Mock()
    prp._prp_auth.is_authenticated.return_value = False
    prp._rights = Mock()
    prp._rights.get_prp_auto_login.return_value = True
    prp._rights.get_prp_secret.return_value = b'\x01' * 32     # N169: the stored PRP secret (H)
    prp._rights.get_sys_password.return_value = None
    prp._state_manager = SimpleNamespace(pending_states={}, get_remote=lambda key: None)
    prp._to_call_str = 'DL1ABC'
    prp._connection = SimpleNamespace(call_unproven=False)     # no connection counts as unproven (PRP-60)
    prp.cmd_login_request = Mock()

    assert prp.auto_login() is True
    prp.cmd_login_request.assert_called_once_with()

    prp._rights.get_prp_auto_login.return_value = False
    assert prp.auto_login() is False

    prp._rights.get_prp_auto_login.return_value = True
    prp._rights.get_prp_secret.return_value = None
    assert prp.auto_login() is False


def test_manual_handshake_delegates_to_handler():
    prp = PRPremote.__new__(PRPremote)
    prp._handshake = Mock()
    prp._handshake.initiate.return_value = True

    assert prp.manual_handshake() is True
    prp._handshake.initiate.assert_called_once_with(short_format=False)

    assert prp.manual_handshake(short_format=True) is True
    prp._handshake.initiate.assert_called_with(short_format=True)


def test_cli_esc_requires_completed_handshake():
    prp = PRPremote.__new__(PRPremote)
    prp._handshake = SimpleNamespace(is_completed=False)
    prp._state_manager = SimpleNamespace(own={'cli_esc': True})
    prp._rights = Mock()
    prp._rights.get_prp_cli_esc_always.return_value = True
    prp._cli_esc = Mock()
    prp._to_call_str = 'DL1ABC'

    assert prp.prp_tx_esc_cli(b'test') is False
    prp._cli_esc.send_cli_data.assert_not_called()


def test_failed_handshake_clears_no_auto_login_once(restore_prp_cfg):
    """ R72 bug hunt B4: the side bar's "handshake without login" belongs to that attempt; after its timeout or
    NACK the flag goes, so the next good handshake gets its auto login again """
    for end in ('nack', 'timeout'):
        root = _FakePRPRoot(handshake_always=True, timeout=60)
        root.no_auto_login_once = True
        handler = PRPHandshakeHandler(root)
        assert handler.initiate() is True
        if end == 'nack':
            handler.handle_resp(PRP_NACK)
        else:
            handler._pending_since -= 61
            handler.tasker()
        assert handler.is_pending is False
        assert root.no_auto_login_once is False, end


def test_cli_identity_without_sent_handshake_is_not_done(restore_prp_cfg):
    """ B5: no own identity, nothing sent: the identity the CLI saw alone does not make the handshake done """
    root = _FakePRPRoot(handshake_always=True)
    root.cli.ident = None
    handler = PRPHandshakeHandler(root)
    handler.init_from_cli(SimpleNamespace(software='PoPT', version='2.127.12'))
    assert root.tx == []
    assert handler.is_completed is False
    assert root.prp_state_manager.get_remote('stat_identy') is None


def test_done_survives_our_new_attempt_until_its_end(restore_prp_cfg):
    """ B3 (R72 bug hunt, spec section 4): after the peer's valid request the handshake is done; our own new
    attempt does not end it while it runs (the peer's login is not refused 'no handshake' in between); its
    timeout or NACK ends it """
    for end in ('answer', 'nack', 'timeout'):
        root = _FakePRPRoot(timeout=60)
        handler = PRPHandshakeHandler(root)
        assert handler.is_completed is False
        handler.handle_cmd(b'{PoPT-2.123.64-4}\x00')
        assert handler.is_completed is True
        assert handler.initiate() is True
        assert handler.is_pending is True
        assert handler.is_completed is True, end                # while our attempt runs
        if end == 'answer':
            assert handler.handle_resp(b'{PoPT-2.123.64-4}\x00') is True
            assert handler.is_completed is True
            continue
        if end == 'nack':
            handler.handle_resp(PRP_NACK)
        else:
            handler._pending_since -= 61
            handler.tasker()
        assert handler.is_completed is False, end
        assert root.prp_state_manager.get_remote('stat_identy') is None


def test_identity_set_alone_is_not_done(restore_prp_cfg):
    """ B3: only a valid exchange makes it done, not an identity written by someone else """
    root = _FakePRPRoot()
    handler = PRPHandshakeHandler(root)
    root.prp_state_manager.set_remote('stat_identy', _FakeIdent('{PoPT-2.123.64-4}'))
    assert handler.is_completed is False
    handler.initiate()
    handler.handle_resp(b'{PoPT-2.123.64-4}')                   # short form answer
    assert handler.is_completed is True


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'restore_prp_cfg': restore_prp_cfg})
