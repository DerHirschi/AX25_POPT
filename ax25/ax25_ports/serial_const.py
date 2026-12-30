"""
B25 (R82, P39 G2): choices of the serial line format keys. No imports: the schema (cfg/schema/ax25.py) and the
GUI read them without pyserial or the core.
"""
SERIAL_BYTESIZES = (5, 6, 7, 8)
SERIAL_PARITIES = ('N', 'E', 'O', 'M', 'S')
SERIAL_STOPBITS = ('1', '1.5', '2')
