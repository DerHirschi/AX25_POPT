# Foreign protocols: real TNC – detection, auto-KISS, terminal window (no host mode client)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – draft, content DEV-TNC (TNC>DOKU-7/-9), text DEV-Doku |
| Version | TNC firmwares of the TF family (terminal mode) and TAPR-like firmwares (command, converse, transparent mode), as far as PoPT touches them – document 2026-12-22 (VER 2.127.55, PRIO 45a–45d merged in rounds R36–R38) |
| Owner | DEV-TNC |
| Code | `ax25/ax25_ports/tnc_probe.py` (`TncProbe`, `ProbeResult`), `ax25/ax25_ports/ax25Port_KISS.py` (`KISSSerial.init`, `_tnc_probe`), `core/port_manager.py` (`lend_port`, `return_port`), `gui/tnc_term/term_model.py` (`refused_line`), `core/tnc_term_ui_port.py` (R62b facade `tncterm.*`: the terminal window reaches a lent port only through it; admin, local only; a session without read or send for `LEASE_S` = 10 s is ended and the port goes back to PoPT), `gui/tnc_term/remote.py` (window side of the facade), `cfg/constant.py` (`TNC_KISS_CMD`, `TNC_KISS_CMD_END`) |
| Layer | below AX.25 L2: serial line between PoPT and a TNC, before KISS is running |
| Tests | `tests/test_tnc_probe_45a.py`, `tests/test_tnc_auto_kiss_45b.py`, `tests/test_tnc_term_real_45c.py`, `tests/test_kiss_serial_init_r30.py` |

> **Scope.** PoPT is **not** a WA8DED host mode client of a real TNC. A real TNC runs over KISS (port type KISS
> serial). PoPT speaks host mode only as a **server** (TNC2 emulator, see `tnc2_emulator.md`); "watch host mode"
> shows the traffic of that emulator, not of a real TNC. At a real TNC PoPT offers the probe (section 2),
> auto-KISS (section 3) and the terminal window (section 4).

## Kurzfassung (Deutsch)

Hängt ein echter TNC an einem seriellen KISS-Port, kann PoPT beim Öffnen prüfen, in welchem Modus er steht und
welche Firmware er hat (TF oder TAPR-artig). Die Prüfung bringt den TNC nie dazu, auf Funk zu senden: Ein CR
kommt nur an einer nachgewiesenen Befehlszeile. Auf Wunsch schaltet PoPT den TNC danach in KISS; einen Befehl,
den der TNC dauerhaft speichert, sendet es nur mit Zustimmung für diesen Port. Im Terminalfenster kann man einen
Port übernehmen und den TNC von Hand bedienen; danach schalten die KISS-Startbefehle ihn zurück. Einen TNC im
WA8DED-Hostmode erkennt PoPT nicht. Getestet ist alles nur mit Byte-genauen Nachbildungen, nicht an echter
Hardware.

## 1. Background (own words)

- **Modes of a TNC.** Before KISS, a TNC has a text interface. TF firmwares have a terminal mode: text lines go
  out on air, a line that starts with ESC is a command (the TNC echoes `*`). TAPR-like firmwares have a command
  mode with the prompt `cmd:`, a converse mode (each line goes out on air) and a transparent mode (bytes go out
  after a pause). In both families a CR, even on an empty line, sends the line on air in converse or terminal
  mode.
- **Way into KISS.** TF: `ESC @K` (not stored, the TNC is in terminal mode again after power-off). TAPR-like:
  `KISS ON` (stored over power-off), then `RESTART`.
- **Way out of KISS.** The KISS frame `C0 FF C0`.

## 2. TNC probe (PRIO 45a)

Off by default (`parm_tnc_probe`). Port type KISS serial only.

**Rule:** the probe never makes the TNC send a frame. So a CR is sent only after a command line has been proven.

**Time:** after the open, the serial lines (`foreign_protocols_kiss.md`, K10) and the power-on banner read
(1 s), before the KISS start commands. Opening takes about 4 s longer.

**Sequence** (guard 1.2 s, answer wait 0.6 s):

| Step | Sent (hex) | Purpose |
|---|---|---|
| 0 | – | wait 1.2 s of silence (guard) |
| 1 | `03 03 03` | three ^C. A TAPR-like TNC goes from converse mode, or from transparent mode after the guard pattern, to command mode (`cmd:`). A KISS device drops bytes outside frames. A TF in terminal mode keeps them in its input line. |
| 2 | – | wait 1.2 s |
| 3 | `18 1B` | ^X clears the input line (nothing is sent); ESC on an empty line opens a TF command line (echo `*`) |
| 4 | – | wait 0.6 s for an answer |
| 5 | `18` | ^X closes the TF command line again |
| 6 | – | wait 0.6 s |

**Evaluation:**

| Seen | Result | Then sent |
|---|---|---|
| `cmd:` in the banner or in the answers | command mode, TAPR-like | `56 45 52 53 49 4F 4E 0D` (VERSION CR); the first useful answer line is the version |
| answer to ESC ends with `*` | terminal mode, TF | `1B 56 0D` (ESC V CR); the answer is the version |
| nothing of the above | silent: KISS device, TF with echo off, or dead line (not told apart) | nothing, no CR |

A TAPR-like TNC that is already in command mode says nothing to ^C; then the `cmd:` in its banner is the proof.

**Option "version also in KISS mode"** (`parm_tnc_probe_kiss_exit`, off), only after the result "silent":

1. Send `C0 FF C0` (leave KISS), run the probe again.
2. If something answers now, PoPT sends the TNC back its own way: TF `1B 40 4B 0D` (ESC @K CR, not stored);
   TAPR-like `52 45 53 54 41 52 54 0D` (RESTART CR; its stored KISS setting brings it back).
3. Check: wait 1.2 s, send `03 03 03`, wait 1.2 s. KISS counts as confirmed if no new `cmd:` came and the line
   is silent afterwards.
4. Check failed: WARNING that the TNC did not go back into KISS. No second try; the KISS start commands of the
   port follow anyway.
5. Nothing answers after `C0 FF C0`: a KISS-only device, nothing to undo.

**All bytes the probe can send:** ^C, ^X, ESC; VERSION CR or ESC V CR only on a proven command line; with the
option also `C0 FF C0`, ESC @K CR and RESTART CR. None of them changes a stored TNC setting (EEPROM, battery
RAM).

**Result:** one INFO line in the log, e.g. "TNC probe: terminal, TF, 2.7b" (example values). In the port
settings it is shown as "Last found", kept in memory only, not in the configuration. Banner and version are cut
to 80 printable characters.

**Limits** (also in the tooltip):

- A TNC left in WA8DED host mode is not recognised. Its parser takes the probe bytes as the start of a block,
  as it takes the KISS start commands. See section 5.
- A TAPR-like TNC in transparent mode with a COMMAND character other than ^C would send the ^C bytes on air.
  The probe is meant for factory settings.

## 3. Auto-KISS with consent (PRIO 45b)

Off by default (`parm_tnc_auto_kiss`); needs the probe. Only when the probe found command or terminal mode and the
TNC is not already back in KISS.

| Firmware | PoPT sends | Stored in the TNC? |
|---|---|---|
| TF | `1B 40 4B 0D` (ESC @K CR), then the check of section 2 | no; after power-off the TNC is in terminal mode again |
| TAPR-like | `4B 49 53 53 20 4F 4E 0D` (KISS ON CR), wait 0.6 s, RESTART CR, then the check | yes: only with the consent for this port (`parm_tnc_store_ok`, set in the port settings after a question) |

Without consent PoPT sends nothing to a TAPR-like TNC and logs a WARNING that names the consent.

Outcome in the probe log line: auto KISS `kiss` (done and checked), `failed` (WARNING that the TNC did not go into
KISS) or `consent` (nothing sent). If the TNC stays in command or terminal mode and the port sends no KISS start
commands, PoPT warns that no frames will arrive.

## 4. Terminal window at a real TNC (PRIO 45c/45d)

Operation of the window is in the user documentation. On the line:

**Take over:**

1. The links of the port (and of its multi-channel slaves) are ended cleanly.
2. The KISS end commands go to the TNC (`parm_kiss_end_cmd`, default `C0 FF C0`).
3. PoPT closes the device; the window opens the same serial port with the same settings.

**Give back** (disconnect, close the window, line lost):

1. The window closes the serial port.
2. After 1 s PoPT opens the port again; its start commands (default `1B 40 4B 0D`) switch the TNC back to KISS.

**Refused in the window**, also at a real TNC: ESC lines starting with `JHOST` and a non-zero number (the TNC
would go into host mode, which PoPT does not speak as a client) and ESC `@K` (KISS; the window would then only
see frame bytes). Every ESC part of a line is checked.

**Note:** a line without ESC really goes out on air at a TNC in converse or terminal mode.

## 5. PoPT additions and deviations, error cases

| # | Case | PoPT behaviour | Setting / default | Code |
|---|---|---|---|---|
| T1 | Probe never transmits | No CR without a proven command line; guard pattern instead of an empty line | `parm_tnc_probe` (off) | `tnc_probe.py` |
| T2 | Version from a TNC in KISS | Leaves KISS with `C0 FF C0`, goes back the firmware's own way, checks; nothing stored | `parm_tnc_probe_kiss_exit` (off) | `TncProbe.run_kiss_exit` |
| T3 | Stored commands | `KISS ON` only with consent per port | `parm_tnc_auto_kiss`, `parm_tnc_store_ok` (off) | `TncProbe.auto_kiss` |
| T4 | Open fails (device missing or busy) | Device restart (`foreign_protocols_kiss.md`, K8/K9); the port can be chosen in the terminal window as "stopped" | `parm_dev_reconnect` (on) | `device_reopen.py`, `port_manager._lend_stopped` |
| T5 | TNC hangs in WA8DED host mode (e.g. after another program crashed) | Not recognised. By hand: take over the stopped port in the terminal window, get the TNC out of host mode (TNC manual), close the window; PoPT starts the port with the KISS start commands | – | `port_manager.lend_port`, `return_port` |
| T6 | TNC in command or terminal mode instead of KISS | With probe: log line; with auto-KISS: back to KISS; without start commands: WARNING "no frames will arrive" | – | `KISSSerial._tnc_probe` |
| T7 | Way back into KISS failed (T2) | WARNING, no second try, the KISS start commands follow | – | `KISSSerial._tnc_probe` |
| T8 | Line lost in operation (USB unplugged) | Device lost, restart; nothing more is written to the dead line (no KISS end command) | – | `KISSSerial._close_handle` |
| T9 | Port cannot be opened after the window gave it back | Message `Port <n> could not be opened again. PoPT keeps trying with pauses if the device restart is on.` (key `t2e_term_return_failed`), then further attempts with the device backoff (if on) | `parm_dev_reconnect` (on) | `port_manager.return_port` |

## 6. Tested peers

| Peer | Firmware / version | Date | Result |
|---|---|---|---|
| KISS device (byte-exact fake) | – | 2026-12-22 | ok: result silent, nothing to undo |
| TNC with TF firmware, terminal mode, echo on and off (byte-exact fake) | – | 2026-12-22 | ok: echo on → terminal/TF with version; echo off → silent |
| TAPR-like TNC in command, converse and transparent mode (byte-exact fake) | – | 2026-12-22 | ok |
| Any real TNC | – | – | **not tested**: tested with fakes, not yet confirmed on real hardware |

## 7. Open points

- No test at real hardware yet (TF, TAPR-like, KISS-only TNC).
- A TNC in WA8DED host mode is not detected (T5); recovery is manual.
- TAPR-like TNCs with a changed COMMAND character are not supported by the probe.
- "Silent" does not tell a KISS device, a TF with echo off and a dead line apart.

## 8. References

- TF and TAPR TNC2 firmware manuals (named, not copied).
- `foreign_protocols_kiss.md` (KISS, device restart K8/K9, serial lines K10), `tnc2_emulator.md` (PoPT as host
  mode server), `foreign_protocols_ax25_kernel.md` (kernel port: no probe).
