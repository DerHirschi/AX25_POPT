"""
Fake helper program for the ext process tests (DEV-Direwolf). Stands in for
Dire Wolf: prints lines, optionally listens on a local TCP port (like the KISS
port), crashes or ignores SIGTERM on request. Never touches a radio.

    python3 ext_process_fake.py [--port N] [--ready-delay S] [--lines N]
                                [--exit-after S] [--rc N] [--ignore-term]
                                [--argv-dump]
                                [--kiss [--max-clients N] [--close-after N]]

--kiss (PRIO 39, fake Dire Wolf for G0/D3): clients stay connected, KISS frames
(FEND delimited) are counted and logged ('kiss frame <client> <len>'). Like Dire
Wolf, only --max-clients connections at once (default 3); one more is accepted
and closed at once ('client refused (max N)'). --close-after N closes a client
after N frames (the other side ends the connection, M2).
"""
import argparse
import select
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
    ap.add_argument('--kiss', action='store_true')
    ap.add_argument('--max-clients', type=int, default=3)
    ap.add_argument('--close-after', type=int, default=0)
    ap.add_argument('--say', default='')                    # print this line once, --say-delay s after the start
    ap.add_argument('--say-delay', type=float, default=0.0)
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
    if a.kiss and srv is not None:
        _kiss_loop(a, srv)
    t0 = time.monotonic()
    said = not a.say
    while True:
        if not said and time.monotonic() - t0 >= a.say_delay:
            print(a.say, flush=True)
            said = True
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


def _feed(s, clients: dict, a) -> bool:
    """ one recv of a client: frames counted, EOF closes it. True = data read (there may be more) """
    num, buf, frames = clients[s]
    try:
        data = s.recv(4096)
    except BlockingIOError:
        return False                # nothing more right now
    except OSError:
        data = b''
    if not data:
        print(f'client {num} closed', flush=True)
        del clients[s]
        s.close()
        return False
    buf += data
    parts = buf.split(b'\xc0')
    buf = parts.pop()
    for part in parts:
        if part:
            frames += 1
            print(f'kiss frame {num} {len(part)}', flush=True)
    clients[s] = [num, buf, frames]
    if a.close_after and frames >= a.close_after:
        print(f'client {num} closed by fake', flush=True)
        del clients[s]
        s.close()
        return False
    return True


def _kiss_loop(a, srv):
    """ fake Dire Wolf KISS TCP server; ends like the plain loop (exit_after) """
    t0 = time.monotonic()
    clients = {}                # socket -> [number, buffer, frames]
    count = 0
    srv.setblocking(False)
    while a.exit_after < 0 or time.monotonic() - t0 < a.exit_after:
        ready, _w, _x = select.select([srv] + list(clients), [], [], 0.05)
        ready.sort(key=lambda sock: sock is srv)       # closes and data first, then new clients
        for s in ready:
            if s is srv:
                try:
                    c, _addr = srv.accept()
                except OSError:
                    continue
                if len(clients) >= a.max_clients:
                    # a client that closed may still have unread data (the reconnect closes it just before the
                    # new connect): read everything that is there first, so its place is free (deterministic)
                    for old in list(clients):
                        while old in clients and _feed(old, clients, a):
                            pass
                if len(clients) >= a.max_clients:
                    print(f'client refused (max {a.max_clients})', flush=True)
                    c.close()
                    continue
                count += 1
                c.setblocking(False)
                clients[c] = [count, b'', 0]
                print(f'client {count} connected', flush=True)
                continue
            if s in clients:
                _feed(s, clients, a)
    print('fake: exiting', flush=True)
    for c in clients:
        c.close()
    srv.close()
    sys.exit(a.rc)


if __name__ == '__main__':
    main()
