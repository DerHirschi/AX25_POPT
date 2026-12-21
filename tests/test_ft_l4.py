"""
File transfer over NET/ROM L4 circuits (DEV-FileTransfer S7): two real NetRomL4Session connected by a fake
engine. l4_send queues on the circuit (tx_in) like the real engine; pump() moves it in frames of PacLen to
the other session. Temp folders only.
"""
import os
import shutil
import tempfile
import unittest
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_netrom.l4_session import NetRomL4Session, _DummyPRP
from ax25.ax25_ft import ft_transport
from ax25.ax25_ft.ax25FileTransfer import FileTransport
from ft_loopback import ft_env
from test_ft_didadit import join_prep

DATA = bytes(range(256)) * 40          # 10240 bytes


class _Circuit:
    def __init__(self):
        self.state = 2
        self.tx_in = deque()
        self.txq = []
        self.unacked = 0
        self.numtx = 0


class _Engine:
    def __init__(self):
        self.peer = {}
        self.max_backlog = 0

    def l4_send(self, cir, data):
        cir.tx_in.append(bytes(data))
        self.max_backlog = max(self.max_backlog, ft_transport.l4_backlog(cir))
        return True

    def l4_disconnect(self, cir):
        pass


def _pair():
    eng = _Engine()
    entry = lambda c, add_new=True: mock.MagicMock(Encoding='UTF-8', Language=0, blocked=False,  # noqa: E731
                                                   sys_pw_autologin=False)
    user_db = SimpleNamespace(get_entry=entry)

    def core():
        popt = mock.MagicMock()
        popt.connection_manager = SimpleNamespace(l4_sessions={})
        popt.userDB = user_db
        popt.get_routing_engine = lambda: eng
        popt.get_gui = lambda: None
        return popt
    with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', mock.Mock())), \
            mock.patch.object(NetRomL4Session, '_init_prp', lambda s: _DummyPRP()):
        a = NetRomL4Session(core(), 'MD2RX', 'MD1TX')
        b = NetRomL4Session(core(), 'MD1TX', 'MD2RX', incoming=True)
    a.circuit, b.circuit = _Circuit(), _Circuit()
    eng.peer[id(a.circuit)] = b
    eng.peer[id(b.circuit)] = a
    return eng, a, b


def _move(eng, src, frame=236) -> bool:
    cir = src.circuit
    if not cir.tx_in:
        return False
    data = b''.join(cir.tx_in)
    cir.tx_in.clear()
    dst = eng.peer[id(cir)]
    for i in range(0, len(data), frame):
        dst.receive_netrom_data(data[i:i + frame])
    return True


def pump(eng, a, b, steps=3000) -> bool:
    idle = 0
    for _ in range(steps):
        a.cron()
        join_prep(a)
        b.cron()
        moved = _move(eng, a) | _move(eng, b)
        if moved:
            idle = 0
            continue
        if a.ft_obj is None and b.ft_obj is None and not a.ft_queue and not b.ft_queue:
            idle += 1
            if idle > 3:
                return True
    return False


class TestFtL4(unittest.TestCase):
    def setUp(self):
        self.base = tempfile.mkdtemp(prefix='ft_l4_')
        self.dl = os.path.join(self.base, 'dl')
        os.makedirs(self.dl)
        self.src = os.path.join(self.base, 'src.bin')
        with open(self.src, 'wb') as fh:
            fh.write(DATA)

    def tearDown(self):
        shutil.rmtree(self.base, ignore_errors=True)

    def send(self, proto):
        eng, a, b = _pair()
        with ft_env(self.dl):
            ft = FileTransport(filename=self.src, protocol=proto, connection=a, direction='TX')
            ft.ft_init()
            a.ft_queue.append(ft)
            self.assertTrue(pump(eng, a, b), proto)
        return eng, a, b

    def test_all_protocols(self):
        for proto, name in (('AutoBin', 'SRC.BIN'), ('Yapp', 'src.bin'), ('DIDADIT', 'src.bin')):
            eng, a, b = self.send(proto)
            with open(os.path.join(self.dl, name), 'rb') as fh:
                self.assertEqual(fh.read(), DATA, proto)
            os.remove(os.path.join(self.dl, name))
            b.cli.cli_exec.assert_not_called()                  # file data never reaches the CLI
            # the sender waits for the circuit: never the whole file queued at once (L4_MAX_TXQUEUE)
            self.assertLess(eng.max_backlog, len(DATA) // 2, proto)

    def test_backlog_counts_unsent_only(self):
        cir = _Circuit()
        cir.tx_in.append(b'x' * 10)
        cir.txq = [[b'a' * 5], [b'b' * 7], [b'c' * 3]]
        cir.unacked = 1                                         # first item sent, not acked
        self.assertEqual(ft_transport.l4_backlog(cir), 10 + 7 + 3)
        self.assertEqual(ft_transport.l4_backlog(None), 0)
        self.assertEqual(ft_transport.l4_backlog(SimpleNamespace(tx_in=deque())), 0)

    def test_session_buffer_includes_backlog(self):
        _eng, a, _b = _pair()
        self.assertTrue(a.is_tx_buff_empty)
        a.circuit.tx_in.append(b'12345')
        self.assertEqual(a.get_tx_buff_len, 5)
        self.assertFalse(a.is_tx_buff_empty)

    def test_disconnect_ends_transfer(self):
        eng, a, b = _pair()
        with ft_env(self.dl):
            ft = FileTransport(filename=self.src, protocol='Yapp', connection=a, direction='TX')
            ft.ft_init()
            a.ft_queue.append(ft)
            for _ in range(6):
                a.cron()
                b.cron()
                _move(eng, a)
                _move(eng, b)
            rx = b.ft_obj
            self.assertIsNotNone(rx)
            b.conn_cleanup()
        self.assertIsNone(b.ft_obj)
        self.assertTrue(rx.done)
        self.assertFalse([n for n in os.listdir(self.dl) if not n.endswith('.popt-part') and n != '.popt_ft'])

    def test_plain_text_still_reaches_cli(self):
        eng, a, b = _pair()
        a.send_data(b'Hallo Node\r', gui_echo=False)
        _move(eng, a)
        b.cli.cli_exec.assert_called_with(b'Hallo Node\r')


if __name__ == '__main__':
    unittest.main()
