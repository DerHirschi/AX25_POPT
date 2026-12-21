"""
X3b/G1 (PRIO 39): device restart, driver side. The base class (ax25Port.AX25Port) waits with backoff in the
port thread and calls _device_reopen(); the drivers (KISS TCP, KISS serial, AGWPE TCP, AX25 kernel) mix this in.

Rules for a driver:
* _close_handle(final) closes the device handle only. It never touches _loop_is_running (that would end the
  backoff) and can be called any number of times (device is None afterwards).
* close_device() = loop flag off + _close_handle(): the port is closed for good.
* init() raises AX25DeviceFAIL on failure and leaves the loop flag alone; the constructor sets it off when
  the first open fails (no restart at start, as before). Failure text: _init_failed().
* _rx()/_tx_device() raise AX25DeviceERROR when the device is gone (EOF, SerialException, send error),
  no inline reinit any more: the port thread restarts the device (or closes the port, parm_dev_reconnect off).
"""
from ax25.ax25Error import AX25DeviceERROR, AX25DeviceFAIL
from cfg.logger_config import logger


class DeviceReopenMixin:
    supports_reconnect = True
    _reopening = False
    _init_error = ''

    def _init_failed(self, text: str):
        """ one line for a failed open: ERROR at start, DEBUG while restarting (the base class logs the
            attempts throttled) """
        self._init_error = text
        if self._reopening:
            logger.debug(text)
        else:
            logger.error(text)

    def _start_failed(self):
        """ constructor: the first open failed, the port does not run (no restart at start) """
        self._loop_is_running = False
        self._close_handle(final=True)

    def close_device(self):
        self._loop_is_running = False
        self._close_handle(final=True)

    def _close_handle(self, final=True):
        raise NotImplementedError

    def _reset_rx(self):
        pass

    def _device_reopen(self):
        self._reopening = True
        self._init_error = ''
        try:
            self._close_handle(final=False)     # always: no handle left open (M2 leak)
            self._reset_rx()
            reset_link = getattr(self.tnc_protocol, 'reset_link', None)
            if reset_link is not None:
                reset_link()                    # e.g. KISS: SMACK state of the old link (S10)
            self.init()
        except AX25DeviceFAIL:
            self._close_handle(final=False)
            raise AX25DeviceERROR(self._init_error or 'device init failed', self)
        finally:
            self._reopening = False
