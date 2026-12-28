"""
The peers of the PoPT FTP client (PRIO 148, doc/protokolle/ftp_ipoax25.md §13.4): the client's key ring.

    load() -> {name: Peer}          the file; broken or missing: {} (logged, never the secrets)
    set_peer(name, host, port, call, code_without_challenge) / delete_peer(name)
    set_key(name, text) / delete_key(name)      the Base32 secret the peer's sysop gave (core only)
    way(host) -> 'lan' | 'radio'    F9: a password only in the home network

- File ftp_client_peers.json in the data folder, mode 0600, written atomically; never exported, never in a
  snapshot of the remote GUI (public() has secret_set only), never in a log line.
- way(): 'lan' only for a private sender address (core/security/private_source) that is not of the NET/ROM IP nets
  (ip_servers.is_netrom_ip_peer); anything else or an error: 'radio' (fail closed). A NET/ROM IP in 10.x is radio.
"""
import base64
import binascii
import ipaddress
import json
import logging
import os
import re
import threading
import time

from cfg.constant import CFG_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

PEERS_FILE = os.path.join(CFG_data_path, 'ftp_client_peers.json')
PEERS_MAX = 50
NAME_MAX = 30
SECRET_MIN, SECRET_MAX = 10, 64          # bytes; the server makes 20 (ftp_auth.SECRET_BYTES)
WAY_LAN, WAY_RADIO = 'lan', 'radio'
_NAME_RE = re.compile(r'[A-Za-z0-9][A-Za-z0-9 ._\-]{0,29}')
_lock = threading.RLock()


class PeerError(ValueError):
    """ the text is an error key of the window (ft_ftpc_err_<key>) """


class Peer:
    __slots__ = ('name', 'host', 'port', 'call', 'secret', 'code_without_challenge', 'key_set')

    def __init__(self, name, host, port, call='', secret=b'', code_without_challenge=False, key_set=''):
        self.name, self.host, self.port, self.call = name, host, port, call
        self.secret, self.code_without_challenge, self.key_set = secret, code_without_challenge, key_set

    def public(self) -> dict:
        """ for the window and the facade: never the secret """
        return dict(name=self.name, host=self.host, port=self.port, call=self.call, way=way(self.host),
                    secret_set=bool(self.secret), key_set=self.key_set,
                    code_without_challenge=self.code_without_challenge)


# ---------------------------------------------------------------- checks
def check_name(name) -> str:
    text = str(name or '').strip()
    if not _NAME_RE.fullmatch(text):
        raise PeerError('name')
    return text


def check_host(host) -> str:
    try:
        addr = ipaddress.IPv4Address(str(host or '').strip())
    except ValueError:
        raise PeerError('host') from None
    if addr.is_unspecified or addr.is_multicast or addr.is_reserved or str(addr) == '255.255.255.255':
        raise PeerError('host')
    return str(addr)


def check_port(port) -> int:
    if isinstance(port, bool):
        raise PeerError('port')
    try:
        port = int(port)
    except (TypeError, ValueError):
        raise PeerError('port') from None
    if not 1 <= port <= 65535:
        raise PeerError('port')
    return port


def check_call(call) -> str:
    """ '' (anonymous) or a base call """
    text = str(call or '').strip().upper()
    if not text:
        return ''
    from cfg.ft_cfg import base_call
    base = base_call(text)
    if not base or not base.isalnum() or not base.isascii() or len(base) > 6:
        raise PeerError('call')
    return base


def secret_from_text(text) -> bytes:
    """ the Base32 secret as the peer's window shows it (spaces, lower case and missing padding are fine) """
    clean = re.sub(r'[\s\-]', '', str(text or '')).upper()
    if not clean or len(clean) > 128 or not re.fullmatch(r'[A-Z2-7]+=*', clean):
        raise PeerError('secret')
    clean = clean.rstrip('=')
    try:
        secret = base64.b32decode(clean + '=' * (-len(clean) % 8))
    except (binascii.Error, ValueError):
        raise PeerError('secret') from None
    if not SECRET_MIN <= len(secret) <= SECRET_MAX:
        raise PeerError('secret')
    return secret


def way(host) -> str:
    """ F9: WAY_LAN only for a private address that is not of the NET/ROM IP nets; else (and on any error)
        WAY_RADIO """
    try:
        from core.security.private_source import is_private_source
        from core.routing.ip import ip_servers
        if is_private_source(str(host)) and not ip_servers.is_netrom_ip_peer(str(host)):
            return WAY_LAN
    except Exception as ex:     # noqa: BLE001  not decided: radio (no password, fail closed)
        log_throttled(logger, logging.WARNING, ('ftp_peer_way',), f'FTP client: way not decided: {ex!r}')
    return WAY_RADIO


# ---------------------------------------------------------------- file
def load(path: str = None) -> dict:
    path = path or PEERS_FILE
    try:
        with open(path, encoding='utf-8') as fh:
            raw = json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as ex:
        logger.error(f'FTP client: peers file not readable ({type(ex).__name__}): no peers')
        return {}
    out = {}
    for item in (raw.get('peers') if isinstance(raw, dict) else None) or []:
        try:
            secret = bytes.fromhex(str(item.get('secret') or ''))
            if secret and not SECRET_MIN <= len(secret) <= SECRET_MAX:
                secret = b''
            peer = Peer(check_name(item.get('name')), check_host(item.get('host')), check_port(item.get('port')),
                        check_call(item.get('call')), secret, item.get('code_without_challenge') is True,
                        str(item.get('key_set') or '')[:20] if secret else '')
        except (PeerError, ValueError, TypeError, AttributeError):
            log_throttled(logger, logging.WARNING, ('ftp_peer_bad',), 'FTP client: a broken peer entry left out')
            continue
        if len(out) < PEERS_MAX:
            out[peer.name] = peer
    return out


def save(peers: dict, path: str = None) -> bool:
    path = path or PEERS_FILE
    data = {'peers': [dict(name=p.name, host=p.host, port=p.port, call=p.call, secret=p.secret.hex(),
                           code_without_challenge=p.code_without_challenge, key_set=p.key_set)
                      for p in peers.values()]}
    tmp = f'{path}.{os.getpid()}.tmp'
    try:
        os.makedirs(os.path.dirname(path) or '.', exist_ok=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as fh:
            json.dump(data, fh)
            fh.flush()
            os.fsync(fh.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
        return True
    except OSError as ex:
        logger.error(f'FTP client: peers file not written ({ex.strerror or ex})')
        try:
            os.unlink(tmp)
        except OSError:
            pass            # never made
        return False


def _change(fnc, path=None):
    with _lock:
        peers = load(path)
        fnc(peers)
        if not save(peers, path):
            raise PeerError('store')
        return peers


def get(name, path: str = None):
    return load(path).get(str(name or '').strip())


def set_peer(name, host, port, call='', code_without_challenge=False, path: str = None) -> dict:
    """ makes or changes a peer (the secret stays; a new host or call drops it: it belonged to that peer) """
    name, host, port, call = check_name(name), check_host(host), check_port(port), check_call(call)

    def do(peers):
        old = peers.get(name)
        if old is None and len(peers) >= PEERS_MAX:
            raise PeerError('full')
        keep = old is not None and (old.host, old.call) == (host, call)
        peers[name] = Peer(name, host, port, call, old.secret if keep else b'', code_without_challenge is True,
                           old.key_set if keep else '')
    return _change(do, path)[name].public()


def delete_peer(name, path: str = None):
    name = check_name(name)
    _change(lambda peers: peers.pop(name, None), path)


def set_key(name, text, path: str = None) -> dict:
    name, secret = check_name(name), secret_from_text(text)

    def do(peers):
        peer = peers.get(name)
        if peer is None:
            raise PeerError('unknown')
        if not peer.call:
            raise PeerError('call')         # a secret belongs to a login call
        peer.secret, peer.key_set = secret, time.strftime('%Y-%m-%d', time.gmtime())
    return _change(do, path)[name].public()


def delete_key(name, path: str = None) -> dict:
    name = check_name(name)

    def do(peers):
        peer = peers.get(name)
        if peer is None:
            raise PeerError('unknown')
        peer.secret, peer.key_set = b'', ''
    return _change(do, path)[name].public()
