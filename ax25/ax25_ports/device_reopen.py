"""
X3b/G1 (PRIO 39): device restart, driver side. The base class (ax25Port.AX25Port) waits with backoff in the
port thread and calls _device_reopen(); the drivers (KISS TCP, KISS serial, AGWPE TCP, AX25 kernel) mix this in.

Rules for a driver:
* _close_handle(final) closes the device handle only. It never touches _loop_is_running (that would end the
  backoff) and can be called any number of times (device is None afterwards).
* close_device() = loop flag off + _close_handle(): the port is closed for good.
* init() raises AX25DeviceFAIL on failure and leaves the loop flag alone. When the first open fails
  (constructor, _start_failed) and a restart is wanted (parm_dev_reconnect, no multi channel slave), the port
  starts as lost (DEVICE_RECONNECTING): PortManager keeps it, the port thread goes straight into the backoff
  (U2c B1: e.g. Direwolf starts after PoPT on a VM boot). Without restart the loop flag goes off as before.
  Failure text: _init_failed(); log lines of init() with _init_log() (DEBUG while restarting, U2c B4).
* _rx()/_tx_device() raise AX25DeviceERROR when the device is gone (EOF, SerialException, send error),
  no inline reinit any more: the port thread restarts the device (or closes the port, parm_dev_reconnect off).
"""
from ax25.ax25Error import AX25DeviceERROR, AX25DeviceFAIL
from ax25.ax25_ports.ax25Port_Classes import DEVICE_RECONNECTING
from cfg.logger_config import logger


class DeviceReopenMixin:
    supports_reconnect = True
    _reopening = False
    _init_error = ''

    def _init_failed(self, text: str):
        """ one line for a failed open: ERROR at start, DEBUG while restarting (the base class logs the
            attempts throttled) """
        self._init_error = text
        if self._reopening or self._reconnect_enabled():
            # restarting, or the first open at start with a restart to follow (U2c B1): the PortManager says it
            # in one WARNING with this text (device_error), the attempts are logged throttled
            logger.debug(text)
        else:
            logger.error(text)

    def _init_log(self, text: str):
        """ INFO line of init(); DEBUG while the port thread restarts the device (one per attempt, U2c B4) """
        if self._reopening:
            logger.debug(text)
        else:
            logger.info(text)

    def _start_failed(self) -> bool:
        """ constructor: the first open failed. True: the port starts in the backoff (restart wanted, U2c B1);
            False: the port does not run """
        if self._reconnect_enabled():
            self._close_handle(final=False)         # no handle; the loop flag stays on for the port thread
            self.device_error = f'start: {self._init_error or "device not reachable"}'
            self._device_lost = True                # _port_loop ends at once, port_tasker -> _reconnect()
            self._device_state = DEVICE_RECONNECTING    # from now on: no TX, PortManager keeps the port
            return True
        self._loop_is_running = False
        self._close_handle(final=True)
        return False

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
