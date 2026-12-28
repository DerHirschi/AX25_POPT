"""
S3.1 (doc/protokolle/fern_gui.md): the core side of the remote GUI protocol gui/1, without any socket.

    errors.py   the transport's error classes (AuthFailed, ProtocolMismatch, WireError, TooLarge, Refused, Unavailable)
    tokens.py   logins: token and ticket (only their hashes kept), binding to the control connection, ends
    stream.py   the event stream of one login: sequence numbers, the 30 s tail, bundles, versions
    api.py      the seven ways (login, ticket, events/attach, events, query, call, logout) as functions
                "dict in, (status, dict) out" - the listener web/gui_listener.py only carries them

Tk-free, standard library only (Python >= 3.8). The client side (NetClient) is S3.2 (DEV-GUI).
"""

PROTO = 'gui/1'
PROTOS = ('gui/1',)            # the versions this core speaks, newest first (fern_gui.md §3)

IDLE_S = 900                   # a token without a request ends after this (§4.2)
MAX_S = 12 * 3600              # a token ends after this in any case
TICKET_TTL_S = 10.0            # one-time ticket of the event connection (§4.3)
RESUME_S = 60                  # TB-FG-2: a login waits this long for its client after a stall (SECURITY>WEB-81)
RESUME_MIN_S, RESUME_MAX_S = 10, 120   # ... clamped to this; 0: no resume
MAX_GUI = 3                    # logged-in GUIs at the same time (Q8)
BUNDLE_S = 0.25                # events: answer at the latest this long after the first new event (§6.1)
TAIL_S = 30.0                  # events kept after their delivery (§6.2)
WAIT_DEFAULT_S = 25            # events: how long a request is held when nothing is there
WAIT_MIN_S = 1
WAIT_MAX_S = 25
