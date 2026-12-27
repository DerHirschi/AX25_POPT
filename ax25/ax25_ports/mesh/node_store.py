"""
Learned mesh node table on disk (R40): call -> {'node', 'hops', 'seen'} of one mesh port, so the
statistics, the mesh chat and CLI MESH know the nodes again after a restart.

File: data/mesh/nodes_<port_id>.json (cfg.constant.CFG_mesh_data_path), runtime data, never in the
repository, never in an export (DEV-Security SECURITY>MESHTASTIC-2, DEV-Config CONFIG>MESHTASTIC-1):
    {"version": 1, "port": {"typ": "MESHTASTIC", "id": "<fingerprint>"},
     "nodes": {"MD1ABC": {"node": "!0000abcd", "hops": 1, "seen": 1766400000.0}}}
Nothing else goes in: no positions, names, telemetry or message text.

Rules:
- The port fingerprint is a hash of the port type and the connection parameters (host/port or serial
  device). Another device behind the same port id -> the table is dropped (INFO) and learned anew. The
  own node id of the device is not used: the table is loaded before the device is connected.
- Loading is strict: file larger than MAX_FILE_BYTES, a symlink, bad JSON or a wrong layout -> WARNING
  and an empty table. Single bad entries are dropped. Entries older than NODE_KEEP_DAYS go, at most
  `max_entries` stay (the newest).
- Writing: atomic (temporary file + os.replace), mode 0600, never through a symlink. The caller
  throttles (SAVE_INTERVAL_SEC, and on close), never per received packet.
- Loaded entries are a hint for display only. They never give an identity, rights or a login: the
  text bridge takes identities only from bridge_nodes (L21).
"""
import hashlib
import json
import logging
import math
import os
import re
import stat
import time
from collections import OrderedDict

from cfg.cfg_fnc import write_file_atomic
from cfg.constant import CFG_mesh_data_path
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

FILE_VERSION = 1
NODE_KEEP_DAYS = 7                  # fixed for now (DEV-Config: no config field until someone asks)
MAX_FILE_BYTES = 1024 * 1024
SAVE_INTERVAL_SEC = 600.0           # at most every 10 min while something changed (Security: >= 60 s)
MAX_HOPS = 7                         # -1: unknown (link.py)
DATA_DIR = CFG_mesh_data_path      # tests point this to a temporary directory
FUTURE_SLACK_SEC = 24 * 3600        # 'seen' in the future (clock set back): keep, but not beyond this

_CALL_RE = re.compile(r'[A-Z0-9]{1,6}(-([1-9]|1[0-5]))?')     # fullmatch (R73 RE-DOLLAR)
_NODE_RE = re.compile(r'![0-9a-fA-F]{8}')


def nodes_path(port_id) -> str:
    """ data/mesh/nodes_<port_id>.json; the port id is formatted as int only (no path from data). """
    return os.path.join(DATA_DIR, f'nodes_{int(port_id)}.json')


def port_fingerprint(port_typ: str, target: dict) -> str:
    """ Short hash of the port type and the connection parameters (no host or device in clear text). """
    text = json.dumps([str(port_typ), {str(k): str(v) for k, v in dict(target or {}).items()}], sort_keys=True)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()[:16]


def _valid_entry(call, entry, oldest: float, newest: float):
    """ (call, {'node', 'hops', 'seen'}) or None. """
    if not isinstance(call, str) or not _CALL_RE.fullmatch(call) or not isinstance(entry, dict):
        return None
    node, hops, seen = entry.get('node'), entry.get('hops'), entry.get('seen')
    if not isinstance(node, str) or not _NODE_RE.fullmatch(node) or node == '!00000000':
        return None
    if isinstance(hops, bool) or not isinstance(hops, int) or not -1 <= hops <= MAX_HOPS:
        return None
    if isinstance(seen, bool) or not isinstance(seen, (int, float)) or not math.isfinite(seen):
        return None
    if not oldest <= seen <= newest:
        return None
    return call, dict(node=node, hops=hops, seen=float(seen))


def load_nodes(path: str, fingerprint: str, max_entries: int, label: str = 'Mesh', now: float = None) -> OrderedDict:
    """ OrderedDict call -> entry, oldest first (like the runtime table). Empty on any problem. """
    nodes = OrderedDict()
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return nodes
    except OSError as ex:
        logger.warning(f'{label}: node table not readable ({type(ex).__name__}), starting empty')
        return nodes
    if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode):
        logger.warning(f'{label}: node table is not a regular file (symlink?), ignored, starting empty')
        return nodes
    if info.st_size > MAX_FILE_BYTES:
        logger.warning(f'{label}: node table larger than {MAX_FILE_BYTES} bytes, ignored, starting empty')
        return nodes
    try:
        flags = os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0)
        fd = os.open(path, flags)
        with os.fdopen(fd, 'rb') as file:
            data = json.loads(file.read(MAX_FILE_BYTES + 1).decode('utf-8'))
    except (OSError, ValueError) as ex:      # ValueError: JSON and UTF-8 errors
        logger.warning(f'{label}: node table broken ({type(ex).__name__}), starting empty')
        return nodes
    if (not isinstance(data, dict) or data.get('version') != FILE_VERSION
            or not isinstance(data.get('port'), dict) or not isinstance(data.get('nodes'), dict)):
        logger.warning(f'{label}: node table has an unknown layout, starting empty')
        return nodes
    if data['port'].get('id') != fingerprint:
        logger.info(f'{label}: stored node table belongs to another device or setting, learning anew')
        return nodes
    now = time.time() if now is None else now
    oldest, newest = now - NODE_KEEP_DAYS * 86400, now + FUTURE_SLACK_SEC
    valid, dropped = [], 0
    for call, entry in data['nodes'].items():
        item = _valid_entry(call, entry, oldest, newest)
        if item is None:
            dropped += 1
        else:
            valid.append(item)
    valid.sort(key=lambda item: item[1]['seen'])
    if len(valid) > max_entries:
        dropped += len(valid) - max_entries
        valid = valid[-max_entries:]            # the newest stay
    nodes.update(valid)
    if dropped:
        logger.info(f'{label}: node table: {len(nodes)} loaded, {dropped} dropped (old or invalid)')
    return nodes


def save_nodes(path: str, fingerprint: str, port_typ: str, nodes: dict, label: str = 'Mesh') -> bool:
    """ Writes the table atomically with mode 0600. False (logged, throttled) on any problem. """
    try:
        directory = os.path.dirname(path)
        if directory:
            os.makedirs(directory, exist_ok=True)
        if os.path.islink(path):
            log_throttled(logger, logging.WARNING, ('mesh_nodes_symlink', path),
                          f'{label}: node table is a symlink, not written')
            return False
        body = dict(version=FILE_VERSION, port=dict(typ=str(port_typ), id=fingerprint),
                    nodes={call: dict(node=e['node'], hops=e['hops'], seen=e['seen']) for call, e in nodes.items()})
        text = json.dumps(body, sort_keys=True, indent=0)
        write_file_atomic(path, lambda file: file.write(text.encode('utf-8')), mode=0o600)
        return True
    except Exception as ex:
        log_throttled(logger, logging.WARNING, ('mesh_nodes_save', path),
                      f'{label}: node table not saved: {type(ex).__name__}')
        return False
