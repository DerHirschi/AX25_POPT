""" GCV-77 (KOORDINATION>PRP-162): a station without CLI (NO-CLI, the operator's terminal) had no identity of its own:
"Handshake" in the side bar did nothing (log: no own station identity) and an incoming handshake got a NACK.
Handbook (PRP-Handshake senden): stations without CLI never send on their own - "Eingehende Handshakes beantwortet
PoPT immer, und 'Handshake starten' im PRP-Admin geht immer". They speak as a PoPT terminal. """
import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from cfg.constant import CLI_TYP_NO_CLI, VER
from prp.prp_handshake_handler import PRPHandshakeHandler
from tests.test_prp_options import _FakePRPRoot


def _root(cli_name, ident):
    root = _FakePRPRoot(handshake_always=True)
    root.cli.cli_name = cli_name
    root.cli.ident = ident
    return root


def _cmds(root):
    return [f for f in root.tx if f['opt_id'] == 20 and f.get('tx_flag', True) is not False]


def test_manual_handshake_of_a_station_without_cli():
    root = _root(CLI_TYP_NO_CLI, None)
    assert PRPHandshakeHandler(root).initiate() is True
    sent = _cmds(root)
    assert len(sent) == 1
    assert bytes(sent[0]['data']).startswith(('{PoPT-%s-4}' % VER).encode())


def test_never_on_its_own_without_cli():
    root = _root(CLI_TYP_NO_CLI, None)
    PRPHandshakeHandler(root).init_from_cli(object())
    assert _cmds(root) == [], 'PRIO 171 stays: no handshake on its own'


def test_other_cli_without_identity_stays_without():
    """ only NO-CLI speaks as a terminal; a node or box without identity string is a fault, not a terminal """
    root = _root('NODE', None)
    assert PRPHandshakeHandler(root).initiate() is False
    assert _cmds(root) == []


from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
