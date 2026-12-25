"""
Overview states of the forward status (R62 BBS-146): constants only, for the status view of the GUI (S2).
bbs.bbs_status keeps the old names (the same objects).
"""
ST_IDLE, ST_WAIT, ST_OFF, ST_CONN, ST_NEGO, ST_SEND, ST_RECV, ST_DONE, ST_ERROR, ST_BLOCKED = (
    'idle', 'wait', 'off', 'conn', 'nego', 'send', 'recv', 'done', 'error', 'blocked')
