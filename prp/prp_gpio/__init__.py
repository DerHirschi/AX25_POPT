"""
PRIO 106: remote GPIO as service 1 over PRP-UI (doc/protokolle/PRP_GPIO.md). Tk-free.

    proto.py    the messages LIST/READ/SET/PULSE/SENS (bytes <-> values), codes, limits
    server.py   the service handler at the Pi (rights, audit, rate limit; GPIO side through backend.py)
    backend.py  the interface to the GPIO side (poptGPIO/remote_gpio.py of DEV-Direwolf)
    client.py   the client object of the operator (one per peer) for the window and the facade
"""
