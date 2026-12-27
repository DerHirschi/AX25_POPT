"""
PRP_GPIO.md section 7: the facade of the remote GPIO window (DEV-GUI-2). Admin, local only and CORE_ONLY in
core/ui_port/net_admin.py like the console of appendix D: a remote GUI never drives remote GPIO.

    prp.gpio_client(peer)            query: the rows of section 11 (GpioClient.rows), or a neutral row
                                     {'state': 'none'} when no client for the peer is open
    prp.gpio_client_send(peer, op, ...)   command:
        open      own, port_id, vias ('MD7A,MD7B', at most 2): a client for the peer (a new path replaces it)
        close     forgets the client (the window closed: no more requests, no automatic refresh)
        tick      the window's timer: answers taken, the next request sent, automatic refresh
        refresh   by hand (at most every 10 s) -> {'ok': False} when too soon
        set       pin, value, dur      collected into one SET
        pulse     pin, ms
        interval  minutes (0, 5, 15, 60)
The pairs with a key come from prp.ui_keys. Layouts are kept per peer in data/prp_gpio_layouts.json (no secret:
the peer's pin releases and names). Tk-free.
"""
import json
import logging
import os
import threading
import weakref

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query
from prp.prp_gpio import proto as P
from prp.prp_gpio.client import GpioClient

LAYOUT_FILE = 'prp_gpio_layouts.json'
PEERS_MAX = 32
CALL_MAX = 12

_CLIENTS = weakref.WeakKeyDictionary()      # core -> {peer: GpioClient}
_LOCK = threading.RLock()                   # _open -> _clients / _layouts take it again


class LayoutFile(dict):
    """ peer -> (crc, Layout), written to disk on every change; an unreadable file is an empty cache """

    def __init__(self, path):
        super().__init__()
        self._path = path
        try:
            with open(path, encoding='utf-8') as f:
                raw = json.load(f)
            for peer, (crc, body) in dict(raw).items():
                super().__setitem__(str(peer), (int(crc), P.decode_layout(bytes.fromhex(body))))
        except FileNotFoundError:
            pass                                    # first use: nothing cached yet
        except Exception as ex:                     # a broken cache only costs one LIST per peer
            log_throttled(logger, logging.WARNING, ('prp_gpio_layouts', type(ex).__name__),
                          f"PRP GPIO: layout cache not readable ({type(ex).__name__}), ignored")
            super().clear()

    def __setitem__(self, peer, value):
        super().__setitem__(peer, value)
        try:
            data = {p: [crc, P.layout_body(lay, room=P.DATA_MAX).hex()] for p, (crc, lay) in self.items()}
            tmp = self._path + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(data, f)
            os.replace(tmp, self._path)
        except Exception as ex:                     # the cache in memory still works
            log_throttled(logger, logging.WARNING, ('prp_gpio_layouts_w', type(ex).__name__),
                          f"PRP GPIO: layout cache not written ({type(ex).__name__})")


_LAYOUTS = {}


def _layouts():
    with _LOCK:
        if 'file' not in _LAYOUTS:
            _LAYOUTS['file'] = LayoutFile(os.path.join(CFG_data_path, LAYOUT_FILE))
        return _LAYOUTS['file']


def _call(value, what) -> str:
    call = str(value or '').strip().upper()
    if not call or len(call) > CALL_MAX or not all(c.isalnum() or c == '-' for c in call):
        raise ValueError(f'{what}: not a call')
    return call


def _vias(text) -> tuple:
    vias = tuple(_call(v, 'via') for v in str(text or '').replace(' ', ',').split(',') if v.strip())
    if len(vias) > P.MAX_DIGIS:
        raise ValueError(f'vias: at most {P.MAX_DIGIS} digipeaters')
    return vias


def _clients(core) -> dict:
    with _LOCK:
        try:
            return _CLIENTS.setdefault(core, {})
        except TypeError:
            raise JobFailed('no core') from None


def _client(core, peer):
    cli = _clients(core).get(_call(peer, 'peer'))
    if cli is None:
        raise JobFailed('not open')
    return cli


def _neutral(peer) -> dict:
    return {'state': 'none', 'peer': str(peer or '').upper(), 'own': '', 'port_id': -1, 'vias': [],
            'svc_ver': None, 'layout': False, 'busy': False, 'age_s': None, 'interval': 0, 'error': '', 'wanted': 0,
            'pins': [], 'head_sensors': []}


@query('prp.gpio_client', role='admin', local_only=True, args={'peer': str})
def gpio_client(core, peer):
    """ the remote GPIO rows of an open client (section 11), or the neutral row {'state': 'none'} """
    try:
        rows = _client(core, peer).rows()
    except (JobFailed, ValueError):
        return _neutral(peer)
    rows['state'] = 'open'
    return rows


@command('prp.gpio_client_send', role='admin', local_only=True, result=True,
         args={'peer': str, 'op': str, 'own': (str, ''), 'port_id': (int, -1), 'vias': (str, ''),
               'pin': (int, -1), 'value': (int, 0), 'dur': (int, 0), 'ms': (int, 0), 'minutes': (int, 0)},
         choices={'op': ('open', 'close', 'tick', 'refresh', 'set', 'pulse', 'interval', 'discard')})
def gpio_client_send(core, peer, op, own, port_id, vias, pin, value, dur, ms, minutes):
    """ one op of the remote GPIO window (open, close, tick, refresh, set, pulse, interval, discard); ValueError for
    a bad value, JobFailed when no client is open or PRP over UI is not running. discard drops the collected,
    unsent entries of the peer and sends nothing: {'ok': True, 'dropped': n} """
    peer = _call(peer, 'peer')
    if op == 'open':
        return _open(core, peer, own, port_id, vias)
    if op == 'close':
        with _LOCK:
            _clients(core).pop(peer, None)
        return {'ok': True}
    cli = _client(core, peer)
    if op == 'tick':
        cli.tick()
        return {'ok': True}
    if op == 'refresh':
        return {'ok': cli.refresh()}
    if op == 'discard':
        return {'ok': True, 'dropped': cli.discard()}
    if op == 'interval':
        if not cli.set_interval(minutes):
            raise ValueError('minutes: 0, 5, 15 or 60')
        return {'ok': True}
    if not 0 <= pin < P.PIN_COUNT:
        raise ValueError(f'pin: 0..{P.PIN_COUNT - 1}')
    if op == 'set':
        if value not in (0, 1) or not 0 <= dur <= P.U16_MAX:
            raise ValueError('value 0/1, dur 0..65535')
        return {'ok': cli.set_pin(pin, value, dur)}
    if not 0 < ms <= P.U16_MAX:
        raise ValueError('ms: 1..65535')
    return {'ok': cli.pulse(pin, ms)}


def _open(core, peer, own, port_id, vias):
    own, path = _call(own, 'own'), _vias(vias)
    if port_id < 0:
        raise ValueError('port_id')
    from prp.prp_ui.service import get_hub
    hub = get_hub(core)
    if hub is None:
        raise JobFailed('PRP over UI not running')
    clients = _clients(core)
    with _LOCK:
        if peer not in clients and len(clients) >= PEERS_MAX:
            raise JobFailed('too many peers open')
        clients[peer] = GpioClient(hub, own, peer, port_id, path, layouts=_layouts())
    return {'ok': True}
