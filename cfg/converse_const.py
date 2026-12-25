"""
Built-in limits of the converse host links (R61): constants only, pure at import, for the settings page
(gui/settings/converse_model.py) without loading the converse package (its __init__ loads the engine).
converse/hostcmds.py keeps the name.
"""

HOST_LIMITS = {
    'links_max':        10,     # TNN MAXCVSHOST
    'link_rate_lines':  200,    # inbound lines per link and window ...
    'link_rate_window': 10,     # ... in seconds (0 lines = off)
    'link_fwd_lines':   20,     # unknown host commands passed on per link and window
    'link_fwd_len':     256,    # longest unknown host command that is passed on
    'link_queue':       131072, # max output bytes per link and delivery; more: link dropped
    'dump_max':         1048576, # bytes of the state dump to a new neighbour; more is cut (counted)
    'chan_per_remote':  64,     # channels of one remote user; more joins are dropped (counted)
    'remote_members_link': 8000, # channel memberships of the remote users of one link; more dropped
    'remote_users_max': 500,
    'dests_max':        200,
    'host_timeout':     60,     # s for /..HOST after the link came up (TNN)
    'trace':            False,  # protocol trace to channel TRACE_CHANNEL (TNN cvs_pc)
}
