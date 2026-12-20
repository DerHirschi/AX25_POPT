"""DEV-Meshtastic M5: text bridge mesh <-> console / converse (fake send, real Tk-free converse engine)."""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock

from ax25.ax25_ports.mesh.config import normalize_mesh_cfg, PORTNUM_TEXT
from ax25.ax25_ports.mesh.link import MeshPacket
from ax25.ax25_ports.mesh.text_bridge import (
    TextBridge, RateLimiter, MeshChatLog, looks_like_call, clean_text, CHUNK, SERVICE,
)
from converse.engine import ConverseEngine
from meshtastic_fake import lib_packet, wait_for, MY_ID, PEER_ID
from test_meshtastic_port import PortCase

PHONE = '!0000c003'
CALL = 'MD2ABC'


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


class FakeUserDB:
    def __init__(self, calls):
        self.calls = set(calls)

    def get_entry(self, call, add_new=True):
        assert add_new is False
        return object() if call in self.calls or call.split('-')[0] in self.calls else None


def text_pkt(text, node=PHONE, direct=False):
    return MeshPacket(PORTNUM_TEXT, text.encode('utf-8'), node, MY_ID if direct else '^all', broadcast=not direct)


class TestHelpers(unittest.TestCase):
    def test_looks_like_call(self):
        for call in ('MD1ABC', 'md2xy-7', 'MD1AAA', 'MD1AB', 'MD3XYZ-15'):
            self.assertTrue(looks_like_call(call), call)
        for text in ('Hallo', 'Node 1', '', 'MD1ABC-16', '12345', 'ABCDEF'):
            self.assertFalse(looks_like_call(text), text)

    def test_clean_text(self):
        self.assertEqual(clean_text(b'  Hallo\x00\x07Welt\r\n'), 'Hallo  Welt')
        self.assertEqual(clean_text(b'\xff\xfeok'), 'ok')
        self.assertEqual(len(clean_text(b'a' * 2000).encode()), 500)

    def test_rate_limiter(self):
        clock = Clock()
        rl = RateLimiter(per_key=2, total=3, window=60, clock=clock)
        self.assertEqual([rl.allow('a'), rl.allow('a'), rl.allow('a')], ['', '', 'sender'])
        self.assertEqual([rl.allow('b'), rl.allow('c')], ['', 'total'])
        clock.now += 61
        self.assertEqual(rl.allow('a'), '')

    def test_chat_log_bounded_listeners(self):
        log = MeshChatLog(maxlen=3)
        seen = []
        log.add_listener(seen.append)
        log.add_listener(lambda e: 1 / 0)          # a broken listener does not stop the others
        with self.assertLogs('PoPT', level='ERROR'):
            for i in range(5):
                log.add(1, 'rx', PHONE, CALL, f't{i}', False)
        self.assertEqual([e['text'] for e in log.lines()], ['t2', 't3', 't4'])
        self.assertEqual(len(seen), 5)
        log.remove_listener(seen.append)
        log.add(2, 'rx', PHONE, CALL, 'x', False)
        self.assertEqual(len(seen), 5)
        self.assertEqual(len(log.lines(port_id=2)), 1)


class BridgeCase(unittest.TestCase):
    def make(self, **cfg_kw):
        cfg = normalize_mesh_cfg(dict(dict(bridge_console=True, bridge_converse=True,
                                           bridge_nodes={PHONE: CALL}), **cfg_kw))
        self.clock = Clock()
        self.sent = []
        self.security = MagicMock()
        self.blocked = {}
        self.learned = {}
        self.engine = ConverseEngine(hostname='MD1MSH', clock=lambda: self.clock.now)
        self.converse = SimpleNamespace(engine=self.engine)
        self.log = MeshChatLog()
        self.bridge = TextBridge(
            5, cfg, lambda payload, dest: self.sent.append((bytes(payload), dest)) or True,
            user_db=FakeUserDB([CALL, 'MD3XYZ', 'MD4LRN']), converse_getter=lambda: self.converse,
            security_getter=lambda: self.security, block_getter=lambda: self.blocked,
            node_call_getter=lambda node: self.learned.get(node, ''), chat_log=self.log, clock=self.clock)
        return self.bridge

    def local_user(self, call='MD5LOC', channel=0):
        out = bytearray()
        handle = object()
        self.assertTrue(self.engine.login(handle, call, out.extend, channel=channel))
        out.clear()
        return handle, out

    def reports(self, kind):
        return [c for c in self.security.report.call_args_list if c.args[:3] == (SERVICE, '', kind)]


class TestIdentityAndRights(BridgeCase):
    def test_manual_table_and_console(self):
        bridge = self.make()
        bridge.on_text(text_pkt('Hallo Mesh'))
        lines = self.log.lines()
        self.assertEqual([(e['call'], e['text'], e['direct'], e['dir']) for e in lines],
                         [(CALL, 'Hallo Mesh', False, 'rx')])

    def test_unknown_sender_refused_and_reported(self):
        bridge = self.make(bridge_nodes={})
        bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(len(self.reports('not_allowed')), 1)
        self.assertEqual(bridge.stats['rx_refused'], 1)

    def test_call_not_in_userdb(self):
        bridge = self.make(bridge_nodes={PHONE: 'MD9NOT'})
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])

    def test_blocked_call(self):
        bridge = self.make()
        self.blocked[CALL] = 1
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])

    def test_learned_and_long_name(self):
        bridge = self.make(bridge_nodes={}, bridge_trust_names=True)
        self.learned['!0000e005'] = 'MD4LRN'
        bridge.on_text(text_pkt('a', node='!0000e005'))
        bridge.on_text(text_pkt('b', node='!0000f006'), long_name='MD3XYZ Portabel')
        bridge.on_text(text_pkt('c', node='!0000f007'), long_name='Hans im Garten')
        self.assertEqual([e['call'] for e in self.log.lines()], ['MD4LRN', 'MD3XYZ'])

    def test_names_not_trusted_by_default(self):
        """ R18 S5: a free-text name is no callsign unless bridge_trust_names is on. """
        bridge = self.make(bridge_nodes={})
        bridge.on_text(text_pkt('b', node='!0000f006'), long_name='MD3XYZ Portabel')
        self.assertEqual(self.log.lines(), [])
        self.assertEqual(bridge.stats['rx_refused'], 1)

    def test_converse_only_with_manual_table(self):
        """ R18 S5: a learned or named sender reaches the console (trusted names), never the converse. """
        bridge = self.make(bridge_nodes={}, bridge_trust_names=True)
        self.learned['!0000e005'] = 'MD4LRN'
        bridge.on_text(text_pkt('a', node='!0000e005', direct=True))
        bridge.on_text(text_pkt('b', node='!0000f006', direct=True), long_name='MD3XYZ')
        self.assertEqual(self.engine.user_count(), 0)
        self.assertEqual(bridge.stats['converse_refused'], 2)
        self.assertEqual(len(self.log.lines()), 2)

    def test_not_allowed_reported_once_per_window(self):
        """ R18 S7: a chatty stranger on a public channel gives one event per window, not one per line. """
        bridge = self.make(bridge_nodes={}, bridge_rate_window=60)
        for _ in range(5):
            bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(len(self.reports('not_allowed')), 1)
        self.clock.now += 61
        bridge.on_text(text_pkt('spam', node='!0000dead'))
        self.assertEqual(len(self.reports('not_allowed')), 2)

    def test_security_byte_counter(self):
        bridge = self.make()
        bridge.on_text(text_pkt('Hallo'))
        bridge.send_text('73')
        calls = [c.kwargs for c in self.security.count.call_args_list]
        self.assertEqual(calls, [dict(rx=5, tx=0, port_id=5), dict(rx=0, tx=2, port_id=5)])

    def test_rate_limit_per_sender(self):
        bridge = self.make(bridge_rate_lines=2, bridge_rate_window=60)
        for i in range(4):
            bridge.on_text(text_pkt(f'l{i}'))
        self.assertEqual(len(self.log.lines()), 2)
        self.assertEqual(len(self.reports('rate_limit')), 2)
        self.clock.now += 61
        bridge.on_text(text_pkt('again'))
        self.assertEqual(len(self.log.lines()), 3)

    def test_console_off(self):
        bridge = self.make(bridge_console=False)
        bridge.on_text(text_pkt('x'))
        self.assertEqual(self.log.lines(), [])


class TestConverse(BridgeCase):
    def test_direct_message_joins_and_reaches_channel(self):
        bridge = self.make()
        _local, out = self.local_user()
        bridge.on_text(text_pkt('Hallo Converse', direct=True))
        self.assertEqual(bridge.converse_users(), [dict(call=CALL, node=PHONE)])
        self.assertIn('Hallo Converse', out.decode())
        self.assertIn(CALL.lower(), out.decode().lower())

    def test_broadcast_never_to_converse(self):
        bridge = self.make()
        _local, out = self.local_user()
        bridge.on_text(text_pkt('nur Konsole'))
        self.assertEqual(bridge.converse_users(), [])
        self.assertNotIn('nur Konsole', out.decode())

    def test_converse_lines_go_back_as_direct_message(self):
        bridge = self.make()
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        self.engine.on_line(local, 'Antwort aus Converse'.encode())
        self.assertTrue(self.sent)
        self.assertTrue(all(dest == PHONE for _payload, dest in self.sent))
        self.assertIn('Antwort aus Converse', b' '.join(p for p, _d in self.sent).decode())

    def test_long_converse_line_is_split(self):
        bridge = self.make(bridge_total_lines=100)
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        self.engine.on_line(local, ('wort ' * 70).encode())
        self.assertGreater(len(self.sent), 1)
        self.assertTrue(all(len(payload) <= CHUNK for payload, _dest in self.sent))

    def test_tx_limit(self):
        bridge = self.make(bridge_total_lines=3)
        local, _out = self.local_user()
        bridge.on_text(text_pkt('hi', direct=True))
        for i in range(10):
            self.engine.on_line(local, f'line {i}'.encode())
        self.assertLessEqual(len(self.sent), 3)
        self.assertGreater(bridge.stats['tx_limited'], 0)

    def test_commands_allowlist_and_quit(self):
        bridge = self.make()
        bridge.on_text(text_pkt('hi', direct=True))
        self.sent.clear()
        bridge.on_text(text_pkt('/topic secret', direct=True))
        self.assertIn(b'not available', self.sent[-1][0])
        bridge.on_text(text_pkt('/quit', direct=True))
        self.assertEqual(bridge.converse_users(), [])
        self.assertFalse(self.engine.is_logged_in(object()))
        self.assertEqual(self.engine.user_count(), 0)

    def test_idle_logout_and_shutdown(self):
        bridge = self.make(bridge_idle_logout=60)
        bridge.on_text(text_pkt('hi', direct=True))
        self.bridge.cfg['bridge_nodes']['!0000f006'] = 'MD3XYZ'
        bridge.on_text(text_pkt('ho', node='!0000f006', direct=True))
        self.assertEqual(self.engine.user_count(), 2)
        self.clock.now += 30
        bridge.on_text(text_pkt('still here', direct=True))
        self.clock.now += 40
        bridge.tick()
        self.assertEqual([u['call'] for u in bridge.converse_users()], [CALL])
        bridge.shutdown()
        self.assertEqual(self.engine.user_count(), 0)

    def test_converse_off(self):
        bridge = self.make(bridge_converse=False)
        bridge.on_text(text_pkt('hi', direct=True))
        self.assertEqual(self.engine.user_count(), 0)
        self.assertEqual(len(self.log.lines()), 1)

    def test_sysop_send_text(self):
        bridge = self.make()
        self.assertTrue(bridge.send_text('CQ vom Sysop'))
        self.assertEqual(self.sent, [(b'CQ vom Sysop', '^all')])
        self.assertEqual(self.log.lines()[-1]['dir'], 'tx')
        self.assertFalse(bridge.send_text('   '))


class TestPortWithBridge(PortCase):
    def test_port_console_and_send(self):
        from ax25.ax25_ports.mesh.text_bridge import get_chat_log
        port = self.connected_port(dict(bridge_console=True, bridge_nodes={PEER_ID: CALL}))
        self.handler.userDB = FakeUserDB([CALL])
        port.bridge._user_db = self.handler.userDB
        seen = []
        get_chat_log().add_listener(seen.append)
        self.addCleanup(get_chat_log().remove_listener, seen.append)
        self.driver.inject(lib_packet('Hallo Station'.encode(), portnum='TEXT_MESSAGE_APP', to_id=MY_ID))
        self.run_rx()
        self.assertEqual([(e['port_id'], e['call'], e['text'], e['direct']) for e in seen],
                         [(port.port_id, CALL, 'Hallo Station', True)])
        self.assertTrue(port.mesh_send_text('73'))
        self.assertTrue(wait_for(lambda: self.driver.sent))
        self.assertEqual(self.driver.sent[0][1:4], (b'73', PORTNUM_TEXT, '^all'))
        self.assertEqual(port.mesh_status()['bridge_to_console'], 1)

    def test_bridge_off_by_default(self):
        port = self.connected_port()
        self.assertIsNone(port.bridge)
        self.assertFalse(port.mesh_send_text('x'))

    def test_sender_long_name_from_device(self):
        port = self.connected_port(dict(bridge_console=True, bridge_trust_names=True))
        port.bridge._user_db = FakeUserDB(['MD3XYZ'])
        self.driver.node_names[PEER_ID] = 'MD3XYZ mobil'
        seen = []
        port.bridge.chat_log = MeshChatLog()
        port.bridge.chat_log.add_listener(seen.append)
        self.driver.inject(lib_packet('moin'.encode(), portnum='TEXT_MESSAGE_APP'))
        self.run_rx()
        self.assertEqual([e['call'] for e in seen], ['MD3XYZ'])

    def test_close_logs_out_converse_users(self):
        port = self.connected_port(dict(bridge_converse=True, bridge_nodes={PEER_ID: CALL}))
        engine = ConverseEngine(hostname='MD1MSH')
        port.bridge._user_db = FakeUserDB([CALL])
        port.bridge._converse_getter = lambda: SimpleNamespace(engine=engine)
        self.driver.inject(lib_packet('hi'.encode(), portnum='TEXT_MESSAGE_APP', to_id=MY_ID))
        self.run_rx()
        self.assertEqual(engine.user_count(), 1)
        port.close_device()
        self.assertEqual(engine.user_count(), 0)


if __name__ == '__main__':
    unittest.main()
