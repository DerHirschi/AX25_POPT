""" PRIO 171 (user 29.12.): a PRP handshake on its own only from a sysop station. A node, a BBS (BOX), converse,
a converse link, MCAST or a station without CLI never sends one - not with the global option, not with "yes" in the
partner's UserDB entry, not with an unreadable CLI type (fail-closed). A purpose-bound exception passes only if it
is listed (none yet). Incoming handshakes and the manual start stay as they were. """
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from cfg.constant import CLI_TYP_SYSOP
from cli.cli_frontends.cliBOX import BoxCLI
from cli.cli_frontends.cliConv import ConverseCLI, ConverseStationCLI
from cli.cli_frontends.cliConvLink import ConverseLinkCLI
from cli.cli_frontends.cliMCAST import MCastCLI
from cli.cli_frontends.cliNODE import NodeCLI
from cli.cli_frontends.cliNONE import NoneCLI
from cli.cli_frontends.cliSYSOP import UserCLI
from prp import prp_handshake_handler as hh
from prp.prp_handshake_handler import PRPHandshakeHandler
from tests.test_prp_options import _FakePRPRoot

NEVER = (NodeCLI, BoxCLI, ConverseCLI, ConverseStationCLI, ConverseLinkCLI, MCastCLI, NoneCLI)
REMOTE = object()


def _root(cli_cls, handshake_always=True):
    """ a PRP root whose connection runs a CLI of cli_cls; handshake_always: what the rights say for the partner
    (UserDB entry before the global option) """
    root = _FakePRPRoot(handshake_always=handshake_always)
    if cli_cls is not None:
        root.cli.cli_name = cli_cls.cli_name
    return root


def _sent(root):
    return [f for f in root.tx if f['opt_id'] == 20 and f.get('tx_flag', True) is not False]


def test_sysop_station_sends_with_the_option_and_not_without():
    root = _root(UserCLI)
    assert UserCLI.cli_name == CLI_TYP_SYSOP
    PRPHandshakeHandler(root).init_from_cli(REMOTE)
    assert len(_sent(root)) == 1, 'a sysop station sends its handshake on its own'
    root = _root(UserCLI, handshake_always=False)
    PRPHandshakeHandler(root).init_from_cli(REMOTE)
    assert _sent(root) == [], 'counter-check: the option off sends nothing'


def test_node_bbs_converse_mcast_none_never_send():
    for cls in NEVER:
        root = _root(cls, handshake_always=True)        # the option on / "yes" in the partner's entry
        handler = PRPHandshakeHandler(root)
        handler.init_from_cli(REMOTE)
        assert root.tx == [], cls.__name__
        assert handler.is_pending is False and handler.is_completed is False, cls.__name__
        assert handler.may_send_on_its_own() is False, cls.__name__


def test_unreadable_cli_type_sends_nothing():
    for name in (None, '', 42, 'user'):
        root = _root(UserCLI)
        root.cli.cli_name = name
        PRPHandshakeHandler(root).init_from_cli(REMOTE)
        assert root.tx == [], repr(name)
    root = _root(UserCLI)
    handler = PRPHandshakeHandler(root)
    with mock.patch.object(type(root), 'cli', property(lambda _self: (_ for _ in ()).throw(AttributeError('gone'))),
                           create=True):
        assert handler.may_send_on_its_own() is False
        handler.init_from_cli(REMOTE)
    assert root.tx == []


def test_purpose_passes_only_if_listed():
    root = _root(BoxCLI, handshake_always=False)
    PRPHandshakeHandler(root).init_from_cli(REMOTE, purpose='bbs_fwd')
    assert root.tx == [], 'no purpose is listed yet'
    assert hh.AUTO_HANDSHAKE_PURPOSES == frozenset()
    with mock.patch.object(hh, 'AUTO_HANDSHAKE_PURPOSES', frozenset({'bbs_fwd'})):
        root = _root(BoxCLI, handshake_always=False)
        PRPHandshakeHandler(root).init_from_cli(REMOTE, purpose='bbs_fwd')
        assert len(_sent(root)) == 1, 'a listed purpose sends on a BBS too'
        root = _root(BoxCLI, handshake_always=True)
        PRPHandshakeHandler(root).init_from_cli(REMOTE, purpose='other')
        assert root.tx == [], 'counter-check: another purpose does not'


def test_incoming_and_manual_stay():
    for cls in NEVER:
        root = _root(cls, handshake_always=False)
        handler = PRPHandshakeHandler(root)
        handler.handle_cmd(b'{PoPT-2.123.64-4}\x00')
        assert len(root.tx) == 1 and root.tx[0]['tx_flag'] is False, cls.__name__     # the answer
        assert handler.is_completed is True, cls.__name__
        root = _root(cls, handshake_always=False)
        assert PRPHandshakeHandler(root).initiate() is True, cls.__name__             # "Start handshake"
        assert len(_sent(root)) == 1, cls.__name__


from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
