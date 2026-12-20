"""
Fake of the meshtastic library for tests (the library is optional and never installed for tests).

FakeDriver has the methods of ax25.ax25_ports.mesh.link.LibDriver. Packets are plain dicts in the format the
library hands to pubsub listeners ('decoded': {'portnum': 'PRIVATE_APP', 'payload': b'..'}, 'fromId', ...).
All node ids are invented ('!0000abcd' style).
"""
import threading
import time

MY_ID = '!0000a001'
PEER_ID = '!0000b002'


class FakeInterface:
    def __init__(self, target, my_id):
        self.target = dict(target)
        self.my_id = my_id
        self.sent = []
        self.closed = False
        self.broken = False         # sendData raises


class FakeDriver:
    def __init__(self, fail_times=0, my_id=MY_ID, send_delay=0.0, open_delay=0.0):
        self.fail_times = fail_times
        self.my_id = my_id
        self.send_delay = send_delay
        self.open_delay = open_delay
        self.opened = []
        self.open_calls = 0
        self.on_receive = None
        self.on_lost = None
        self.subscribed = 0
        self.unsubscribed = 0
        self.lock = threading.Lock()
        self.sent = []              # (iface, payload, portnum, dest, channel, hop_limit, want_ack, time)
        self.send_hook = None       # callable(iface, payload, portnum, dest, channel, hop_limit, want_ack)
        self.node_names = {}        # node id -> long name (device node DB)

    # LibDriver API -------------------------------------------------
    def open(self, target, timeout):
        with self.lock:
            self.open_calls += 1
            fail = self.fail_times > 0
            if fail:
                self.fail_times -= 1
        if self.open_delay:
            time.sleep(self.open_delay)
        if fail:
            raise ConnectionRefusedError('fake: refused')
        iface = FakeInterface(target, self.my_id)
        self.opened.append(iface)
        return iface

    def close(self, iface):
        iface.closed = True

    def subscribe(self, on_receive, on_lost):
        self.on_receive, self.on_lost = on_receive, on_lost
        self.subscribed += 1

    def unsubscribe(self):
        self.unsubscribed += 1

    def my_node_id(self, iface):
        return iface.my_id

    def node_name(self, iface, node_id):
        return self.node_names.get(node_id, '')

    def send(self, iface, payload, portnum, dest, channel, hop_limit, want_ack):
        if self.send_delay:
            time.sleep(self.send_delay)
        if iface.broken:
            raise BrokenPipeError('fake: broken')
        entry = (iface, bytes(payload), portnum, dest, channel, hop_limit, want_ack, time.monotonic())
        iface.sent.append(entry)
        with self.lock:
            self.sent.append(entry)
        if self.send_hook is not None:
            self.send_hook(iface, payload, portnum, dest, channel, hop_limit, want_ack)

    # test helpers --------------------------------------------------
    @property
    def current(self):
        return self.opened[-1] if self.opened else None

    def inject(self, packet, iface=None):
        """ The library's reader thread delivers a packet. """
        self.on_receive(packet=packet, interface=iface if iface is not None else self.current)

    def lose(self, iface=None):
        """ The library reports a lost connection. """
        self.on_lost(interface=iface if iface is not None else self.current)


def lib_packet(payload, portnum='PRIVATE_APP', from_id=PEER_ID, to_id='^all', channel=0, hop_start=3,
               hop_limit=2, packet_id=1):
    """ A packet dict like the library builds it for pubsub. """
    packet = {
        'from': int(from_id[1:], 16),
        'fromId': from_id,
        'to': 0xFFFFFFFF if to_id == '^all' else int(to_id[1:], 16),
        'toId': to_id,
        'channel': channel,
        'id': packet_id,
        'hopStart': hop_start,
        'hopLimit': hop_limit,
        'rxSnr': 6.25,
        'rxRssi': -90,
        'decoded': {'portnum': portnum, 'payload': payload},
    }
    if portnum == 'TEXT_MESSAGE_APP' and isinstance(payload, bytes):
        packet['decoded']['text'] = payload.decode('utf-8', 'replace')
    return packet


def wait_for(predicate, timeout=3.0, step=0.005):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if predicate():
            return True
        time.sleep(step)
    return bool(predicate())
