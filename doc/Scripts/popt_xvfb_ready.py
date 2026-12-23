#!/usr/bin/env python3
"""
ExecStartPost of popt-xvfb.service (example in doc/Scripts): waits until OUR Xvfb holds its display.

    ExecStartPost=/opt/popt/venv/bin/python /opt/popt/doc/Scripts/popt_xvfb_ready.py 42

Ready means: the Linux abstract socket @/tmp/.X11-unix/X<n> (the one popt.service sees despite its PrivateTmp) is
one of the open files of MAINPID, the Xvfb systemd started. A foreign X server on the same number answers as well,
but its socket is not one of ours; our Xvfb then ends ('server already running') and this unit fails with a clear
message, so popt.service (After=, Requires=) does not start on a display that is not its own (test net R43, X1).

Exit codes: 0 ready, 1 Xvfb ended or did not open the display within WAIT_S (default 10 s), 2 wrong call.
A dying Xvfb whose files cannot be read any more counts as ended (TestBBS X2: a traceback instead of the message).
stdlib only, Python >= 3.8, Linux (/proc); imports nothing of PoPT.
"""
import os
import sys
import time

WAIT_S = 10.0
POLL_S = 0.1
NET_UNIX = '/proc/net/unix'


def socket_name(display: int) -> str:
    return f'@/tmp/.X11-unix/X{int(display)}'


def socket_inodes(name: str, net_unix: str = NET_UNIX) -> set:
    """ 'socket:[inode]' of every unix socket bound to `name` (an abstract name starts with '@') """
    found = set()
    try:
        with open(net_unix, 'r', encoding='ascii', errors='replace') as f:
            next(f, None)                                   # header line
            for line in f:
                w = line.split()
                if len(w) >= 8 and w[7] == name:
                    found.add(f'socket:[{w[6]}]')
    except OSError:
        pass
    return found


def fd_targets(pid: str):
    """ What the open files of `pid` point to; None if the process is gone or ending (its files cannot be read,
        or it has none left - a live Xvfb always has some) """
    base = f'/proc/{pid}/fd'
    try:
        names = os.listdir(base)
    except OSError:
        return None
    targets = set()
    for name in names:
        try:
            targets.add(os.readlink(f'{base}/{name}'))
        except OSError:
            pass                                            # closed meanwhile
    return targets or None


def wait_ready(display: int, pid: str, wait_s: float = WAIT_S, poll: float = POLL_S,
               clock=time.monotonic, sleep=time.sleep, net_unix: str = NET_UNIX) -> str:
    """ '' when Xvfb `pid` holds the display socket, else the message for the journal """
    name = socket_name(display)
    deadline = clock() + max(0.0, wait_s)
    while True:
        own = fd_targets(pid)
        if own is None:
            return f'PoPT: Xvfb :{display} ended (display taken?)'
        if own & socket_inodes(name, net_unix):
            return ''
        if clock() >= deadline:
            return f'PoPT: Xvfb did not open display :{display} within {wait_s:g} s'
        sleep(poll)


def main(argv=None, environ=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    environ = os.environ if environ is None else environ
    try:
        display = int(argv[0])
        wait_s = float(argv[1]) if len(argv) > 1 else WAIT_S
        if display < 0 or len(argv) > 2:
            raise ValueError
    except (IndexError, ValueError):
        print('usage: popt_xvfb_ready.py DISPLAY [WAIT_S]  (MAINPID from systemd)', file=sys.stderr)
        return 2
    pid = str(environ.get('MAINPID', ''))
    if not pid.isdigit():
        print('PoPT: MAINPID missing - run it as ExecStartPost of popt-xvfb.service', file=sys.stderr)
        return 2
    message = wait_ready(display, pid, wait_s)
    if message:
        print(message, file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
