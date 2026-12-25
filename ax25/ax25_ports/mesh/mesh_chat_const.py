"""
Constants of the mesh chat console (R63): the send result keys and the bounds, without the mesh port code. The
core model (chat_model.py), the facade meshchat.* (core/mesh_chat_ui_port.py) and the window's Tk free model
(gui/mesh/chat_model.py) share them. Pure: standard library only, no imports (Python >= 3.8).
"""
INBOX_MAX = 500                 # entries waiting for the view (a closed or frozen view cannot grow memory)
CLI_LINES = 20

# send results (string keys of the view: 'mesh_chat_send_<result>')
SEND_OK = 'ok'
SEND_EMPTY = 'empty'
SEND_NO_PORT = 'no_port'
SEND_BRIDGE_OFF = 'bridge_off'
SEND_OFFLINE = 'offline'
SEND_UNKNOWN_DEST = 'unknown_dest'
SEND_LIMIT = 'limit'
SEND_FAILED = 'failed'
SEND_TOO_LONG = 'too_long'      # R63: more than TEXT_MAX bytes (facade meshchat.send)
SEND_RATE = 'rate'              # R63: more than SEND_RATE_N sends of one client in SEND_RATE_S

TEXT_MAX = 1000                 # bytes (UTF-8) of one text to send
SEND_RATE_N = 10                # sends of one client ...
SEND_RATE_S = 60.0              # ... in this many seconds
