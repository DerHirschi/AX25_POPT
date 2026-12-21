# Foreign protocols: KISS over TCP and Dire Wolf

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-Direwolf (DIREWOLF>DOKU-2), text DEV-Doku; codec part reviewed by DEV-TNC (TNC>DOKU-6) |
| Version | KISS (1987) with SMACK 1.0 and KISS-FCS as options; Dire Wolf KISS TCP / AGW interface as documented by Dire Wolf – document 2026-12-21 (round 27) |
| Owner | KISS codec and drivers: DEV-TNC / DEV-AX25; Dire Wolf management: DEV-Direwolf |
| Code | `ax25/ax25_l2/ax25Kiss.py` (codec, parameter frames, SMACK, FCS), `ax25/ax25_ports/ax25Port_KISS.py` (`KissTCP`, `KISSSerial`), `ax25/ax25_ports/ax25Port_MultiCH_TNC.py` (several channels), `core/ext_process/direwolf.py`, `core/ext_process/direwolf_conf.py`, `core/ext_process/port_link.py`, `core/ext_process/port_relink.py` |
| Layer | below AX.25 L2: byte stream (TCP or serial line) between PoPT and a TNC/modem |
| Tests | `tests/test_ax25_kiss_characterization.py`, `tests/test_ax25_kiss_stream_rx.py`, `tests/test_ax25_portgroup_kisstcp.py`, `tests/test_ext_process_dw_kiss.py`, `tests/test_direwolf_conf.py`, `tests/test_ext_process_relink.py` |

> **No capture against a real Dire Wolf yet.** PoPT never starts Dire Wolf in its tests. They use a fake
> program (`tests/ext_process_fake.py --kiss`) that behaves like the Dire Wolf KISS TCP server: a few client
> places, closing the connection. Statements about Dire Wolf below mean **"per Dire Wolf documentation, not
> measured"**. The KISS codec is tested against fake TNCs and byte-exact characterisation tests.

## Kurzfassung (Deutsch)

KISS ist das einfache Rahmenformat zwischen Rechner und TNC: Jedes AX.25-Paket steht zwischen zwei `FEND`-Bytes,
davor ein Befehlsbyte. Dessen obere vier Bits sind der Kanal, die unteren der Befehl (0 = Daten, 1–5 = Parameter).
Über TCP (z. B. Dire Wolf, Port 8001) läuft genau derselbe Bytestrom, ohne weitere Hülle.

PoPT folgt KISS. Die Abweichungen und Zusätze stehen in Abschnitt 3:
* PoPT sendet die KISS-Parameter beim Verbinden (abschaltbar) und begrenzt sie auf 0–255.
* SMACK und KISS-FCS sind wählbar.
* Mehrere Kanäle eines TNC laufen über Master/Slave-Ports.
* Bei einem von PoPT verwalteten Dire Wolf erzeugt PoPT auf Wunsch die `direwolf.conf`: ein Kanal, AGW aus,
  Zeitwerte aus den KISS-Einstellungen des Ports.
* Der Port folgt der Instanz, wenn sie neu startet.

Dire Wolf selbst wurde noch nicht gemessen, nur ein Fake.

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
* **Dire Wolf KISS TCP server:** default port 8001 (`KISSPORT`). Several clients may connect at once; Dire Wolf
  takes only a small number of them (default 3, per its documentation). A received frame goes to all
  clients, and each client may send.
* **Channels:** Dire Wolf maps the high nibble of the command byte to its radio channels (`CHANNEL 0`,
  `CHANNEL 1` with a stereo sound card, more with a second card).
* **Parameters:** Dire Wolf takes TXDELAY, persistence, SLOTTIME, TXTAIL and full duplex from the KISS client
  at run time. These override the values from `direwolf.conf` for that channel.
* **Not used by Dire Wolf on KISS TCP:** SMACK and KISS-FCS. Dire Wolf checks the FCS itself on the radio side.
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
| K7 | Start and end commands | Optional init/end byte strings (e.g. a TNC2 KISS-on sequence); not needed for Dire Wolf. | `parm_kiss_send_init/close`, `parm_kiss_init_cmd/end_cmd` | `ax25Kiss.py` |
| K8 | Device lost (TCP end, USB unplugged) | From round 28: PoPT reopens the device itself, backoff 1-2-5-10-30 s. | `parm_dev_reconnect` (on), `parm_dev_backoff_max` (30) | port drivers |

### Dire Wolf managed by PoPT ("Direwolf port")

| # | Topic | PoPT behaviour | Code |
|---|---|---|---|
| D1 | Port type | "Direwolf" in the port settings = a KISS TCP port plus a managed instance (`parm_ext_instance`). PoPT starts Dire Wolf itself, without a shell (`direwolf -c <conf> -t 0`). | `direwolf.py`, `port_link.py` |
| D2 | Ready | PoPT waits until the KISS port accepts TCP connections, then opens the port. | `manager.py` `tcp_probe`, `port_link.ensure_ready` |
| D3 | Generated `direwolf.conf` (optional) | One channel (`ACHANNELS 1`, `CHANNEL 0`). `KISSPORT` = the TCP port of the PoPT port, `AGWPORT 0` (off), `MYCALL` = first station call of the port. Nothing that transmits on its own: no digipeater, beacon or IGate. PTT default none (VOX). A file not written by PoPT is never overwritten. | `direwolf_conf.py` |
| D4 | One source for timing | In the generated conf, TXDELAY, PERSIST, SLOTTIME, TXTAIL and FULLDUP come from the KISS settings of the port. K1 sends the same values, so conf and KISS agree. DWAIT has no KISS parameter and stays in the conf. **From round 28.** | `direwolf_conf.port_kiss_values` |
| D5 | Dire Wolf restarts | When the instance runs again, the port reconnects. Today `port_relink` reinitialises the port. With the driver reconnect (K8) the port only skips its backoff (`reconnect_now()`). **From round 28.** | `port_relink.py` |
| D6 | Client places | Every reconnect closes the old connection first, so PoPT never uses more than one of Dire Wolf's client places per port (tested with the fake, one place). | `tests/test_ext_process_dw_kiss.py` |
| D7 | Leftover Dire Wolf | If a Dire Wolf from an earlier PoPT run still holds the port, PoPT shows it as "foreign" and connects to it. PoPT ends it only on a local, confirmed request (PID, start time and program are checked again). | `pidfile.py`, `manager.end_leftover` |

## 4. Open points

* Capture against a real Dire Wolf (1.6/1.7): parameter echo, client limit, behaviour on `KISSPORT` restart.
* Several Dire Wolf channels on one instance – only a sketch, not released.
