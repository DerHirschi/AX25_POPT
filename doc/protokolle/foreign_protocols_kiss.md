# Foreign protocols: KISS over TCP and Dire Wolf

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-Direwolf (DIREWOLF>DOKU-2/-3), text DEV-Doku; codec part reviewed by DEV-TNC (TNC>DOKU-6); device additions K7–K11 content DEV-TNC (TNC>DOKU-7/-9) |
| Version | KISS (1987) with SMACK 1.0 and KISS-FCS as options; Dire Wolf KISS TCP / AGW interface as documented by Dire Wolf – document 2026-12-21 (round 27; Dire Wolf measurements, `KISSPORT 0` and start order: VER 2.127.55); device additions K7–K11: 2026-12-22, VER 2.127.55 |
| Owner | KISS codec and drivers: DEV-TNC / DEV-AX25; Dire Wolf management: DEV-Direwolf |
| Code | `ax25/ax25_l2/ax25Kiss.py` (codec, parameter frames, SMACK, FCS), `ax25/ax25_ports/ax25Port_KISS.py` (`KissTCP`, `KISSSerial`), `ax25/ax25_ports/ax25Port_MultiCH_TNC.py` (several channels), `core/ext_process/direwolf.py`, `core/ext_process/direwolf_gen.py` (conf builder `build_conf`, `port_kiss_values`, instance config), `core/ext_process/direwolf_conf.py` (writes the file; re-exports the `direwolf_gen` names), `core/ext_process/port_link.py`, `core/ext_process/port_relink.py`, `ax25/ax25_ports/device_reopen.py` and `ax25/ax25_ports/ax25Port.py` (device restart), `cfg/default_config.py` (`PORT_TYPE_DEFAULTS`) |
| Layer | below AX.25 L2: byte stream (TCP or serial line) between PoPT and a TNC/modem |
| Tests | `tests/test_ax25_kiss_characterization.py`, `tests/test_ax25_kiss_stream_rx.py`, `tests/test_ax25_portgroup_kisstcp.py`, `tests/test_ext_process_dw_kiss.py`, `tests/test_direwolf_conf.py`, `tests/test_ext_process_relink.py`, `tests/test_device_reconnect_g1.py`, `tests/test_dev_start_reconnect_u2c.py`, `tests/test_serial_lines_g2.py`, `tests/test_port_type_defaults_u2c.py` |

> **Tests and measurements.** Most unit tests use a fake program (`tests/ext_process_fake.py --kiss`) and a
> KISS server inside the test process; a few start a real Dire Wolf when it is installed (audio "null", no PTT,
> e.g. `tests/test_direwolf_start_faults.py`). In addition DEV-Direwolf
> measured by hand against a real **Dire Wolf 1.7** on 2026-12-21: local, audio "null", no PTT, nothing
> transmitted. Statements marked **measured** refer to this. **Dire Wolf 1.6** was measured on 2026-12-22 for the
> start faults only (table below); those are not measured with 1.7. Other
> statements about Dire Wolf mean "per Dire Wolf documentation". The KISS codec is tested against fake TNCs and
> byte-exact characterisation tests.

### Tested peers

| Peer | Version | Date | Result |
|---|---|---|---|
| Dire Wolf, KISS TCP, started by PoPT (Direwolf port) | 1.7 | 2026-12-21 | ok: connect, KISS parameters, restart, kill, frames |
| Dire Wolf, KISS TCP, started outside PoPT (own conf) | 1.7 | 2026-12-21 | ok, with the client place limit (D10) |
| Dire Wolf, started by PoPT: start faults | 1.6 | 2026-12-22 | measured on three hosts: without a readable conf it runs with its defaults (default sound card, AGW 8000 and KISS 8001 on all interfaces); a KISSPORT above 49151 silently becomes 8001; a taken KISS port leaves it running without KISS; a missing sound card ends it after about 5 s (exit code 1); quick restart and SIGTERM ok. PoPT handles all of them from VER 2.127.x (changelog) |
| Dire Wolf with several channels on one instance | – | – | not tested (code only) |
| Dire Wolf with `-p` (virtual KISS TNC on a pty), port type KISS serial | 1.6, 1.7 | 2026-12-22 | ok: device `/tmp/kisstnc`, reopen and KISS parameters after a Dire Wolf restart (D11) |
| TNC with KISS firmware on a serial line (K8–K11) | – | 2026-12-22 | tested with byte-exact fakes only; not yet confirmed on real hardware |

## Kurzfassung (Deutsch)

KISS ist das einfache Rahmenformat zwischen Rechner und TNC: Jedes AX.25-Paket steht zwischen zwei `FEND`-Bytes,
davor ein Befehlsbyte. Dessen obere vier Bits sind der Kanal, die unteren der Befehl (0 = Daten, 1–5 = Parameter).
Über TCP (z. B. Dire Wolf, Port 8001) läuft genau derselbe Bytestrom, ohne weitere Hülle. Gemessen ist nur Dire Wolf 1.7; ab 2.127.55 ist die Startreihenfolge egal, und die erzeugte conf schließt den Standardport mit `KISSPORT 0`.

PoPT folgt KISS. Die Abweichungen und Zusätze stehen in Abschnitt 3:
* PoPT sendet die KISS-Parameter beim Verbinden (abschaltbar) und begrenzt sie auf 0–255.
* SMACK und KISS-FCS sind wählbar.
* Mehrere Kanäle eines TNC laufen über Master/Slave-Ports.
* Bei einem von PoPT verwalteten Dire Wolf erzeugt PoPT auf Wunsch die `direwolf.conf`: ein Kanal, AGW aus,
  Zeitwerte aus den KISS-Einstellungen des Ports.
* Der Port folgt der Instanz, wenn sie neu startet.
* Fehlt das Gerät oder bricht es weg, öffnet PoPT es immer wieder mit wachsender Pause (K8, K9).
* Am seriellen TNC setzt PoPT DTR, RTS und XON/XOFF nur auf Wunsch (K10, unter macOS immer).
* Dire Wolf mit `-p` (nur Linux): im Port KISS seriell `/tmp/kisstnc` als Gerät eintragen, nicht `/dev/pts/<n>` – die Nummer wechselt bei jedem Start (D11).
* Erkennung und Auto-KISS eines echten TNC stehen in `foreign_protocols_tnc_host.md` (K11).

Gemessen ist Dire Wolf 1.7 (von Hand, 21.12.2026); Dire Wolf 1.6 nur für die Startfehler (22.12.2026). Die meisten Unit-Tests nutzen einen Fake.

## 1. KISS framing (own words)

| Byte | Name | Meaning |
|---|---|---|
| `0xC0` | FEND | frame start and end; several FENDs in a row are allowed (empty frames are ignored) |
| `0xDB` | FESC | escape |
| `0xDC` | TFEND | after FESC: stands for a `0xC0` in the data |
| `0xDD` | TFESC | after FESC: stands for a `0xDB` in the data |

Frame: `FEND`, command byte, data (escaped), `FEND`. There is no checksum in plain KISS.

Command byte: high nibble = port/channel of the TNC (0–15), low nibble = command:

| Low nibble | Command | Data |
|---|---|---|
| 0 | data frame | AX.25 frame without flags and FCS |
| 1 | TXDELAY | 1 byte, units of 10 ms |
| 2 | persistence P | 1 byte, p = (P + 1) / 256 |
| 3 | SLOTTIME | 1 byte, units of 10 ms |
| 4 | TXTAIL | 1 byte, units of 10 ms (old, many TNCs ignore it) |
| 5 | full duplex | 1 byte, 0 = half, else full |
| 6 | SetHardware | TNC specific; PoPT never sends it |
| `0xFF` (whole byte) | leave KISS mode | no data |

Example (channel 0, TXDELAY 30 = 300 ms): `C0 01 1E C0`. Example (channel 1, data): `C0 10 <frame> C0`.

### Extensions PoPT understands

* **SMACK 1.0**: the top bit of the command byte (`0x80`) marks a data frame with a CRC16
  appended (polynomial x^16+x^15+x^2+1, reflected, initial value 0, low byte first). The CRC covers the command
  byte and the data; it is appended before KISS escaping. A SMACK TNC switches to
  SMACK when it receives such a frame from the host.
* **KISS-FCS**: some TNCs append the AX.25 FCS (CRC-CCITT, X.25) to received data frames. With `on`, PoPT also
  appends it when sending; the CRC then covers the command byte too. `auto` switches to `on` after matching CRCs.

## 2. KISS over TCP and Dire Wolf

* **Transport:** KISS over TCP is the same byte stream as on a serial line. TCP adds no length field and no
  envelope. A TCP segment may hold part of a frame or several frames; the receiver reassembles them at FEND.
* **Dire Wolf KISS TCP server:** default port 8001 (`KISSPORT`), always on all network interfaces. Several
  clients may connect at once; Dire Wolf 1.7 takes 3 of them (measured). A received frame goes to all
  clients, and each client may send.
* **Channels:** Dire Wolf maps the high nibble of the command byte to its radio channels (`CHANNEL 0`,
  `CHANNEL 1` with a stereo sound card, more with a second card).
* **Parameters:** Dire Wolf takes TXDELAY, persistence, SLOTTIME, TXTAIL and full duplex from the KISS client
  at run time. These override the values from `direwolf.conf` for that channel.
* **Not used by Dire Wolf on KISS TCP:** SMACK and KISS-FCS. Dire Wolf checks the FCS itself on the radio side.
* **Dire Wolf as a virtual serial TNC (Linux, D11):** started with `-p`, Dire Wolf creates a pseudo terminal
  and a symbolic link `/tmp/kisstnc` to it. The number of the pseudo terminal (`/dev/pts/<n>`) changes on every
  Dire Wolf start; the link is created again each time. In the PoPT port (type KISS serial) enter
  `/tmp/kisstnc` as the device, not `/dev/pts/<n>`. The baud rate does not matter on a pseudo terminal. After a
  Dire Wolf restart PoPT reopens the device itself (K8) and sends the KISS parameters again (**measured**,
  Dire Wolf 1.6 and 1.7, round 41). Limits: Linux only (on Windows use KISS TCP or a virtual COM pair);
  `/tmp/kisstnc` exists once per computer, so two Dire Wolf instances with `-p` overwrite each other's link –
  use KISS TCP for the second one.
* **AGW interface:** default port 8000 (`AGWPORT`), its own frame format. It is documented separately with the
  AGWPE port.

## 3. PoPT additions and deviations

| # | Topic | PoPT behaviour | Setting / default | Code |
|---|---|---|---|---|
| K1 | Parameters on connect | After connecting, PoPT sends TXDELAY, P, SLOTTIME, TXTAIL and full duplex of the port, then data. With Dire Wolf this sets the timing of the channel. | `parm_set_kiss_param` (on), values `parm_kiss_TXD/Pers/Slot/Tail/F_Duplex` (30/80/40/15/0) | `ax25Kiss.py` `set_all_parameter`, `ax25Port_KISS.py` |
| K2 | Range of parameters | Values are clamped to 0–255 with a warning (no crash). FEND/FESC inside a value are escaped (e.g. P = 192); on the port type AX25-Kernel they go out unescaped, because the kernel (mkiss) escapes itself. Round 27. | – | `ax25Kiss.py` |
| K3 | SMACK | `auto` (default): switches to SMACK only after a valid SMACK frame from the TNC. `on`: PoPT starts SMACK. `off`: PoPT never sends with CRC (SMACK frames from the TNC are still accepted after the CRC check). Round 27; from round 28 a new device after a reconnect starts SMACK again as set. | `parm_kiss_smack` (`auto`) | `ax25Kiss.py` |
| K4 | KISS-FCS | `off` (default, as Dire Wolf), `on`, `auto` (detects matching CRCs). The key is not in the default port config yet, so it cannot be set. | `parm_kiss_fcs_mode` (`off`) | `ax25Kiss.py` |
| K5 | Several channels of one TNC | One PoPT port per channel: a master port owns the device, slave ports use its connection and their own channel nibble. | `parm_kiss_multi_ch`, `parm_kiss_multi_master`, `parm_kiss_channel` | `ax25Port_MultiCH_TNC.py` |
| K6 | Frames of a foreign channel | A frame for a channel no PoPT port uses no longer changes the channel PoPT sends its parameters to. Such frames, undecodable frames (command byte ≥ 0x80 without SMACK) and unknown frames are logged once per minute per port and reason as WARNING with their length; the raw frame appears only shortened at DEBUG. Round 27. | – | `ax25Kiss.py` |
| K7 | Start and end commands | Optional init/end byte strings; default init `1B 40 4B 0D` (ESC @K CR, TF KISS on), default end `C0 FF C0`. Never needed for Dire Wolf; on Dire Wolf and sound modems the init bytes arrive as garbage before the first frame. Dire Wolf 1.7 answers the init with a command-line reply that PoPT drops as non-KISS (only a log line, measured). From VER 2.127.55 new KISS TCP ports are created with the init off; saved ports keep their setting. The default applies when the type KISS TCP is chosen for a new port; all other port types keep init on. The same type defaults (R42) set the TX confirmation `parm_tx_confirm` to `'ptt'` for new KISS TCP and KISS serial ports (see `TX_BESTAETIGUNG.md`). | `parm_kiss_send_init/close` (KISS TCP, new ports: off), `parm_kiss_init_cmd/end_cmd`, `parm_tx_confirm` (KISS TCP and KISS serial, new ports: `'ptt'`) | `ax25Kiss.py`, `cfg/default_config.py` `PORT_TYPE_DEFAULTS` |
| K8 | Device lost (TCP end, USB unplugged) | From round 28: PoPT reopens the device itself. Applies to all device ports: KISS TCP, KISS serial, Direwolf, AGWPE TCP, AX25-Kernel, AXIP, 6PACK. Backoff 1, 2, 5, 10, 30 s, capped by `parm_dev_backoff_max`; the number of attempts is unlimited. The port counts as "reconnecting", not as failed; the port settings show the attempt number. Existing links stay. Frames to send during the pause are dropped, no backlog is sent later (AX.25 L2 repeats itself). After a loss nothing is written to the dead line (no KISS end command). Multi-channel slaves follow their master. Port loop errors: 100 unexpected errors in a row over at least 10 s count as a device loss; a new failure within 300 s starts the backoff one step further on. With `parm_dev_reconnect` off the port ends as failed (`DEVICE_FAILED`). Log: one line per state change (lost, back); in between "device still not reachable (n attempts)" at most once per hour. | `parm_dev_reconnect` (on), `parm_dev_backoff_max` (30) | port drivers |
| K9 | Device missing at start | From VER 2.127.55: if the first open fails and K8 is on, the port starts as "lost" and goes into the same backoff. While the device is missing nothing is sent; queued UI, digi and RX-echo frames are dropped, so nothing piles up. Log: one WARNING "device lost (start …)", later "device back", no ERROR. Before 2.127.55 such a port stayed off until restarted by hand. Channel ports of a multi-channel master follow as soon as the master has its device. | `parm_dev_reconnect` (on) | `device_reopen.py` `_start_failed`, `core/port_manager.py` |
| K10 | Serial lines (KISS serial) | Stored DTR, RTS and XON/XOFF. On macOS PoPT always sets them (as before). On other systems only with `parm_serial_apply_lines`; otherwise the pyserial defaults apply, as before. They are set after every open (also after a restart, K8) and before the power-on banner is read. Log: one INFO line "Serial lines: DTR 1, RTS 1, XON/XOFF 0". | `parm_serial_dtr` (on), `parm_serial_rts` (on), `parm_serial_xonxoff` (off), `parm_serial_apply_lines` (off) | `ax25Port_KISS.py` `KISSSerial._apply_serial_lines` |
| K11 | Real TNC on a serial port | Optional probe of mode and firmware after the banner read and before the KISS start commands, optional switch to KISS. Details, bytes and limits: `foreign_protocols_tnc_host.md`. Not on the port type AX25-Kernel (the kernel speaks KISS to the TNC, see `foreign_protocols_ax25_kernel.md`). | `parm_tnc_probe`, `parm_tnc_probe_kiss_exit`, `parm_tnc_auto_kiss`, `parm_tnc_store_ok` (all off) | `tnc_probe.py`, `ax25Port_KISS.py` |

### Dire Wolf managed by PoPT ("Direwolf port")

| # | Topic | PoPT behaviour | Code |
|---|---|---|---|
| D1 | Port type | "Direwolf" in the port settings = a KISS TCP port plus a managed instance (`parm_ext_instance`). PoPT starts Dire Wolf itself, without a shell (`direwolf -c <conf> -t 0`). | `direwolf.py`, `port_link.py` |
| D2 | Ready | PoPT waits until the KISS port accepts TCP connections, then opens the port. | `manager.py` `tcp_probe`, `port_link.ensure_ready` |
| D3 | Generated `direwolf.conf` (optional) | One channel (`ACHANNELS 1`, `CHANNEL 0`). First `KISSPORT 0`, then `KISSPORT` = the TCP port of the PoPT port (e.g. `KISSPORT 10097`): Dire Wolf 1.7 otherwise keeps its default port 8001 open as well, on all interfaces, and anyone on the network could transmit through it (measured; from VER 2.127.55). Own conf: put `KISSPORT 0` before your port in the same way and limit the port to the host with a firewall. `AGWPORT 0` (off), `MYCALL` = first station call of the port. Nothing that transmits on its own: no digipeater, beacon or IGate. PTT default none (VOX). A file not written by PoPT is never overwritten. | `direwolf_gen.py` `build_conf` (written by `direwolf_conf.py` `write_conf`) |
| D4 | One source for timing | In the generated conf, TXDELAY, PERSIST, SLOTTIME, TXTAIL and FULLDUP come from the KISS settings of the port. K1 sends the same values, so conf and KISS agree. DWAIT has no KISS parameter and stays in the conf. **From round 28.** | `direwolf_gen.port_kiss_values` (re-exported by `direwolf_conf`) |
| D5 | Dire Wolf restarts | When the instance runs again, the port skips its backoff and reconnects at once (`reconnect_now()`, driver reconnect K8). | `port_relink.py` |
| D6 | Client places | Every reconnect closes the old connection first, so PoPT never uses more than one of Dire Wolf's client places per port (tested with the fake, one place; measured against Dire Wolf 1.7: no connection left after 20 reconnects, D9). | `tests/test_ext_process_dw_kiss.py` |
| D8 | Start order | Direwolf port: PoPT starts Dire Wolf and opens the port only when the KISS port answers (at most `ready_timeout`). KISS TCP port to a Dire Wolf started outside PoPT: start order does not matter from VER 2.127.55 (K9). Measured: port connected 7.5 s after Dire Wolf started. | `port_link.ensure_ready`, `device_reopen.py` |
| D7 | Leftover Dire Wolf | If a Dire Wolf from an earlier PoPT run still holds the port, PoPT shows it as "foreign" and connects to it. PoPT ends it only on a local, confirmed request (PID, start time and program are checked again). | `pidfile.py`, `manager.end_leftover` |

### Long-run behaviour (measured, Dire Wolf 1.7 and test server)

| # | Case | Behaviour |
|---|---|---|
| D9 | Peer ends the TCP connection, 20 times in a row | reconnected each time, worst case 1.1 s; no open files or threads left |
| D9 | Dire Wolf ended with SIGTERM or SIGKILL, restarted 3 s later | detected, reconnected after 5 s, KISS parameters sent again |
| D9 | Peer gone for 150 s | backoff up to 30 s; reconnected 18 s after it came back; warning at most once per minute |
| D9 | Frames split across TCP segments (one per segment, all in one, 7 bytes, single bytes, runs of FEND) | all frames correct (also `TestKissTcpLongRun`) |
| D10 | Client places: Dire Wolf 1.7 has 3 KISS client places. If all are taken or the process hangs, the connect waits in the kernel. PoPT shows the port as running and buffers. | When a place becomes free, everything buffered arrives; when the process dies, PoPT reconnects (both measured). KISS has no ping, so a half-open connection cannot be detected. Recommendation: at most 2 other KISS clients next to PoPT. |

## 4. Open points

* Dire Wolf 1.6: only the start faults measured. The start faults are not measured with Dire Wolf 1.7.
* Several channels on one Dire Wolf instance: code exists, not measured.
* KISS parameters: Dire Wolf confirms nothing; PoPT only sees that it can send. Not checkable.
* Frames over 4096 bytes: the length limit applies per received chunk; memory stays bounded.
* A half-open connection (process hangs) is not detectable (D10).
* K8–K11 at a real serial TNC: only byte-exact fakes so far.
