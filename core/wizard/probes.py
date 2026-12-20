"""
Local probes for the port wizard (DEV-Wizard W2, plan §4.4). Tk-free, nothing is sent on air:

* serial_present: the device exists and may be opened (never opened here)
* tcp_reachable:  a TCP connect to a modem (e.g. Direwolf KISS port), closed at once
* udp_free / tcp_free: bind on the address, closed at once
* kernel_iface:   a Linux AX.25 interface exists (/sys/class/net/<name>)

A device or socket PoPT itself already uses is not touched: the wizard checks that against the
port configs first (port_conflict) and the probe is not run for it.
Every function returns a ProbeResult; it never raises.
"""
from __future__ import annotations
import os
import socket
import sys

from core.wizard.model import PROBE_FAIL, PROBE_OK, PROBE_WARN, ProbeResult

TIMEOUT = 2.0


def serial_present(device: str, list_devices=None) -> ProbeResult:
    device = str(device or '').strip()
    if not device:
        return ProbeResult(PROBE_FAIL, 'wz_err_required')
    if sys.platform.startswith('win'):
        devices = list_devices() if list_devices else []
        if device.upper() in (d.upper() for d in devices):
            return ProbeResult(PROBE_OK, 'wz_pr_serial_ok', (device,))
        return ProbeResult(PROBE_WARN, 'wz_pr_serial_missing', (device,))
    if not os.path.exists(device):
        return ProbeResult(PROBE_WARN, 'wz_pr_serial_missing', (device,))
    if not os.access(device, os.R_OK | os.W_OK):
        return ProbeResult(PROBE_WARN, 'wz_pr_serial_perm', (device,))
    return ProbeResult(PROBE_OK, 'wz_pr_serial_ok', (device,))


def tcp_reachable(host: str, port, timeout: float = TIMEOUT) -> ProbeResult:
    try:
        sock = socket.create_connection((str(host).strip(), int(port)), timeout=timeout)
    except ConnectionRefusedError:
        return ProbeResult(PROBE_WARN, 'wz_pr_tcp_refused', (host, port))
    except socket.timeout:
        return ProbeResult(PROBE_WARN, 'wz_pr_tcp_timeout', (host, port))
    except (OSError, ValueError) as ex:
        return ProbeResult(PROBE_WARN, 'wz_pr_tcp_error', (host, port, ex.__class__.__name__))
    try:
        sock.close()
    except OSError:
        pass
    return ProbeResult(PROBE_OK, 'wz_pr_tcp_ok', (host, port))


def _bind(kind, host: str, port) -> ProbeResult:
    family = socket.AF_INET6 if ':' in str(host) else socket.AF_INET
    sock = socket.socket(family, kind)
    try:
        sock.bind((str(host).strip(), int(port)))
    except PermissionError:
        return ProbeResult(PROBE_FAIL, 'wz_pr_bind_perm', (port,))
    except OSError:
        return ProbeResult(PROBE_FAIL, 'wz_pr_bind_busy', (port,))
    except ValueError:
        return ProbeResult(PROBE_FAIL, 'wz_err_port_number', (1, 65535))
    finally:
        sock.close()
    return ProbeResult(PROBE_OK, 'wz_pr_bind_ok', (port,))


def udp_free(port, host: str = '0.0.0.0') -> ProbeResult:
    return _bind(socket.SOCK_DGRAM, host, port)


def tcp_free(port, host: str = '127.0.0.1') -> ProbeResult:
    return _bind(socket.SOCK_STREAM, host, port)


def kernel_iface(name: str, sys_net: str = '/sys/class/net') -> ProbeResult:
    name = str(name or '').strip()
    if not name or '/' in name:
        return ProbeResult(PROBE_FAIL, 'wz_err_required')
    if not sys.platform.startswith('linux'):
        return ProbeResult(PROBE_WARN, 'wz_pr_kernel_linux_only')
    if os.path.isdir(os.path.join(sys_net, name)):
        return ProbeResult(PROBE_OK, 'wz_pr_kernel_ok', (name,))
    return ProbeResult(PROBE_WARN, 'wz_pr_kernel_missing', (name,))
