"""
B25 (R82, P39 G2): choices of the serial line format keys. No imports: the schema (cfg/schema/ax25.py) and the
GUI read them without pyserial or the core.
"""
SERIAL_BYTESIZES = (5, 6, 7, 8)
SERIAL_PARITIES = ('N', 'E', 'O', 'M', 'S')
SERIAL_STOPBITS = ('1', '1.5', '2')
# the factory values of the serial line keys (pyserial's defaults PoPT used so far, 8 N 1, no RTS/CTS, write timeout
# from the baud rate): serial_opt for the port, the port settings page for its defaults (R83: here, not in
# serial_opt - the GUI imports no runtime module of the core, test_ui_port_arch_s2)
SERIAL_DEFAULTS = dict(parm_serial_bytesize=8, parm_serial_parity='N', parm_serial_stopbits='1',
                       parm_serial_rtscts=False, parm_serial_write_timeout=0)
