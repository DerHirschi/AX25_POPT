# Foreign protocols: Linux kernel AX.25 (port type AX25-Kernel)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-TNC (TNC>DOKU-7/-9), text DEV-Doku |
| Version | Linux AX.25 network interfaces (e.g. created with `kissattach`) – document 2026-12-22 (VER 2.127.55, G5) |
| Owner | DEV-TNC |
| Code | `ax25/ax25_ports/ax25Port_AX25Kernel.py` (`AX25KernelDEV`), `ax25/ax25_l2/ax25Kiss.py` (`de_kiss_ax25kernel`) |
| Layer | below AX.25 L2: packet socket on a kernel AX.25 interface |
| Tests | `tests/test_device_ports_g0.py`, `tests/test_dev_start_reconnect_u2c.py` |

## Kurzfassung (Deutsch)

Der Port-Typ AX25-Kernel hängt PoPT an ein AX.25-Interface des Linux-Kernels (z. B. `ax0` nach `kissattach`). Das
KISS zum TNC macht der Kernel; PoPT sieht nur Rahmen. Statt root genügt das Recht `CAP_NET_RAW` – nie für
das System-Python, sondern für die eigene Kopie in einem venv mit `--copies`; PoPT läuft als normaler Benutzer.
Einrichten ohne GUI: `--add-port AX25KERNEL,ax0[,NAME]`. Hat das Interface das Rufzeichen einer PoPT-Station, warnt PoPT, weil dann auch der Kernel
antwortet. Was andere Programme auf dem Interface senden, zeigt PoPT ab Werk nur im Monitor.

## 1. How PoPT uses the interface

- **Socket.** PoPT opens a raw packet socket (`AF_PACKET`, all protocols) on the interface. One packet is one
  frame, up to 4096 bytes (EAX.25 and large PacLen). Reads block at most the port loop time; sends have a 0.2 s
  timeout.
- **Rights.** `CAP_NET_RAW` is enough, no root - but never on the system Python: the right applies to every
  program run with that interpreter. A venv only for PoPT with its own copy of the interpreter
  (`python3 -m venv --copies DIR`), `sudo setcap cap_net_raw=ep DIR/bin/python3`, PoPT started as a normal user
  with `DIR/bin/python3` (KOORDINATION R71, test on a test server). A normal venv links to the system interpreter,
  so the right would land there. If the right is missing, the log says this, with the path of the own copy when
  PoPT runs in one.
- **Console.** `--add-port AX25KERNEL,INTERFACE[,NAME]` (the GUI's fields: the interface, second value 0);
  without NAME the short name is the interface, cut to 4 characters (N20, R83). It reads
  the interface call and warns when it equals a PoPT station call (without SSID), notes a missing interface and
  gives the rights hint.
- **Peer window.** The kernel sends with its own MaxFrame (e.g. 7 in a row); PoPT's MaxFrame is only its own
  window, it takes and acknowledges all of them (test `test_ax25_kernel_port_r71`).
- **Interface call.** PoPT reads the 7-byte hardware address of the interface (ioctl `SIOCGIFHWADDR`) and shows it
  as CALL-SSID.
- **Device restart.** As for KISS (`foreign_protocols_kiss.md`, K8/K9).

## 2. PoPT additions and deviations

| # | Topic | PoPT behaviour | Setting / default |
|---|---|---|---|
| L1 | Interface call = PoPT station | One WARNING if the interface call (compared without SSID) belongs to a PoPT station: the kernel answers frames to that call too (takes a SABM or sends DM), so the peer gets two answers on air. Remedy: another call for the interface in `axports`/`kissattach`. | – |
| L2 | Frames of other programs (`PACKET_OUTGOING`, e.g. beacons of `beacon`) | `monitor`: shown in the monitor as sent, nothing else; `ignore`: not shown; `rx`: handled as received, as up to R37. PoPT's own frames never come back to its socket. | `parm_kernel_outgoing` (`monitor`; GUI field in the port window since U4, `gui/settings/port_settings/link_model.py` `KERNEL_FIELD`, schema `cfg/schema/ax25.py`) |
| L3 | No KISS on PoPT's side | The kernel speaks KISS to the TNC. TNC probe, auto-KISS and serial lines do not exist for this port type. KISS parameter bytes go out unescaped (`foreign_protocols_kiss.md`, K2). | – |
| L4 | Frame size | Up to 4096 bytes per packet; before G5 frames were cut. | – |

## 3. Tested peers

| Peer | Version | Date | Result |
|---|---|---|---|
| Linux kernel AX.25 with `kissattach` | – | – | not tested in this document (unit tests with a fake socket only) |

## 4. Open points

- Measurement against a real kernel interface not recorded.

## 5. References

- Linux AX.25 documentation and ax25-tools (`kissattach`, `axports`) (named, not copied).
- `foreign_protocols_kiss.md`, `foreign_protocols_tnc_host.md`.
