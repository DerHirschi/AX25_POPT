"""
Mesh network simulator for tests (no hardware, no library, nothing on air).

Every simulated node has a FakeDriver (meshtastic_fake.py). What a node's link sends is put "on air" by the
simulator with a virtual clock: delivery after a delay, with loss, duplicates and reordering, and only if the
sender's airtime budget (duty cycle) and firmware queue allow it. Tests move the clock with advance(); due
packets are handed to the receivers' library callbacks in the test thread (like the library's reader thread).

    sim = MeshSim(seed=1, delay=(2.0, 20.0), loss=0.2)
    a = sim.add_node('!0000a001'); b = sim.add_node('!0000b002')
    ... port A sends ...; sim.advance(30.0) -> port B's link has the packet in its RX queue

Airtime is a rough LongFast estimate (about 1 kbit/s plus preamble), enough for budget tests.
"""
import random
import threading

from meshtastic_fake import FakeDriver, lib_packet

PORTNUM_NAMES = {1: 'TEXT_MESSAGE_APP', 256: 'PRIVATE_APP'}


def airtime(payload_len: int, bitrate: float = 1000.0, overhead: float = 0.3) -> float:
    """ Seconds on air of one packet (payload + ~32 bytes mesh header). """
    return overhead + (payload_len + 32) * 8 / bitrate


class SimNode:
    def __init__(self, sim, node_id: str, queue_max: int):
        self.sim = sim
        self.node_id = node_id
        self.driver = FakeDriver(my_id=node_id)
        self.driver.send_hook = self._on_send
        self.queue_max = queue_max
        self.air_log = []           # (virtual time, airtime) of own transmissions
        self.refused_duty = 0
        self.refused_queue = 0
        self.received = 0
        self.tx_finish = []         # virtual end times of queued/ongoing own transmissions

    def _on_send(self, iface, payload, portnum, dest, channel, hop_limit, want_ack):
        self.sim.on_air(self, bytes(payload), portnum, dest, channel, hop_limit)

    def airtime_used(self, now: float, window: float) -> float:
        return sum(t_air for t_sent, t_air in self.air_log if t_sent > now - window)


class MeshSim:
    def __init__(self, seed: int = 0, delay=(2.0, 20.0), loss: float = 0.0, duplicate: float = 0.0,
                 duty_cycle: float = 1.0, duty_window: float = 3600.0, queue_max: int = 16, bitrate: float = 1000.0):
        self.rnd = random.Random(seed)
        self.now = 0.0
        self.delay = delay
        self.loss = loss
        self.duplicate = duplicate
        self.duty_cycle = duty_cycle
        self.duty_window = duty_window
        self.queue_max = queue_max
        self.bitrate = bitrate
        self.nodes = {}
        self.pending = []           # [due, seq, sender, receiver, packet dict]
        self.lock = threading.Lock()
        self.stats = dict(sent=0, lost=0, delivered=0, duplicated=0, refused_duty=0, refused_queue=0)
        self._seq = 0

    def add_node(self, node_id: str) -> SimNode:
        node = SimNode(self, node_id, self.queue_max)
        self.nodes[node_id] = node
        return node

    # called from the link threads (FakeDriver.send)
    def on_air(self, sender: SimNode, payload: bytes, portnum: int, dest: str, channel: int, hop_limit: int):
        with self.lock:
            t_air = airtime(len(payload), self.bitrate)
            if sender.airtime_used(self.now, self.duty_window) + t_air > self.duty_cycle * self.duty_window:
                sender.refused_duty += 1
                self.stats['refused_duty'] += 1
                return
            # firmware TX queue: packets of this node still waiting for / using the channel
            in_queue = sum(1 for finish in sender.tx_finish if finish > self.now)
            if in_queue >= sender.queue_max:
                sender.refused_queue += 1
                self.stats['refused_queue'] += 1
                return
            sender.air_log.append((self.now, t_air))
            finish = max([self.now] + sender.tx_finish) + t_air
            sender.tx_finish = [f for f in sender.tx_finish if f > self.now] + [finish]
            self.stats['sent'] += 1
            for node in self.nodes.values():
                if node is sender or (dest != '^all' and dest != node.node_id):
                    continue
                copies = 2 if self.rnd.random() < self.duplicate else 1
                if copies == 2:
                    self.stats['duplicated'] += 1
                for _ in range(copies):
                    if self.rnd.random() < self.loss:
                        self.stats['lost'] += 1
                        continue
                    self._seq += 1
                    packet = lib_packet(payload, portnum=PORTNUM_NAMES.get(portnum, str(portnum)),
                                        from_id=sender.node_id, to_id=dest, channel=channel,
                                        hop_start=hop_limit, hop_limit=max(0, hop_limit - 1), packet_id=self._seq)
                    due = finish + self.rnd.uniform(*self.delay)
                    self.pending.append([due, self._seq, sender, node, packet])

    def inject_from(self, node_id: str, payload: bytes, portnum: int = 1, dest: str = '^all', channel: int = 0):
        """ A node outside PoPT (e.g. a phone app) sends a packet. """
        sender = self.nodes.get(node_id) or self.add_node(node_id)
        self.on_air(sender, payload, portnum, dest, channel, 3)

    def advance(self, seconds: float) -> int:
        """ Moves the virtual clock and delivers all packets due until then (sorted by due time). """
        with self.lock:
            self.now += seconds
            due = sorted((entry for entry in self.pending if entry[0] <= self.now), key=lambda e: (e[0], e[1]))
            self.pending = [entry for entry in self.pending if entry[0] > self.now]
        for _due, _seq, _sender, receiver, packet in due:
            receiver.received += 1
            self.stats['delivered'] += 1
            if receiver.driver.on_receive is not None and receiver.driver.current is not None:
                receiver.driver.inject(packet)
        return len(due)
