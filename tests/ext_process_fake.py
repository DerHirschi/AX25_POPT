"""
Fake helper program for the ext process tests (DEV-Direwolf). Stands in for
Dire Wolf: prints lines, optionally listens on a local TCP port (like the KISS
port), crashes or ignores SIGTERM on request. Never touches a radio.

    python3 ext_process_fake.py [--port N] [--ready-delay S] [--lines N]
                                [--exit-after S] [--rc N] [--ignore-term]
                                [--argv-dump]
"""
import argparse
import signal
import socket
import sys
import time


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--port', type=int, default=0)
    ap.add_argument('--ready-delay', type=float, default=0.0)
    ap.add_argument('--lines', type=int, default=0)
    ap.add_argument('--exit-after', type=float, default=-1.0)
    ap.add_argument('--rc', type=int, default=0)
    ap.add_argument('--ignore-term', action='store_true')
    ap.add_argument('--argv-dump', action='store_true')
    ap.add_argument('--long', type=int, default=0)
    ap.add_argument('--child-port', type=int, default=0)
    a, rest = ap.parse_known_args()

    if a.ignore_term and hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
    if a.argv_dump:
        print('ARGV ' + '|'.join(sys.argv[1:]), flush=True)
    print('Fake TNC version 0.1', flush=True)
    if a.long:
        print('x' * a.long, flush=True)
    if a.child_port:
        # wrapper mode: start a child that listens (like a start script running direwolf), then wait
        import subprocess
        child = subprocess.Popen([sys.executable, __file__, '--port', str(a.child_port)])
        print(f'child {child.pid}', flush=True)
        child.wait()
        sys.exit(0)
    for i in range(a.lines):
        print(f'line {i}', flush=True)
    srv = None
    if a.port:
        time.sleep(a.ready_delay)
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        srv.bind(('127.0.0.1', a.port))
        srv.listen(5)
        srv.settimeout(0.1)
        print(f'Ready to accept KISS TCP client application on port {a.port} ...', flush=True)
    t0 = time.monotonic()
    while True:
        if a.exit_after >= 0 and time.monotonic() - t0 >= a.exit_after:
            print('fake: exiting', flush=True)
            if srv is not None:
                srv.close()
            sys.exit(a.rc)
        if srv is not None:
            try:
                c, _ = srv.accept()
                c.close()
            except socket.timeout:
                pass
            except OSError:
                pass
        else:
            time.sleep(0.05)


if __name__ == '__main__':
    main()
