"""
Interface between the emulator session and the PoPT core (spec §1, §7).

The session calls these methods from the port thread only. The real implementation (core_adapter.py,
step T4) maps them onto connection_manager / AX25Conn / the radio port; tests use a fake.
Events in the other direction (link status, received data, incoming connects, monitor frames) are
delivered by the adapter through the session methods on_link_event(), on_rx_data(),
incoming_connect() and on_monitor().
"""


class LinkInfo:
    """ Snapshot of one channel's AX.25 link for the 'L' command (spec §8.5). """
    __slots__ = ('state', 'to_send', 'unacked', 'tries')

    def __init__(self, state=0, to_send=0, unacked=0, tries=0):
        self.state = int(state)         # TF link state 0..15 (0 = disconnected)
        self.to_send = int(to_send)     # frames not yet sent
        self.unacked = int(unacked)     # frames sent, not acknowledged
        self.tries = int(tries)         # tries of the current action


class CoreAdapter:
    """ Base class: does nothing, every link is disconnected. """

    def connect(self, channel: int, own_call: str, dest: str, digis: list, params: dict) -> str:
        """
        Start (or re-route) the link of a channel. params: n2, maxframe, irtt (10 ms), t2, t3.
        Returns '' on success, otherwise an error text for the client.
        """
        return 'TNC BUSY - LINE IGNORED'

    def disconnect(self, channel: int):
        """ Start disconnect; a second call while disconnecting disconnects at once. """

    def send(self, channel: int, data: bytes) -> bool:
        """ Queue data on a connected channel. False = buffer full. """
        return False

    def send_ui(self, own_call: str, dest: str, digis: list, data: bytes) -> bool:
        """ UI frame on the radio port. False = refused/buffer full. """
        return False

    def set_link_params(self, channel: int, params: dict):
        """ Apply N/O/F/T2/T3 to a running link (keys as in connect()). """

    def link_info(self, channel: int) -> LinkInfo:
        return LinkInfo()

    def reset(self):
        """ Cold start (QRES): drop all links of this emulator. """
