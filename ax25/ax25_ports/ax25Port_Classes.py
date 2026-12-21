class RxBuf:
    axip_add    = '', 0
    tnc_channel = 0
    raw_data    = b''
    kiss_frame  = b''


# X3b: device state of a port (AX25Port.device_state / device_status())
DEVICE_RUNNING      = 'running'         # device open, port loop runs
DEVICE_RECONNECTING = 'reconnecting'    # device lost, the port thread reopens it with backoff
DEVICE_FAILED       = 'failed'          # device lost, no restart (driver cannot, or parm_dev_reconnect off)
DEVICE_CLOSED       = 'closed'          # closed (or never opened)
