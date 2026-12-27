"""
Testwache R72: counter-case to SECURITY>KOORDINATION-540 SOLL 7 (DEV-Web 418409127): cmd/notify is taken only
with commands AND entities.notify exactly True. With the group notify off (or not exactly True) nothing reaches
the monitor, while cmd/rule still fires.
"""
import cli  # noqa: F401
import unittest

from tests.test_tw_mqtt_service import Base, P


class NotifyGroupOff(Base):
    commands = True
    VALUE = False

    def setUp(self):
        super().setUp()
        self.cfg['entities'] = dict(self.cfg['entities'], notify=self.VALUE)

    def test_notify_dropped_rule_fires(self):
        self.svc.start()
        self.turns()
        a = self.adapters[-1]
        a.inbox += [(f'{P}/cmd/notify', b'hallo', False), (f'{P}/cmd/rule/door_open', b'x', False)]
        self.turns(2)
        self.assertEqual(self.notes, [])
        self.assertEqual(self.fired, [('mqtt', f'{P}/cmd/rule/door_open')])


class NotifyGroupTruthy(NotifyGroupOff):
    VALUE = 1


del Base

if __name__ == '__main__':
    unittest.main()
