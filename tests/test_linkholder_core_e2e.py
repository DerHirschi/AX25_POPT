"""
KOORDINATION 27.12. (live report of an older version, 2.127.69; it works in .89): a guard for the link holder of an
AX.25 connection, core side - chan.linkholder (the window's / SET>CH setting) -> conn.link_holder_on / interval /
text -> exec_cron -> _app_cron -> _cron_cli -> _link_holder_cron -> tx_buf_rawData.
- switched on: the first text goes out at once (KOORDINATION>CORE-93 a), then after interval minutes of quiet;
- the own sending in between moves it (_link_holder_reset), so it never comes on top of a QSO;
- interval_min=0 keeps the interval set before (only the switch / the text change);
- silent on purpose while the connection is not ours to talk on: a link (digi/node), a file transfer, a BBS
  forward, an app binding / pipe, a node interlink, and while the C text is held (U-6): text there would land
  in the other side's data stream. Calls MD<n>xxx.
"""
import time
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l3.ax25Connection import AX25Conn
from classes.CLbuffers import ByteArrayBuffer
from core.ui_port import actions as A
from core.ui_port.clients import ClientRegistry


def conn(**kw):
    """ an AX25Conn without __init__: what the link holder path reads """
    c = object.__new__(AX25Conn)
    c.__dict__.update(dict(
        tx_buf_rawData=ByteArrayBuffer(), user_db_ent=SimpleNamespace(Encoding='CP437'),
        link_holder_on=False, link_holder_interval=30, link_holder_timer=time.time(), link_holder_text='\r',
        is_link=False, LINK_Connection=None, l3_link=None, ft_obj=None, bbs_connection=None, app_bind=None,
        cli=SimpleNamespace(cli_cron=lambda: None), _await_disco=False, _incoming_conn=True, ft_queue=[],
        _prp_remote=SimpleNamespace(tasker=lambda: None)))
    c.__dict__.update(kw)
    return c


class Base(unittest.TestCase):
    def setUp(self):
        self.now = [1000.0]
        p = mock.patch('ax25.ax25_l3.ax25Connection.time.time', side_effect=lambda: self.now[0])
        p.start()
        self.addCleanup(p.stop)
        self.c = conn()
        self.core = SimpleNamespace(get_all_connections=lambda: {1: self.c}, ui_clients=ClientRegistry(),
                                    ui_events=None)
        self.local = self.core.ui_clients.register('local', 'admin').id

    def setting(self, on=True, interval_min=0, text=None):
        A._chan_linkholder(self.core, self.local, ch_id=1, on=on, interval_min=interval_min, text=text)

    def tick(self, minutes=0.0):
        self.now[0] += minutes * 60
        self.c._app_cron()
        return bytes(self.c.tx_buf_rawData.buffer_read(1000))


class TestLinkHolder(Base):
    def test_text_after_the_interval_of_quiet(self):
        self.setting(on=True, interval_min=5, text='MD2OPS hält\n')
        self.assertEqual((self.c.link_holder_on, self.c.link_holder_interval), (True, 5))
        self.assertEqual(self.tick(), 'MD2OPS hält\r'.encode('cp437'))       # at once when switched on
        self.assertEqual(self.tick(4.9), b'')
        self.assertEqual(self.tick(0.2), 'MD2OPS hält\r'.encode('cp437'))    # 5 minutes of quiet
        self.assertEqual(self.tick(1), b'')

    def test_own_sending_moves_it(self):
        self.setting(on=True, interval_min=5, text='hold')
        self.tick()
        self.now[0] += 4 * 60
        self.c._link_holder_reset()                                         # send_data does it
        self.assertEqual(self.tick(4), b'')
        self.assertEqual(self.tick(1.1), b'hold')

    def test_interval_zero_keeps_the_interval(self):
        self.setting(on=True, interval_min=7, text='x')
        self.setting(on=False)
        self.setting(on=True)                                              # interval_min=0: unchanged
        self.assertEqual(self.c.link_holder_interval, 7)
        self.assertEqual(self.tick(), b'x')
        self.assertEqual(self.tick(6.9), b'')
        self.assertEqual(self.tick(0.2), b'x')

    def test_off_is_quiet(self):
        self.setting(on=True, interval_min=1, text='x')
        self.tick()
        self.setting(on=False)
        self.assertEqual(self.tick(10), b'')

    def test_silent_while_the_line_is_not_ours(self):
        for attr, value in (('ft_obj', SimpleNamespace(ft_crone=lambda: True)), ('l3_link', object()),
                            ('app_bind', object()), ('_ctext_hold_until', 10 ** 10),
                            ('bbs_connection', SimpleNamespace(connection_cron=lambda: None))):
            with self.subTest(attr):
                self.c = conn(**{attr: value})
                if attr == 'ft_obj':
                    self.c._ft_cron = lambda: True
                self.setting(on=True, interval_min=1, text='x')
                self.assertEqual(self.tick(5), b'')
        self.c = conn(is_link=True, LINK_Connection=conn(LINK_rx_buff=ByteArrayBuffer()),
                      LINK_rx_buff=ByteArrayBuffer())
        self.setting(on=True, interval_min=1, text='x')
        self.assertEqual(self.tick(5), b'')                                 # a digi link: the user's own line


if __name__ == '__main__':
    unittest.main()
