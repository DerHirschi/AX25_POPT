"""
S1 U6 (CORE>PRP-2/-3): PRP never calls the GUI directly. A handshake state change publishes
UI event 'prp' kind='init' uid=<str> on the core's bus (core/ui_port); the Tk adapter calls init_popt_remote(uid).
"""
import unittest
from unittest import mock
from unittest.mock import MagicMock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port.events import KINDS, UiEvents
from prp.prp_remote import PRPremote


class _Bus:
    def __init__(self):
        self.events = []

    def publish(self, kind, /, **fields):              # same signature as core/ui_port UiEvents.publish
        self.events.append((kind, fields))
        return 1


def _handler(bus=None, **kw):
    ph = MagicMock(**kw)
    if bus is None:
        del ph.ui_events                               # no bus (tests, headless without core)
    else:
        ph.ui_events = bus
    return ph


def _prp(port_handler):
    cfg = {'uid': 'MD1UEA:MD2UEB', 'remote_uid': 'MD2UEB:MD1UEA', 'to_call_str': 'MD2UEB',
           'own_call_str': 'MD1UEA', 'conn_typ': 'ax25_l3'}
    return PRPremote(port_handler, cfg, MagicMock())


class TestPrpUiEvents(unittest.TestCase):

    def test_kind_in_catalogue(self):
        self.assertIn('prp', KINDS)
        self.assertEqual(tuple(KINDS['prp'][:2]), ('kind', 'uid'))

    def test_handshake_done_publishes_init(self):
        bus = _Bus()
        p = _prp(_handler(bus))
        with mock.patch.object(p, 'auto_login'):
            p.prp_handshake._finish_handshake()
        self.assertEqual(bus.events, [('prp', {'kind': 'init', 'uid': 'MD1UEA:MD2UEB'})])
        kind, fields = bus.events[0]
        self.assertTrue(all(isinstance(v, str) for v in fields.values()))     # only plain data

    def test_initiate_publishes_init(self):
        """ the own handshake request (GUI button / CLI) also tells the user interface """
        bus = _Bus()
        p = _prp(_handler(bus))
        with mock.patch.object(p, 'prp_tx', return_value=True):
            p.prp_handshake.initiate()
        self.assertIn(('prp', {'kind': 'init', 'uid': 'MD1UEA:MD2UEB'}), bus.events)

    def test_real_bus_takes_the_event(self):
        """ with the core's own bus: field 'kind' next to the event kind (PRP>CORE-3, c169dd74) """
        bus = UiEvents()
        p = _prp(_handler(bus))
        with mock.patch.object(p, 'auto_login'):
            p.prp_handshake._finish_handshake()
        self.assertEqual(bus.published, 1)

    def test_no_bus_no_error(self):
        p = _prp(_handler())
        self.assertIsNone(p.ui_events)
        with mock.patch.object(p, 'auto_login'):
            p.prp_handshake._finish_handshake()

    def test_no_gui_property_left(self):
        self.assertFalse(hasattr(PRPremote, 'gui'))
        p = _prp(_handler(_Bus(), **{'get_gui.side_effect': AssertionError('GUI called')}))
        with mock.patch.object(p, 'auto_login'):
            p.prp_handshake._finish_handshake()


if __name__ == '__main__':
    unittest.main()
