#!/usr/bin/env python3
"""
meshtastic_probe - READ-ONLY test of PoPT's own Meshtastic driver (no meshtastic library) at a real node.

    python3 -I tools/meshtastic_probe.py --tcp 192.0.2.10            # network node (TCP port 4403)
    python3 -I tools/meshtastic_probe.py --tcp 192.0.2.10:4403 --listen 120
    python3 -I tools/meshtastic_probe.py --serial /dev/ttyUSB0       # USB node (Windows: COM3)
    python3 -I tools/meshtastic_probe.py --serial /dev/ttyACM0 --baud 115200 --heartbeat 0 --listen 600

What it does: connect, ask the node for its configuration (want_config), wait for the end of it, then listen
for --listen seconds and count what arrives. Then it prints a summary that is safe to share.

What it never does: send anything over the air. To the node it only writes want_config, heartbeats (keep the
serial link alive) and a disconnect at the end. A guard in the transport refuses every mesh packet
(ToRadio.packet) - if the code tried, the probe would stop with an error.

What it never shows: message texts, payloads, names or numbers of other nodes, positions, keys. The own node
number only with --show-id (keep it out of reports).

Options:
    --listen SEC     listening time after the start-up (default 60)
    --heartbeat SEC  heartbeat when nothing was written for SEC (default 60, 0 = off: tests whether the
                     serial link stays alive without it)
    --baud N         serial speed (default 115200)
    --timeout SEC    max. wait for the configuration (default 30)
Exit code: 0 ok, 1 failed (no answer, connection lost), 2 usage.

PoPT itself does not have to run - and must not use the same node at the same time (one client per node).
Only the mesh modules of this PoPT are loaded: no PoPT config, no log files, nothing is written to disk.
"""
import argparse
import importlib.util
import logging
import os
import sys
import threading
import time
import types

_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXIT_OK, EXIT_FAILED, EXIT_USAGE = 0, 1, 2
PORT_NAMES = {1: 'text chat', 256: 'private app (PoPT AX.25)'}


# ---------------------------------------------------------------------- isolated import
def _load_mesh_modules():
    """ Imports protowire, meshtastic_proto and meshtastic_stream WITHOUT the package __init__ files (they would
    load all of PoPT: ports, config, log files). cfg.logger_config is replaced by a plain logger. """
    logger = logging.getLogger('meshtastic_probe')
    for name, path in (('ax25', 'ax25'), ('ax25.ax25_ports', 'ax25/ax25_ports'),
                       ('ax25.ax25_ports.mesh', 'ax25/ax25_ports/mesh'), ('cfg', 'cfg')):
        if name not in sys.modules:
            package = types.ModuleType(name)
            package.__path__ = [os.path.join(_ROOT, path)]
            sys.modules[name] = package
    if 'cfg.logger_config' not in sys.modules:
        stub = types.ModuleType('cfg.logger_config')
        stub.logger = logger
        sys.modules['cfg.logger_config'] = stub
    from ax25.ax25_ports.mesh import meshtastic_proto, meshtastic_stream, protowire
    return meshtastic_proto, meshtastic_stream, protowire


mt, ms, pw = _load_mesh_modules()
from ax25.ax25_ports.mesh.config import DEFAULT_TCP_PORT      # noqa: E402  (after the isolated import)


# ---------------------------------------------------------------------- transports with the read-only guard
class SendGuard:
    """ Wraps a transport: counts what is written to the node and refuses mesh packets (nothing on air). """

    def __init__(self, transport):
        self._transport = transport
        self._deframer = mt.Deframer()
        self.written = dict(want_config=0, heartbeat=0, disconnect=0)

    def read(self) -> bytes:
        return self._transport.read()

    def write(self, data: bytes):
        for message in self._deframer.feed(data):
            fields = [field for field, _wt, _v in pw.fields(message)]
            if fields != [mt.TO_WANT_CONFIG_ID] and fields != [mt.TO_HEARTBEAT] and fields != [mt.TO_DISCONNECT]:
                raise RuntimeError(f'probe guard: refused to write ToRadio fields {fields} (read-only test)')
            name = {mt.TO_WANT_CONFIG_ID: 'want_config', mt.TO_HEARTBEAT: 'heartbeat',
                    mt.TO_DISCONNECT: 'disconnect'}[fields[0]]
            self.written[name] += 1
        if self._deframer.take_debug():
            raise RuntimeError('probe guard: bytes outside a frame')
        self._transport.write(data)

    def close(self):
        self._transport.close()


class SerialTransport:
    def __init__(self, device: str, baud: int, timeout: float):
        import serial                   # pyserial (a PoPT dependency)
        self._ser = serial.Serial(device, baud, timeout=0.2, write_timeout=timeout)

    def read(self) -> bytes:
        return self._ser.read(max(1, self._ser.in_waiting or 1))

    def write(self, data: bytes):
        self._ser.write(data)

    def close(self):
        self._ser.close()


def make_transport(args):
    if args.serial:
        return SerialTransport(args.serial, args.baud, args.timeout)
    host, _sep, port = args.tcp.rpartition(':') if args.tcp.count(':') == 1 else (args.tcp, '', '')
    return ms.SocketTransport(host or args.tcp, int(port or DEFAULT_TCP_PORT), args.timeout)


# ---------------------------------------------------------------------- probe
def probe(args, transport_factory=None, out=print) -> int:
    guards = []

    def factory(_target, timeout):
        transport = (transport_factory or (lambda: make_transport(args)))()
        guards.append(SendGuard(transport))
        return guards[-1]

    heartbeat = args.heartbeat if args.heartbeat > 0 else 1e9
    driver = ms.MeshtasticStreamDriver(transport_factory=factory, config_timeout=args.timeout, heartbeat=heartbeat)
    ports, lost = {}, threading.Event()
    lock = threading.Lock()

    def on_packet(packet, interface=None):
        portnum = packet.get('decoded', {}).get('portnum', -1)
        with lock:
            ports[portnum] = ports.get(portnum, 0) + 1

    kind = f'serial ({args.baud} baud)' if args.serial else 'tcp'
    out('Meshtastic probe (PoPT, read-only) - connecting ...')
    started = time.monotonic()
    try:
        dev = driver.open({}, args.timeout)
    except Exception as ex:
        out(f'Connection:   {kind}')
        out(f'Start-up:     FAILED after {time.monotonic() - started:.1f} s: {type(ex).__name__}: {ex}')
        if guards:
            out(f'Written:      {_written(guards[-1])} - nothing on air')
        return EXIT_FAILED
    config_sec = time.monotonic() - started
    debug_at_start = dev.stats['debug_bytes']
    driver.subscribe(on_packet, lambda interface=None: lost.set())
    out(f'Start-up ok in {config_sec:.1f} s, listening {args.listen} s ...')
    listen_start = time.monotonic()
    lost.wait(args.listen)
    listened = time.monotonic() - listen_start
    stats = driver.device_status()
    held = not lost.is_set()
    dev.close()

    decoded = sum(ports.values())
    out('')
    out('--- summary (safe to share) ---')
    out(f'Connection:   {kind}')
    out(f'Start-up:     ok in {config_sec:.1f} s (end of configuration received)')
    own = driver.my_node_id(dev)
    out(f"Own node id:  {own if args.show_id else 'received (not shown, --show-id)'}")
    out(f"Node infos:   {stats['node_infos']} in the configuration dump")
    out(f'Debug text:   {debug_at_start} bytes up to the end of the start-up, {stats["debug_bytes"]} in all')
    out(f"Listening:    {listened:.0f} s, connection held: {'yes' if held else 'NO (lost)'}"
        + ('' if held else f", rebooted reported: {'yes' if stats['rebooted'] else 'no'}"))
    out(f"Packets:      {decoded + stats['encrypted']} ({decoded} readable, {stats['encrypted']} encrypted for "
        f"others)")
    for portnum in sorted(ports):
        out(f"  port {portnum:>3} {PORT_NAMES.get(portnum, ''):<26} {ports[portnum]}")
    out(f"Frames:       {stats['frames']}, bad {stats['bad']}, resync {stats['resync']}, other {stats['other']}")
    out(f"Queue:        free {stats['queue_free'] if stats['queue_free'] >= 0 else 'not reported'}")
    out(f'Written:      {_written(guards[-1])} - nothing on air')
    out(f"Heartbeat:    {'every ' + str(args.heartbeat) + ' s of silence' if args.heartbeat > 0 else 'off'}, "
        f"sent {stats['heartbeats']}")
    return EXIT_OK if held else EXIT_FAILED


def _written(guard) -> str:
    return ', '.join(f'{name} {count}' for name, count in guard.written.items())


def parse_args(argv):
    parser = argparse.ArgumentParser(description='Read-only test of PoPT\'s own Meshtastic driver.')
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument('--tcp', help='host or host:port of a network node (port default 4403)')
    target.add_argument('--serial', help='serial device of a USB node, e.g. /dev/ttyUSB0 or COM3')
    parser.add_argument('--listen', type=float, default=60.0)
    parser.add_argument('--heartbeat', type=float, default=ms.HEARTBEAT_SEC)
    parser.add_argument('--baud', type=int, default=115200)
    parser.add_argument('--timeout', type=float, default=ms.CONFIG_TIMEOUT)
    parser.add_argument('--show-id', action='store_true')
    args = parser.parse_args(argv)
    if args.listen < 0 or args.timeout <= 0 or args.baud <= 0:
        parser.error('--listen, --timeout and --baud must be positive')
    return args


def main(argv=None) -> int:
    try:
        args = parse_args(argv)
    except SystemExit as ex:
        return EXIT_USAGE if ex.code else EXIT_OK
    logging.basicConfig(level=logging.WARNING, format='%(levelname)s %(message)s')
    try:
        return probe(args)
    except KeyboardInterrupt:
        print('aborted')
        return EXIT_FAILED


if __name__ == '__main__':
    sys.exit(main())
