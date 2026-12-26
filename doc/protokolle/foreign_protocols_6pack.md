# Foreign protocols: 6PACK (PC–TNC protocol with real-time feedback)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft; content DEV-Plan-Protokoll (PLAN-PROTOKOLL>DOKU-5), text DEV-Doku |
| Version | 6PACK as in the 6PACK protocol description; compared with the Linux 6pack driver (version 6.6 per its code comment) – document 2026-12-21 (ai-dev round 26) |
| Owner | DEV-Plan-Protokoll |
| Code | `ax25/ax25_l2/ax25_6pack.py` (`sixpack_pack` and unpacking, `SixPackLink`: state, checksum, channel access, ring synchronisation); `ax25/ax25_ports/ax25Port_6PACK.py` (`SixPackSerial(DeviceReopenMixin, AX25Port)`: serial port, device restart); `ax25/ax25_ports/device_reopen.py` (`DeviceReopenMixin`) |
| Layer | below AX.25 L2: serial line between PoPT and a TNC with 6PACK firmware |
| Tests | `tests/test_ax25_6pack.py`, `tests/test_ax25_6pack_reconnect.py`, `tests/test_ax25_6pack_pty.py`, `tests/test_gui_port_settings_6pack_u7.py`, `tests/test_core_console_port_6pack.py`; 6PACK cases in `tests/test_ax25_dama_master.py` |

## Kurzfassung (Deutsch)

6PACK ist ein Protokoll zwischen PC und TNC (TNC2 und Kompatible mit 6PACK-Firmware) an einer seriellen Leitung.
Anders als bei KISS meldet der TNC laufend, ob der Kanal belegt ist und wann eine Aussendung endet; den
Kanalzugriff macht deshalb PoPT selbst. PoPT hat dafür einen eigenen Port-Typ 6PACK. Bei der Prüfsumme sendet PoPT
nach der Protokollbeschreibung und nimmt beim Empfang auch die Form des Linux-Treibers an. Ein echter TNC mit
6PACK-Firmware wurde noch nicht getestet.

## 1. 6PACK in short (own words)

- **Link.** Serial line, 8N1. Per the protocol description the serial baud rate should be at least twice the bit
  rate on air.
- **Encoding.** Every 3 data bytes are sent as 4 "6PACKs" (6 bits of payload each). Commands exist for frame start
  and end, error reports (TX underrun, RX overrun, buffer overflow), LEDs, calibration and ring addresses.
- **Checksum.** Per the protocol description the sum of TXD, data, checksum **and channel number** is 0xFF.
- **Difference to KISS.** The TNC continuously reports DCD (channel busy) and the end of every transmission (TX
  counter). Channel access with p-persistence and slot time is therefore done by the host, not by the TNC. The TNC
  ends a transmission if the host stays silent, so the host keeps it awake.

## 2. What PoPT does

- **Port type 6PACK** for TNC2 and compatibles with 6PACK firmware on a serial line.
- **Channel access by PoPT** based on the DCD and end-of-transmission reports of the TNC.
- **Keep-alive.** PoPT keeps the TNC awake with LED commands.
- **Lost feedback.** If the end-of-transmission report does not arrive for 60 s, PoPT resets its TX counter.
- **Synchronisation.** PoPT looks for the TNC with the ring address command (0xE8) and resynchronises when the TNC
  stops answering: every 3 s in synchronous operation, every 5 s while not synchronised.
- **Protection.** Frames larger than about 3300 bytes are discarded. At most 64 frames wait per channel; with
  endless DCD the oldest one is dropped.
- **Device restart** (X3b, U7-1). A lost line (pulled USB adapter, read or write error) is a device loss
  (`AX25DeviceERROR`): the port thread closes the handle without writing to the dead line and opens the device
  again with backoff (`parm_dev_reconnect`, default on; off: the port closes). After the open the ring is set up
  again (LEDs, ring address command), and the receive buffer starts empty.
- **DAMA master.** The real end of transmission is passed to the poll scheduler (see
  `foreign_protocols_ax25.md`, section 4).

## 3. Deviations

| # | Topic | Protocol description / Linux | PoPT does |
|---|---|---|---|
| S1 | Checksum | The protocol description includes the channel number; the Linux 6pack driver leaves it out. On channel 0 both agree | **Sends per the protocol description** and **accepts both forms on receive**. It counts which form matched (statistic `cs_linux`) |
| S2 | Timing | Linux resynchronises after 1.5 s in synchronous operation | PoPT resynchronises after 3 s. The keep-alive command goes out every 0.5 s |
| S3 | Ring of several TNCs | The protocol allows up to 8 TNCs on one ring | **Not available yet.** Several TNCs as one PoPT port per channel (multi-channel) is only a sketch, awaiting approval. Today: one TNC per port; TXD, persistence, slot and full duplex apply to the whole link |

## 4. Configuration keys (port)

The 6PACK port uses the KISS keys of the port:

| Key | Default | Meaning |
|---|---|---|
| `parm_PortParm` | – | (serial device, baud rate) |
| `parm_kiss_TXD` | 30 | TX delay in units of 10 ms |
| `parm_kiss_Pers` | 80 | p-persistence 0–255 |
| `parm_kiss_Slot` | 40 | slot time in units of 10 ms |
| `parm_kiss_F_Duplex` | 0 | full duplex off/on |
| `parm_kiss_channel` | 0 | channel of the TNC |
| `parm_dev_reconnect` | on | reopen the device with backoff after a loss (all device ports) |

## 5. Compatibility

- **Encoding and checksum:** tested against the tables of the protocol description. The Linux checksum form is
  taken from the driver source (read).
- **Real TNC with 6PACK firmware:** **not tested.** Hardware is only available at the user's station.
- **Linux 6pack driver as peer:** not tested. That would not be the usual coupling anyway; 6PACK runs between a PC
  and a TNC, not between two PCs.

## 6. References

- 6PACK protocol description (named, not copied).
- Linux 6pack driver (public source, read; version 6.6 per its code comment).
- `foreign_protocols_kiss.md` (KISS parameters), `foreign_protocols_ax25.md` (DAMA).
