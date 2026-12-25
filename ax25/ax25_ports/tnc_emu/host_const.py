"""
TNC2-EMU host mode constants (R62): the WA8DED answer codes of hostmode and the two directions of the host
mode tap (hosttap), without the tap and its lock. hostmode and hosttap import them back; the TNC terminal
window takes them from here.
"""

# TNC -> computer codes
C_OK, C_MSG, C_ERR, C_STATUS, C_MON_HEAD, C_MON_HEAD_INFO, C_MON_INFO, C_CONN_INFO = range(8)

IN, OUT = 'in', 'out'            # host mode tap: client -> TNC, TNC -> client
