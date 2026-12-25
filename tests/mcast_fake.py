"""Test helpers for the AXIP MCast server (ax25/ax25_ports/ax25Multicast.py) without a running PoPT.

* McastCfgStore   in-memory replacement for POPT_CFG.get_MCast_CFG()/set_MCast_CFG() (nothing is saved)
* FakeMcastPort   collects forwarded frames (tx_multicast) and server UI frames (send_UI_frame)
* make_frame()    minimal frame object as ax25Port._process_rx_buf hands it to the server
* McastEnv        unittest base: builds a server on a fake port, rx() feeds a frame like the AXIP port does

Example values only: RFC 5737 addresses, UDP ports 10093+n, calls MD<n>xxx.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.default_config import getNew_mcast_cfg
from cfg import log_helpers
from cfg.popt_config import POPT_CFG
from ax25.ax25_ports import ax25Multicast as mcast_mod

SERVER_CALL = 'MD0MCS'
IP_A, IP_B, IP_C, IP_D = '192.0.2.1', '192.0.2.2', '198.51.100.3', '203.0.113.4'


class McastCfgStore:
    """ Stands in for the mcast part of POPT_CFG. Returns a shallow copy like the real getter. """
    def __init__(self, cfg: dict):
        self.cfg = cfg
        self.set_calls = 0

    def get(self):
        return dict(self.cfg)

    def set(self, cfg: dict):
        self.set_calls += 1
        self.cfg = dict(cfg)
        return True


class FakeMcastPort:
    port_id = 3

    def __init__(self):
        self.connections = {}
        self.tx = []            # forwarded frames: (from_call_str, axip_add)
        self.ui = []            # server UI frames: (own_call, add_str, axip_add, text)
        self.tx_error = None    # exception to raise in tx_multicast

    def tx_multicast(self, frame):
        if self.tx_error is not None:
            raise self.tx_error
        self.tx.append((frame.from_call.call_str, tuple(frame.axip_add)))

    def send_UI_frame(self, own_call, add_str, text, axip_add=None, cmd_poll=(False, False), pid=0xF0, digi=False):
        self.ui.append((own_call, add_str, tuple(axip_add or ()), bytes(text)))
        return True

    def tx_targets(self):
        return [add for _call, add in self.tx]


class FakeHandler:
    def __init__(self, user_db=None):
        self._user_db = user_db if user_db is not None else SimpleNamespace()

    def get_userDB(self):
        return self._user_db


def make_frame(call: str, ip: str, port: int = 10093, ssid: int = 0, to_call: str = 'MD9ALL', payload: str = ''):
    call_str = f'{call}-{ssid}' if ssid else call
    return SimpleNamespace(
        from_call=SimpleNamespace(call=call, call_str=call_str),
        to_call=SimpleNamespace(call=to_call, call_str=to_call),
        axip_add=(ip, port),
        addr_uid=f'{call_str}:{to_call}',
        data_bytes=bytearray(f'{call_str}>{to_call}:{payload}'.encode()),
    )


def mcast_cfg(members=None, channels=None, server_call=SERVER_CALL, **extra):
    """ members: {call: (host, port)} all in channel 0 unless channels={ch_id: [calls]} is given """
    cfg = getNew_mcast_cfg()
    cfg['mcast_server_call'] = server_call
    members = dict(members or {})
    cfg['mcast_axip_list'] = dict(members)
    if channels is None:
        channels = {0: list(members)}
    ch_conf = {}
    for ch_id, calls in channels.items():
        ch_conf[ch_id] = dict(ch_id=ch_id, ch_name=f'CH{ch_id}', ch_private=False, ch_members=list(calls))
    cfg['mcast_ch_conf'] = ch_conf
    cfg.update(extra)
    return cfg


class McastEnv(unittest.TestCase):
    """ Server on a FakeMcastPort, config in a McastCfgStore, security report() recorded. """

    partner_calls = ()      # known AXIP partners (routing links, UserDB AXIP) - see mcast/limits.py
    partner_ips = ()
    own_calls = ('MD1OWN', SERVER_CALL)
    anti_spam = 0           # parm_Multicast_anti_spam of the fake port (0: most tests repeat identical frames)
    dns = {'localhost': '127.0.0.1', 'mcast-a.example': IP_A}   # fake resolver, no real lookups

    def _resolve(self, host):
        self.dns_lookups.append(host)
        return self.dns.get(host, '')

    def make_server(self, cfg: dict, user_db=None, port=True):
        self.store = McastCfgStore(cfg)
        self.reports = []
        self.dns_lookups = []
        log_helpers._THROTTLE.reset()           # throttled log lines of earlier tests must not hide ours
        patches = [
            mock.patch.object(mcast_mod, 'get_ip_by_hostname', side_effect=self._resolve),
            mock.patch.object(POPT_CFG, 'get_port_CFG_fm_id',
                              side_effect=lambda port_id: {'parm_Multicast_anti_spam': self.anti_spam}),
            mock.patch.object(mcast_mod, 'partner_source', side_effect=lambda *a: (
                lambda: (set(self.partner_calls), set(self.partner_ips), set(self.own_calls)))),
            mock.patch.object(POPT_CFG, 'get_MCast_CFG', side_effect=lambda: self.store.get()),
            mock.patch.object(POPT_CFG, 'set_MCast_CFG', side_effect=lambda c: self.store.set(c)),
            # server call = station with CLI type MCAST; here: the 'mcast_server_call' of the test config
            mock.patch.object(POPT_CFG, 'get_MCast_server_call',
                              side_effect=lambda: self.store.cfg.get('mcast_server_call', '')),
            mock.patch.object(mcast_mod, 'get_security', return_value=SimpleNamespace(
                report=lambda *a, **kw: self.reports.append((a, kw)))),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.srv = mcast_mod.ax25Multicast(FakeHandler(user_db))
        self.port = FakeMcastPort()
        if port:
            self.srv.set_mcast_port(self.port)
        return self.srv

    def wake_all(self):
        """ every configured member counts as 'just heard' """
        for call in self.store.cfg.get('mcast_axip_list', {}):
            self.srv._set_member_timeout(call)

    def rx(self, frame):
        """ same order as ax25Port._process_rx_buf: update address, (rx_handler), forward """
        self.srv.mcast_update_member_ip(ax25frame=frame)
        self.srv.mcast_rx(ax25frame=frame)

    @staticmethod
    def deep(cfg):
        return copy.deepcopy(cfg)



def settings_owner(server):
    """ R56: the settings window double of the MCast window (tests/settings_fake.py) - mcast.* run on server.
    A fake server without get_mcast_port_id / get_member_channel gets neutral ones. """
    import ax25.ax25_ports.mcast_ui_port  # noqa: F401  (registers mcast.*)
    from settings_fake import settings_owner as owner
    for name, value in (('get_mcast_port_id', lambda: None), ('get_member_channel', lambda call: None)):
        if not hasattr(server, name):
            setattr(server, name, value)
    return owner(get_mcast_server=lambda: server)


def answer_jobs(win, ok=True, error=''):
    """ the job_done answers the core gave (tests/settings_fake.py) """
    from settings_fake import answer_jobs as answer
    answer(win, ok, error)
