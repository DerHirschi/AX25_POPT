"""
Stationsliste im PRP-Admin: eingehende Verbindungen (die Gegenstation steuert uns) erscheinen
nur, wenn sie ausdrücklich gewählt wurden. Gesteuert wird über die eigene, ausgehende Verbindung.
"""
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from gui.prp.admin import admin_window as aw


def _fake_win(conns, explicit=()):
    ph = SimpleNamespace(connection_manager=SimpleNamespace(get_all_connections=lambda with_null=True: conns))
    return SimpleNamespace(_gui_root=SimpleNamespace(get_PH_mainGUI=lambda: ph), _explicit_uids=set(explicit))


def test_incoming_connection_hidden_unless_chosen():
    with mock.patch.object(aw, 'PRPremote', object):
        out = SimpleNamespace(uid='MD2SAW:MD1TES', prp=object(), is_incoming_conn=False)   # CH 1, wir steuern
        inc = SimpleNamespace(uid='MD1TES:MD2SAW', prp=object(), is_incoming_conn=True)    # CH 13, wir werden gesteuert
        conns = {1: out, 13: inc}
        assert list(aw.PRPAdminWindow._all_prp(_fake_win(conns))) == ['MD2SAW:MD1TES']
        assert set(aw.PRPAdminWindow._all_prp(_fake_win(conns, explicit={'MD1TES:MD2SAW'}))) == \
            {'MD2SAW:MD1TES', 'MD1TES:MD2SAW'}
