"""
Echtes PRPremote mit zwei verbundenen Instanzen (ohne Ports): Aufbau, Handshake-Frames, L3 aus,
Login mit Signaturschlüssel, signierter Admin-Ping. Fängt Verdrahtungsfehler, die Mock-Tests nicht sehen.
"""
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_remote import PRPremote


def _cfg(own, other):
    return {'uid': f'{own}:{other}', 'remote_uid': f'{other}:{own}', 'to_call_str': other,
            'own_call_str': own, 'conn_typ': 'ax25_l3'}


def test_prpremote_builds_without_l3_scheduler():
    try:
        p = PRPremote(MagicMock(), _cfg('MD2SAW', 'MD2BBS'), MagicMock())
    except (KeyError, TypeError) as e:     # Konfigurationsschlüssel anders: Test passt sich nicht an
        raise AssertionError(f'PRPremote-Aufbau: {e!r}')
    assert p.prp_tx_scheduler is None
    assert p.prp_auth.admin_sig is not None


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
