"""
Kernel interface (TheNetNode-CB os/linux/kernelip.c, command KERNELIF) – Linux TUN.

PoPT does not need root: it attaches to a persistent TUN device that belongs to the PoPT
user. The administrator creates and configures it once, e.g.
    ip tuntap add dev popt0 mode tun user <popt-user>
    ip addr add <host-ip>/<bits> dev popt0
    ip link set popt0 mtu 236 up
(MTU 236 = NET/ROM MTU, avoids IP fragmentation by PoPT.)

Threads: one reader thread blocks in select() and only posts ('ip_kernel_rx', datagram) into
the routing queue; writes come from the routing worker (non-blocking, drops when full).
"""
import os
import select
import struct
import sys
import threading

from cfg.logger_config import logger

TUNSETIFF = 0x400454CA
IFF_TUN = 0x0001
IFF_NO_PI = 0x1000
READ_SIZE = 65535

SETUP_HINT = ('ip tuntap add dev {dev} mode tun user {user}; '
              'ip addr add <host-ip>/<bits> dev {dev}; ip link set {dev} mtu 236 up')


def setup_hint(dev: str) -> str:
    try:
        import getpass
        user = getpass.getuser()
    except Exception:
        user = '<user>'
    return SETUP_HINT.format(dev=dev, user=user)


def interface_state(dev: str) -> dict:
    """Read-only view of the device from /sys (exists, operstate, mtu, owner)."""
    base = f'/sys/class/net/{dev}'
    state = dict(exists=os.path.isdir(base), operstate='', mtu=0, owner=-1, flags=0)
    if not state['exists']:
        return state
    for key, name, conv in (('operstate', 'operstate', str), ('mtu', 'mtu', int),
                            ('owner', 'owner', int), ('flags', 'flags', lambda v: int(v, 16))):
        try:
            with open(f'{base}/{name}') as f:
                state[key] = conv(f.read().strip())
        except (OSError, ValueError):
            pass
    return state


class KernelTun:
    def __init__(self, post, dev: str = 'popt0'):
        self._post = post            # callable(datagram) -> puts the event into the routing queue
        self.dev = dev
        self.fd = None
        self.error = ''
        self.bytes_rx = self.bytes_tx = 0
        self.frames_rx = self.frames_tx = 0
        self.dropped_tx = 0
        self._thread = None
        self._running = False

    @property
    def active(self) -> bool:
        return self.fd is not None

    def start(self) -> bool:
        if self.fd is not None:
            return True
        if not sys.platform.startswith('linux'):
            self.error = 'kernel interface only on Linux'
            return False
        state = interface_state(self.dev)
        if not state['exists']:
            self.error = f'device {self.dev} missing, setup (root): {setup_hint(self.dev)}'
            return False
        try:
            import fcntl
            fd = os.open('/dev/net/tun', os.O_RDWR | os.O_NONBLOCK)
            try:
                ifr = struct.pack('16sH', self.dev.encode()[:15], IFF_TUN | IFF_NO_PI)
                fcntl.ioctl(fd, TUNSETIFF, ifr)
            except OSError:
                os.close(fd)
                raise
        except OSError as ex:
            self.error = f'cannot attach {self.dev}: {ex.strerror or ex} (owner? setup: {setup_hint(self.dev)})'
            return False
        self.fd = fd
        self.error = ''
        self._running = True
        self._thread = threading.Thread(target=self._reader, name=f'IP-TUN-{self.dev}', daemon=True)
        self._thread.start()
        logger.info(f'IP: kernel interface {self.dev} attached')
        return True

    def stop(self):
        self._running = False
        fd, self.fd = self.fd, None
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        if fd is not None:
            try:
                os.close(fd)
            except OSError:
                pass
            logger.info(f'IP: kernel interface {self.dev} released')

    def _reader(self):
        while self._running:
            fd = self.fd
            if fd is None:
                break
            try:
                ready, _, _ = select.select([fd], [], [], 0.5)
                if not ready:
                    continue
                data = os.read(fd, READ_SIZE)
            except (OSError, ValueError) as ex:
                if self._running:
                    self.error = f'read: {ex}'
                    logger.error(f'IP: kernel interface {self.dev} read error: {ex}', exc_info=True)
                break
            if not data:
                continue
            if data[0] >> 4 != 4:
                continue        # IPv6 etc. (TNN counts it as header error; nothing to route)
            self.frames_rx += 1
            self.bytes_rx += len(data)
            try:
                self._post(bytes(data))
            except Exception as ex:     # the reader must not die silently: keep reading, show the error
                if not self.error:
                    logger.error(f'IP: kernel interface {self.dev}: datagram not passed on: {ex!r}', exc_info=True)
                self.error = f'post: {ex!r}'

    def write(self, datagram: bytes) -> bool:
        fd = self.fd
        if fd is None:
            return False
        try:
            os.write(fd, datagram)
        except BlockingIOError:
            self.dropped_tx += 1
            return False
        except OSError as ex:
            self.error = f'write: {ex}'
            self.dropped_tx += 1
            return False
        self.frames_tx += 1
        self.bytes_tx += len(datagram)
        return True

    def snapshot(self) -> dict:
        state = interface_state(self.dev)
        return dict(dev=self.dev, active=self.active, error=self.error, operstate=state['operstate'],
                    exists=state['exists'], mtu=state['mtu'], bytes_rx=self.bytes_rx, bytes_tx=self.bytes_tx,
                    frames_rx=self.frames_rx, frames_tx=self.frames_tx, dropped_tx=self.dropped_tx)
