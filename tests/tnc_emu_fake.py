"""Test helpers for the TNC2 emulator: fake core adapter and a hostmode client."""
from ax25.ax25_ports.tnc_emu.adapter import CoreAdapter, LinkInfo
from ax25.ax25_ports.tnc_emu.hostmode import HostReader, build_block
from ax25.ax25_ports.tnc_emu.session import TncSession, MODE_HOST

FIXED_TS = 1750000000.0         # fixed clock for time stamps


class FakeAdapter(CoreAdapter):
    def __init__(self):
        self.calls = []
        self.sent = []
        self.ui = []
        self.params = []
        self.links = {}
        self.refuse_connect = ''
        self.buffer_full = False
        self.resets = 0

    def connect(self, channel, own_call, dest, digis, params):
        self.calls.append(('connect', channel, own_call, dest, list(digis), dict(params)))
        if not self.refuse_connect:
            self.links[channel] = LinkInfo(state=1, tries=1)
        return self.refuse_connect

    def disconnect(self, channel):
        self.calls.append(('disconnect', channel))

    def send(self, channel, data):
        if self.buffer_full:
            return False
        self.sent.append((channel, bytes(data)))
        return True

    def send_ui(self, own_call, dest, digis, data):
        if self.buffer_full:
            return False
        self.ui.append((own_call, dest, list(digis), bytes(data)))
        return True

    def set_link_params(self, channel, params):
        self.params.append((channel, dict(params)))

    def link_info(self, channel):
        return self.links.get(channel, LinkInfo())

    def reset(self):
        self.resets += 1
        self.links.clear()


class HostClient:
    """ Drives a session in hostmode and decodes the answers. """

    def __init__(self, cfg=None, adapter=None, **kwargs):
        cfg = dict(cfg or {})
        cfg.setdefault('start_mode', MODE_HOST)
        self.adapter = adapter or FakeAdapter()
        self.session = TncSession(self.adapter, cfg, clock=lambda: FIXED_TS, **kwargs)
        self.session.client_connected(True)
        self.reader = HostReader()
        self.session.take_output()

    def raw(self, data: bytes) -> list:
        self.session.feed(data)
        return self.reader.feed(self.session.take_output())

    def cmd(self, channel: int, text) -> list:
        if isinstance(text, str):
            text = text.encode('latin-1')
        return self.raw(build_block(channel, True, text))

    def one(self, channel: int, text):
        answers = self.cmd(channel, text)
        assert len(answers) == 1, answers
        return answers[0]

    def data(self, channel: int, payload: bytes) -> list:
        return self.raw(build_block(channel, False, payload))
