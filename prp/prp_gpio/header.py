"""
PRP_GPIO.md section 11: the 40-pin header of the Raspberry Pi (all models from B+ to Pi 5) as a fixed table at
the client. Tk-free, no hardware. The remote GPIO window (DEV-GUI-2) and a local header view can share it.

    PINS: phys -> (kind, bcm)      kind '3V3', '5V', 'GND', 'GPIO', 'ID'; bcm None for supply and ground
    BUS: bcm -> use                 default bus use of the pin (I2C, SPI, UART, HAT ID-EEPROM)
"""
PINS = {
    1: ('3V3', None), 2: ('5V', None), 3: ('GPIO', 2), 4: ('5V', None), 5: ('GPIO', 3), 6: ('GND', None),
    7: ('GPIO', 4), 8: ('GPIO', 14), 9: ('GND', None), 10: ('GPIO', 15), 11: ('GPIO', 17), 12: ('GPIO', 18),
    13: ('GPIO', 27), 14: ('GND', None), 15: ('GPIO', 22), 16: ('GPIO', 23), 17: ('3V3', None), 18: ('GPIO', 24),
    19: ('GPIO', 10), 20: ('GND', None), 21: ('GPIO', 9), 22: ('GPIO', 25), 23: ('GPIO', 11), 24: ('GPIO', 8),
    25: ('GND', None), 26: ('GPIO', 7), 27: ('ID', 0), 28: ('ID', 1), 29: ('GPIO', 5), 30: ('GND', None),
    31: ('GPIO', 6), 32: ('GPIO', 12), 33: ('GPIO', 13), 34: ('GND', None), 35: ('GPIO', 19), 36: ('GPIO', 16),
    37: ('GPIO', 26), 38: ('GPIO', 20), 39: ('GND', None), 40: ('GPIO', 21),
}

BUS = {0: 'ID_SD', 1: 'ID_SC', 2: 'I2C1 SDA', 3: 'I2C1 SCL', 4: '1-Wire', 7: 'SPI0 CE1', 8: 'SPI0 CE0',
       9: 'SPI0 MISO', 10: 'SPI0 MOSI', 11: 'SPI0 SCLK', 14: 'UART TXD', 15: 'UART RXD'}


def phys_of(bcm):
    """ the physical pin of a BCM number, or None """
    for phys, (_kind, b) in PINS.items():
        if b == bcm:
            return phys
    return None
