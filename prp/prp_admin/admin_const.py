"""
PRP admin (client, handler, v2 frames, log fetch): the constants the admin window needs, without the client,
the handler or the frame code (R62). Loads prp.prp_const only. The old modules keep every name as the same
object: prpAdmin_client (REMOTE_TOO_OLD, JOB_*), prpAdmin_handler (ADMIN_SUB_OP, SUB_OP_CANCEL, SUB_OP_NAME),
prpAdmin_v2 (RAW_KEY), prpAdmin_logfetch (ST_*).
"""
from prp.prp_const import PRP_VER_ADMIN

REMOTE_TOO_OLD = f'remote too old (needs {PRP_VER_ADMIN})'

# Zustände eines Auftrags
JOB_QUEUED    = 'queued'      # im TX-Puffer
JOB_SENT      = 'sent'        # Request raus, warte auf Antwort
JOB_RECEIVING = 'receiving'   # Antwort-Frame wird empfangen
JOB_DONE      = 'done'
JOB_ERROR     = 'error'
JOB_CANCELLED = 'cancelled'
JOB_FINAL     = (JOB_DONE, JOB_ERROR, JOB_CANCELLED)

# Sub-OP-IDs (0-31)
ADMIN_SUB_OP = {
    'GET_CONFIG':       0,
    'SET_CONFIG':       1,
    'GET_USERDB':       2,
    'SET_USERDB':       3,
    'GET_STATS':        4,
    'CLEAR_STATS':      5,
    'GET_LOGS':         6,
    'CLEAR_LOGS':       7,
    'DISCONNECT_ALL':   8,
    'RESTART_POPT':     9,
    'REBOOT':           10,
    'SHUTDOWN':         11,
    'FILE_DOWNLOAD':    12,
    'FILE_CHUNK_REQ':   13,
    'SYS_INFO':         14,
    'PING':             15,
    'RUN_COMMAND':      16,
    'CANCEL':           17,     # v2: laufende Antwort abbrechen, {"s": seq}; keine Antwort
    'SHELL':            18,     # PRIO 104: line shell, own tags over the session key (prp/prp_shell, spec D)
}
SUB_OP_CANCEL = 17

SUB_OP_NAME = {v: k for k, v in ADMIN_SUB_OP.items()}

RAW_KEY = '_raw'            # Client: Binär-/Textanteil der Antwort im Ergebnis-dict

# states of a log fetch (prpAdmin_logfetch.LogFetch)
ST_LISTING  = 'listing'
ST_CONFIRM  = 'confirm'     # the list came, the user is asked (confirm returned None; answer() goes on)
ST_FETCHING = 'fetching'
ST_DONE     = 'done'
ST_FAILED   = 'failed'
ST_STOPPED  = 'stopped'
