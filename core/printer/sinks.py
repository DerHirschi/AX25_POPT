"""
Printer targets (R40 stage 1): raw device, serial port (pyserial), lpr/lp of CUPS, file. Tk-free, blocking with a
time limit: call them from a worker thread, never from the Tk thread.

Every target: write(data) -> None, raises PrintError(key, detail). Keys (string table 'prn_err_*'):
  missing   the device or port does not exist (USB unplugged, wrong name)
  denied    no right to open it (Linux: group 'lp' or 'dialout')
  paper     the printer reports paper out (parallel port status)
  offline   the printer is offline or does not take data
  timeout   the printer took no data within the time limit
  lpr_missing  neither lpr nor lp is installed
  lpr_failed   lpr/lp returned an error
  error     anything else (detail in the log)
"""
import errno
import os
import shutil
import struct
import subprocess
import sys
import time

WRITE_TIMEOUT_S = 30.0      # a whole job; the printer may pause (buffer full) but must go on within this time
RETRY_S = 0.1               # pause while a device takes no data (EAGAIN)
SERIAL_CHUNK = 256          # serial writes in pieces: a timeout loses at most this much
LPR_TIMEOUT_S = 30.0

# Linux parallel port driver (lp, usblp): ioctl LPGETSTATUS and the status bits of the printer port
LPGETSTATUS = 0x060b
LP_POUTPA = 0x20            # paper out
LP_PSELECD = 0x10           # printer selected (online)
LP_PERRORP = 0x08           # no error (the line is active low)


class PrintError(Exception):
    def __init__(self, key: str, detail: str = ''):
        super().__init__(f'{key}: {detail}' if detail else key)
        self.key = key
        self.detail = detail


def _os_error(ex: OSError) -> PrintError:
    if isinstance(ex, PermissionError) or ex.errno in (errno.EACCES, errno.EPERM):
        return PrintError('denied', str(ex))
    if isinstance(ex, FileNotFoundError) or ex.errno in (errno.ENOENT, errno.ENODEV):
        return PrintError('missing', str(ex))
    if ex.errno in (errno.ENXIO, errno.EIO, errno.EBUSY):
        return PrintError('offline', str(ex))
    return PrintError('error', str(ex))


def lp_status(fd: int):
    """ status bits of a Linux printer port, None when the device does not tell (FIFO, file, other OS) """
    if not sys.platform.startswith('linux'):
        return None
    try:
        import fcntl
        raw = fcntl.ioctl(fd, LPGETSTATUS, struct.pack('i', 0))
        return struct.unpack('i', raw)[0]
    except (OSError, ImportError, struct.error):
        return None


def status_error(status):
    """ PrintError for a status that does not allow printing, else None """
    if status is None:
        return None
    if status & LP_POUTPA:
        return PrintError('paper')
    if not status & LP_PSELECD or not status & LP_PERRORP:
        return PrintError('offline', f'status 0x{status:02x}')
    return None


def write_device(path: str, data: bytes, timeout: float = WRITE_TIMEOUT_S, clock=time.monotonic, sleep=time.sleep):
    """ raw device: /dev/lp0, /dev/usb/lp0; on Windows LPT1 or \\\\host\\printer (plain blocking write) """
    if os.name == 'nt':
        # never O_CREAT: open(path, 'wb') made a plain file for a device name that is not there (Win VM R84,
        # CORE-321), the job went into it and counted as printed; LPT1 and a printer share exist without it
        try:
            fd = os.open(path, os.O_WRONLY | getattr(os, 'O_BINARY', 0))
        except OSError as ex:
            raise _os_error(ex)
        try:
            with os.fdopen(fd, 'wb', buffering=0) as handle:
                fd = -1
                handle.write(data)
        except OSError as ex:
            raise _os_error(ex)
        finally:
            if fd >= 0:
                os.close(fd)
        return
    try:
        fd = os.open(path, os.O_WRONLY | os.O_NONBLOCK)
    except OSError as ex:
        raise _os_error(ex)
    try:
        error = status_error(lp_status(fd))
        if error is not None:
            raise error
        view, deadline = memoryview(data), clock() + timeout
        while view:
            try:
                written = os.write(fd, view)
            except BlockingIOError:
                written = 0
            except OSError as ex:
                raise status_error(lp_status(fd)) or _os_error(ex)
            view = view[written:]
            if view and not written:
                if clock() > deadline:
                    raise status_error(lp_status(fd)) or PrintError('timeout')
                sleep(RETRY_S)
    finally:
        os.close(fd)


def write_serial(cfg: dict, data: bytes, timeout: float = WRITE_TIMEOUT_S, serial_module=None):
    """ serial printer with pyserial; flow control lets the printer pause, the time limit counts per piece """
    if serial_module is None:
        import serial as serial_module
    flow = cfg.get('serial_flow', 'rtscts')
    try:
        port = serial_module.Serial(
            port=cfg['serial_port'], baudrate=int(cfg.get('serial_baud', 9600)),
            bytesize=int(cfg.get('serial_bits', 8)), parity=cfg.get('serial_parity', 'N'),
            stopbits=int(cfg.get('serial_stop', 1)), rtscts=flow == 'rtscts', dsrdtr=flow == 'dsrdtr',
            xonxoff=flow == 'xonxoff', timeout=0, write_timeout=timeout)
    except serial_module.SerialException as ex:
        cause = ex if isinstance(ex, OSError) else getattr(ex, '__context__', None)
        if isinstance(cause, OSError) and cause.errno is not None:
            raise _os_error(cause)
        raise PrintError('missing', str(ex))
    except (ValueError, OSError) as ex:
        raise PrintError('error', str(ex))
    try:
        for start in range(0, len(data), SERIAL_CHUNK):
            try:
                port.write(data[start:start + SERIAL_CHUNK])
            except serial_module.SerialTimeoutException:
                raise PrintError('timeout', f'{start} of {len(data)} bytes sent')
            except serial_module.SerialException as ex:
                raise PrintError('offline', str(ex))
        try:
            port.flush()
        except serial_module.SerialException as ex:
            raise PrintError('offline', str(ex))
    finally:
        try:
            port.close()
        except Exception:       # noqa: BLE001 - a failing close must not hide the result of the job
            pass


def lpr_command(queue: str, which=shutil.which):
    """ the command for a raw job (no shell), None without lpr/lp """
    exe = which('lpr')
    if exe:
        return [exe, '-o', 'raw'] + (['-P', queue] if queue else [])
    exe = which('lp')
    if exe:
        return [exe, '-s', '-o', 'raw'] + (['-d', queue] if queue else [])
    return None


def write_lpr(queue: str, data: bytes, which=shutil.which, run=subprocess.run):
    command = lpr_command(queue, which)
    if command is None:
        raise PrintError('lpr_missing')
    try:
        result = run(command, input=data, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=LPR_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        raise PrintError('timeout', 'lpr')
    except OSError as ex:
        raise PrintError('lpr_failed', str(ex))
    if result.returncode != 0:
        detail = (result.stderr or b'').decode('utf-8', 'replace').strip()[:200]
        raise PrintError('lpr_failed', f'rc {result.returncode}: {detail}')


def write_file(path: str, data: bytes):
    path = os.path.expanduser(path)
    try:
        with open(path, 'ab') as handle:
            handle.write(data)
    except IsADirectoryError as ex:
        raise PrintError('error', str(ex))
    except OSError as ex:
        if os.path.isdir(path):
            raise PrintError('error', str(ex))     # Windows: a folder gives PermissionError, it is no 'denied'
        raise _os_error(ex)


def write(cfg: dict, data: bytes):
    """ the bytes to the target of cfg (normalized printer_cfg) """
    target = cfg['target']
    if target == 'device':
        write_device(cfg['device'], data)
    elif target == 'serial':
        write_serial(cfg, data)
    elif target == 'lpr':
        write_lpr(cfg['lpr_queue'], data)
    else:
        write_file(cfg['file'], data)
