"""
Fake GPIO side for the remote GPIO tests (prp/prp_gpio/backend.py interface; the real one is DEV-Direwolf's
poptGPIO/remote_gpio.py). Pins 17, 22 outputs released for switching, 4 and 27 inputs readable; sensors at 4.
"""
from prp.prp_gpio import proto as P


class FakeGpio:
    def __init__(self):
        self.levels = {17: 0, 22: 1, 4: 1, 27: 0}
        self.conflict = set()
        self.writes = []            # (pin, value, dur, call, way)
        self.pulses = []
        self.held = []
        self.fail = None            # exception for set_pins / pulse
        self.lay = P.Layout(read_mask=P.mask_of([4, 17, 22, 27]), out_mask=P.mask_of([17, 22]),
                            set_mask=P.mask_of([17, 22]),
                            limits=(P.PinLimit(17, 3600, 5000, 0), P.PinLimit(22, 0, 0, 1)),
                            sensors=(P.Sensor(0, 4, 1), P.Sensor(1, P.PIN_NONE, 5)),
                            names=((17, 'Relais'), (22, 'Lüfter')))
        self.values = [(0, 215, False), (1, 480, True), (9, 1, False)]     # idx 9 is not released

    def layout(self):
        return self.lay

    def state(self):
        level = P.mask_of(p for p, v in self.levels.items() if v)
        valid = P.mask_of(self.levels)
        return level, valid, 3, list(self.held)

    def set_pins(self, entries, call, way):
        if self.fail:
            raise self.fail
        out = []
        for pin, value, dur in entries:
            if pin in self.conflict:
                out.append((pin, P.R_CONFLICT, None))
                continue
            self.writes.append((pin, value, dur, call, way))
            self.levels[pin] = value
            out.append((pin, P.R_DONE, value))
        return out

    def pulse(self, pin, ms, call, way):
        if self.fail:
            raise self.fail
        self.pulses.append((pin, ms, call, way))
        return P.R_DONE, 1

    def sensors(self):
        return 30, list(self.values)


class FakeAudit:
    def __init__(self):
        self.ok = True
        self.entries = []

    def __call__(self, action, call, **detail):
        self.entries.append((action, call, detail))
        return self.ok

    def healthy(self):
        return self.ok


class FakeRights:
    """ is_cli_right(call, name, True) of DEV-Rechte as a table: call -> set of names """

    def __init__(self, table=None):
        self.table = dict(table or {})
        self.asked = []

    def __call__(self, call, name):
        self.asked.append((call, name))
        return name in self.table.get(call, ())
