"""
R72 PRIO 107, K10 of DEV-Direwolf (MQTT ON at most every 5 s a pin, else 'busy'): a refused switch command changes
nothing Home Assistant sees - the gpio_out switch is not optimistic (it keeps its state_topic), the state topic of
the pin is not published again with ON, the refusal goes to Security as mqtt_flood (commands._take_gpio_results:
'busy' is too fast / no answer, counted like the rate limit) with the audit line result busy, and the next ON after
the gap works. No paho, no socket, a stand-in gate.
"""
import json

from mqtt_client import ha_discovery as H
from tests.test_mqtt_commands_r72 import CmdAdapter, CmdMqtt
from tests import test_mqtt_gpio_r72 as GT
from tests.test_mqtt_gpio_r72 import PREFIX, cfg, snap
from tests.test_mqtt_service_r72 import Fresh

SWITCH = 'homeassistant/switch/popt_md1abc/gpio_out_pin17/config'
STATE = PREFIX + '/gpio_out/pin17'


class BusyKeepsTheState(Fresh):
    make = GT.TestService.make

    def test_busy_publishes_no_on_and_reaches_security(self):
        fake = CmdMqtt()
        svc = self.make(fake)
        self.gate.answers[17] = (False, 'busy')
        svc.run_once()
        svc._gpio.run_once()
        for _ in range(2):
            self.clock.t += 2.5
            svc.run_once()
        CmdAdapter.inbox.append((PREFIX + '/cmd/gpio_out/17', b'ON', False))
        svc.run_once()
        svc._gpio.run_once()
        for _ in range(2):
            self.clock.t += 2.5
            svc.run_once()
        states = [c[2] for c in fake.calls('publish') if c[1] == STATE]
        self.assertEqual(states, ['OFF'], 'no ON after a refused command')
        self.clock.t += 61
        svc.run_once()
        reports = [c[3:] for c in self.sec.calls if c[0] == 'report']
        self.assertEqual(reports, [('mqtt_flood', {'dropped': 1, 'limit': 120})])
        self.assertEqual(self.audits[-1][2], {'pin': 17, 'value': 1, 'result': 'busy'})
        self.gate.answers[17] = (True, 'ok')
        self.clock.t += 5
        CmdAdapter.inbox.append((PREFIX + '/cmd/gpio_out/17', b'ON', False))
        svc.run_once()
        svc._gpio.run_once()
        for _ in range(2):
            self.clock.t += 2.5
            svc.run_once()
        self.assertEqual([c[2] for c in fake.calls('publish') if c[1] == STATE], ['OFF', 'ON'])

    def test_switch_is_not_optimistic(self):
        self.make(CmdMqtt())
        conf = json.loads(H.configs(snap(self.gate), cfg(), 'MD1ABC', '')[SWITCH])
        self.assertEqual(conf['state_topic'], STATE)
        self.assertNotIn('optimistic', conf)
        self.assertEqual(conf['command_topic'], PREFIX + '/cmd/gpio_out/17')

