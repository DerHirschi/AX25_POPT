""" Tk free model of the mesh chat console (window 'mesh_chat', CLI MESH). """
import threading
import unittest
from types import SimpleNamespace

from ax25.ax25_ports.mesh import chat_model as cm
from ax25.ax25_ports.mesh.config import BROADCAST_ID, normalize_mesh_cfg
from ax25.ax25_ports.mesh.text_bridge import MeshChatLog, TextBridge

PHONE = '!0000c003'
CALL = 'MD2ABC'


class FakePort:
    is_mesh_port = True
    backend_name = 'Meshtastic'
    text_chunk = 10

    def __init__(self, port_id, connected=True, bridge=True, log=None):
        self.port_id = port_id
        self.portname = f'Mesh{port_id}'
        self.mesh_cfg = normalize_mesh_cfg(dict(bridge_console=True, bridge_nodes={PHONE: CALL},
                                                bridge_total_lines=2))
        self.link = SimpleNamespace(is_connected=connected)
        self.sent = []
        self.bridge = TextBridge(port_id, self.mesh_cfg, lambda payload, dest: self.sent.append((payload, dest)) or True,
                                 chat_log=log, chunk=self.text_chunk) if bridge else None

    def mesh_send_text(self, text, dest=BROADCAST_ID):
        return self.bridge.send_text(text, dest)


class Handler:
    def __init__(self, ports):
        self.ports = ports

    def get_all_ports(self):
        return dict(self.ports)


class ChatModelCase(unittest.TestCase):
    def setUp(self):
        self.log = MeshChatLog()
        self.port = FakePort(3, log=self.log)
        other = SimpleNamespace(is_mesh_port=False)
        self.handler = Handler({3: self.port, 1: other, 4: FakePort(4, connected=False, bridge=False)})
        self.model = cm.MeshChatModel(self.handler, chat_log=self.log, clock=lambda: 0.0)

    def test_only_mesh_ports_listed(self):
        self.assertEqual(self.model.ports(), [(3, 'Mesh3', True, True), (4, 'Mesh4', False, False)])

    def test_history_and_new_entries_from_another_thread(self):
        self.log.add(3, 'rx', PHONE, CALL, 'alt', False)
        self.assertEqual([e['text'] for e in self.model.attach()], ['alt'])
        worker = threading.Thread(target=lambda: [self.log.add(3, 'rx', PHONE, CALL, f't{n}', n % 2 == 0)
                                                  for n in range(5)])
        worker.start()
        worker.join()
        self.assertEqual([e['text'] for e in self.model.take_new()], ['t0', 't1', 't2', 't3', 't4'])
        self.assertEqual(self.model.take_new(), [])

    def test_filter_port_and_direct(self):
        self.model.attach()
        self.log.add(3, 'rx', PHONE, CALL, 'kanal', False)
        self.log.add(3, 'rx', PHONE, CALL, 'direkt', True)
        self.log.add(4, 'rx', PHONE, CALL, 'anderer port', False)
        self.model.port_id, self.model.direct_only = 3, True
        self.assertEqual([e['text'] for e in self.model.take_new()], ['direkt'])
        self.assertEqual([e['text'] for e in self.model.history()], ['direkt'])

    def test_detach_removes_listener_and_inbox_is_bounded(self):
        self.model.attach()
        for n in range(cm.INBOX_MAX + 50):
            self.log.add(3, 'rx', PHONE, CALL, str(n), False)
        self.assertEqual(len(self.model.take_new()), cm.INBOX_MAX)
        self.model.detach()
        self.log.add(3, 'rx', PHONE, CALL, 'nach dem Schliessen', False)
        self.assertEqual(self.model.take_new(), [])
        self.assertEqual(self.log._listeners, [])

    def test_format(self):
        self.model.port_id = 3
        rx = dict(time=0, port_id=3, dir='rx', node=PHONE, call=CALL, text='Moin', direct=False)
        dm = dict(rx, direct=True)
        tx = dict(time=0, port_id=3, dir='tx', node=PHONE, call='', text='73', direct=True)
        bc = dict(tx, node=BROADCAST_ID, direct=False)
        self.assertEqual(self.model.format_entry(rx)[1:], (CALL, ':', 'Moin', 'rx'))
        self.assertEqual(self.model.format_entry(dm)[1:], (CALL, '*', 'Moin', 'direct'))
        self.assertEqual(self.model.format_entry(tx, 'MD1MSH')[1:], ('MD1MSH', f'> {CALL}', '73', 'tx'))
        self.assertEqual(self.model.format_entry(bc, 'MD1MSH')[1:], ('MD1MSH', '>', '73', 'tx'))
        self.assertTrue(self.model.format_line(rx).endswith(f'{CALL} : Moin'))
        self.model.port_id = None
        self.assertIn('P3 ', self.model.format_line(rx))

    def test_send_results(self):
        self.assertEqual(self.model.send(3, '  '), cm.SEND_EMPTY)
        self.assertEqual(self.model.send(9, 'x'), cm.SEND_NO_PORT)
        self.assertEqual(self.model.send(4, 'x'), cm.SEND_BRIDGE_OFF)
        self.port.link.is_connected = False
        self.assertEqual(self.model.send(3, 'x'), cm.SEND_OFFLINE)
        self.port.link.is_connected = True
        self.assertEqual(self.model.send(3, 'x', 'MD9NIX'), cm.SEND_UNKNOWN_DEST)
        self.assertEqual(self.model.send(3, 'hallo', 'md2abc'), cm.SEND_OK)
        self.assertEqual(self.port.sent[-1], (b'hallo', PHONE))
        self.assertEqual(self.model.send(3, 'kanal'), cm.SEND_OK)
        self.assertEqual(self.port.sent[-1], (b'kanal', BROADCAST_ID))
        self.assertEqual(self.model.send(3, 'zu viel'), cm.SEND_LIMIT)

    def test_dest_calls_and_chunk_info(self):
        self.assertEqual(self.model.dest_calls(3), [CALL])
        self.assertEqual(self.model.chunk_info(3, 'ä' * 6), (12, 2, 10))
        self.assertEqual(self.model.chunk_info(3, ''), (0, 0, 10))

    def test_broken_handler(self):
        class Broken:
            def get_all_ports(self):
                raise RuntimeError('x')
        self.assertEqual(cm.MeshChatModel(Broken(), chat_log=self.log).ports(), [])


if __name__ == '__main__':
    unittest.main()
