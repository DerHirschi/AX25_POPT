"""
P151 (TESTWACHE>KOORDINATION-251 Fund 4): one number per connection object, unique for the life of the process.

The AX.25 uid is the call chain (ax25dec_enc._build_uid): the key a frame finds its connection by, so it stays as
it is. A reconnect of the same pair gets the same uid - "a new uid is a new QSO" does not hold for it, and the same
pair on two ports has one uid. The generation tells them apart where the user interface must:

    gen(conn) -> int    the connection's number (made at the first ask, then fixed); 0 for None

It goes with the channels snapshot ('gen'), every QSO entry ('gen') and the optional 'gen' of chan.send /
chan.disconnect (refused when another connection sits on the channel). Tk-free (Python >= 3.8).
"""
import itertools
import threading

_numbers = itertools.count(1)
_lock = threading.Lock()


def raise_floor(least: int):
    """ A12 (history): the next numbers are above 'least' - the QSO entries restored from the last run carry the
    numbers of that process; a new connection must not get one of them """
    global _numbers
    with _lock:
        nxt = next(_numbers)
        _numbers = itertools.count(max(nxt, int(least) + 1))


def gen(conn) -> int:
    if conn is None:
        return 0
    try:
        got = conn.__dict__.get('_ui_conn_gen')
        if got is None:
            with _lock:
                got = conn.__dict__.get('_ui_conn_gen')
                if got is None:
                    got = conn.__dict__['_ui_conn_gen'] = next(_numbers)
        return got
    except AttributeError:      # an object without __dict__ (slots): no number
        return 0
