# PoPT TNC2 emulator (TF 2.7 terminal, WA8DED host mode, KISS)

| | |
|---|---|
| Status | stable (in ai-dev since round 19; INTERN since round 24) – draft, reviewed by DEV-TNC (TNC>DOKU-4/-5), text DEV-Doku |
| Version | no own wire version; version text `PoPT TNC2-EMU <VER> (TF2.7 compatible)` – document 2026-12-21 (feature/tnc @ 4e632573) |
| Owner | DEV-TNC |
| Code | `ax25/ax25_ports/ax25Port_TNC2EMU.py`, `ax25/ax25_ports/tnc_emu/*` (`session.py`, `commands.py`, `hostmode.py`, `monitor.py`, `kissmode.py`, `transport.py`, `core_adapter.py`, `tfparse.py`, `tf_text.py`, `config.py`, `adapter.py`, `channels.py`, `tapr.py` (TAPR command interface), `hosttap.py` (read-only tap of the host mode traffic for the TNC terminal window), `setup.py` (`add_tnc2emu_port`, port set-up without GUI), `host_const.py`, `emu_const.py` (constants without the emulator classes)), `ax25/ax25_ports/ax25Port_Intern.py` |
| Tests | `tests/test_tnc_emu_*.py` (34 files) |
| Layer | serial-like byte stream over TCP (127.0.0.1), a PTY or a serial line; terminal mode, WA8DED host mode (incl. XHOST), KISS after `ESC @K`, TAPR command interface |
| Full specification | `doc/specs/tnc_emu_spec.txt` (German, 673 lines): command set, block format, monitor, test plan. This file adds the English summary and the list of deliberate deviations. |

## Kurzfassung (Deutsch)

Der Port-Typ TNC2-EMU spielt für ein angeschlossenes Programm (Terminal, Node-Software, Mailbox) einen TNC2 mit
TheFirmware 2.7: Terminalmodus, WA8DED-Hostmode und KISS. Die AX.25-Schicht ist aber PoPT selbst. Was in TF die
Hardware oder die eigene L2 regelt (Uhr, T1, Puffer, Funkparameter, Digi), bestimmt im Emulator PoPT. Dazu kommen
Schutzregeln, weil der Emulator an einem Netzwerk-Socket hängt: ab Werk nur 127.0.0.1, Rufzeichen nur aus einer
Freigabeliste, Funkparameter nur virtuell, KISS mit Absenderfilter. Befehle, Meldungstexte und das Blockformat
folgen TF 2.7; die bewussten Abweichungen stehen unten.

## 1. Purpose

Let existing packet radio programs that expect a TNC2 with TF 2.7 work through PoPT, sharing PoPT's radio ports
with all other PoPT connections. PoPT plays the TNC; the program keeps its own user interface.

## 2. Frame format

Unchanged from TF 2.7 and WA8DED host mode (see `doc/specs/tnc_emu_spec.txt` §4–9). Command set, error messages
(INVALID COMMAND/VALUE/CALLSIGN, TNC BUSY …), status texts (CONNECTED to/fm, DISCONNECTED fm, BUSY fm, LINK FAILURE
…) and the host mode block format follow TF 2.7. The texts are the same; tables were not copied from source code.

## 3. Deviations from TF 2.7 / WA8DED

Paths relative to `ax25/ax25_ports/`; § = section of `tnc_emu_spec.txt`.

### A. Start, version, time

| # | Deviation | Reason | § | Code |
|---|---|---|---|---|
| A1 | Own power-on message "PoPT TNC2-Emulator (TF 2.7 kompatibel) <VER> – <n> Channel", no TF checksum line; `V` gives "PoPT TNC2-EMU <VER> (TF2.7 compatible)" | there is no firmware to checksum; programs looking for "TF" still find it | 4.3 | `tnc_emu/session.py`, `tnc_emu/commands.py` |
| A2 | `K` with date/time is acknowledged but sets no clock; time stamps come from system time; only the display format (`K 1`/`K 2`) acts | a program must not change the PoPT computer's clock | 5 (K) | `commands.py` `cmd_K` |
| A3 | Can start directly in host mode (`start_mode='host'`), in KISS (`start_mode='kiss'`; leaving KISS goes to terminal mode) or in the TAPR interface (`start_mode='tapr'`); TF always wakes in terminal mode | node programs that expect host mode after a PoPT restart need no JHOST1 | 3, 14 | `tnc_emu/config.py` `START_MODES`, `session.py` |

### B. Parameters and L2

| # | Deviation | Reason | § | Code |
|---|---|---|---|---|
| B1 | `T1`/`F`: PoPT sets T1 itself from the RTT measurement; `F` only sets the start value | the L2 is PoPT's own, shared with all PoPT connections | 7.4 | `commands.py` `cmd_F`, `_set_link_param` |
| B2 | Radio parameters (`T`, `P`, `W`, `@D`, `@F` …) are virtual by default: shown and stored, not passed to the radio port; per port `radio_params = 'virtual' \| 'port'` | the radio port belongs to PoPT and is often shared | 2, 5 | `tnc_emu/config.py` |
| B3 | `R` (digipeat) is only stored; it never switches the PoPT digi | the digi is a PoPT station setting | 5 (R) | `commands.py` `cmd_R` |
| B4 | `X 0` (PTT off) only blocks this emulator's transmissions (no connect, UI, data; KISS bridge without TX); PoPT keeps sending | the real PTT belongs to the radio port | 5 (X) | `commands.py` `cmd_X`, `ax25Port_TNC2EMU.py` |
| B5 | `I` accepts only calls from `mycalls` (else INVALID CALLSIGN) | the program transmits over PoPT's port and may only use calls the user released (created as stations with CLI type TNC) | 5 (I) | `commands.py` `cmd_I` |
| B6 | At most 8 KiB unacknowledged TX data per channel; `@B` reports free buffers in 32-byte units from this limit; flow control (RNR) by PoPT's L2 | there is no TNC RAM; the limit protects PoPT from a program pushing data without pause | 7.3, 5 (@B) | `tnc_emu/core_adapter.py` `TX_LIMIT` |
| B7 | `B` gives the loops per second of the port thread | nearest equivalent of the TF hardware figure, useful for debugging | 5 (B) | `commands.py` `cmd_B` |
| B8 | `C`: "via", "v" and commas between digis are skipped | TF wants spaces only; many users type "via" | 7.1 | `tnc_emu/tfparse.py` |

### C. Host mode (WA8DED)

| # | Deviation | Reason | § | Code |
|---|---|---|---|---|
| C1 | `resync_timeout` (default 0 = off): a half host mode block is dropped after this time | over TCP a program can stop in the middle of a block; the next client would be out of sync | 2, 8.6 | `tnc_emu/hostmode.py`, `session.py` |
| C2 | With TCP transport an unfinished block is dropped when the client disconnects | a new client starts clean | 3 | `session.py` (`parser.reset()`) |
| C3 | A 0x00 inside a text (codes 1–3) becomes "." | in host mode a text ends at 0x00; it would cut the rest | 8.2 | `hostmode.py` |
| C4 | `L` status 0…15 is a mapping of PoPT's L2 states (disconnected/DM → 0, SABM sent → 1, DISC sent → 3, connected → 4, plus REJ, T1 running, own RNR, peer RNR) | PoPT has its own state table; the mapping gives the numbers programs know from TF | 8.5 | `core_adapter.py` `tf_link_state` |
| C5 | "FRAME REJECT to" (own FRMR) never occurs | PoPT sends no FRMR (AX.25 2.2) | 7.7 | `tnc_emu/tf_text.py` |

### D. Monitor and KISS

| # | Deviation | Reason | § | Code |
|---|---|---|---|---|
| D1 | Modulo-128 frames (EAX.25): NR/NS up to 127 as numbers, SABME by name instead of "?6F"/"?7F" | PoPT knows EAX.25, TF 2.7 does not | 9 | `tnc_emu/monitor.py` |
| D2 | Frames of PoPT's own connections appear in the monitor too | like a real TNC that hears the whole channel | 9 | `monitor.py` |
| D3 | Monitor buffer limited (default 256 frames), oldest dropped on overflow; connection data is never dropped | a program that does not poll must not fill PoPT's memory | 9 | `monitor.py` |
| D4 | KISS mode is a bridge to the radio port with a source filter: frames with a PoPT call as source are dropped; alternatively `kiss_mode='virtual'` | raw frames under PoPT's calls could disturb its connections | 6 | `ax25Port_TNC2EMU.py` `_bridge_drop`, `_bridge_tx`; `tnc_emu/kissmode.py` |
| D5 | No MHEARD (`H` → INVALID COMMAND), as in TF 2.7 | same as TF; listed because other firmware has it | 12 | `commands.py` |

### E. Transport and security (no TF counterpart)

| # | Addition | Reason | § | Code |
|---|---|---|---|---|
| E1 | First bytes are checked: in host mode every block must start with a channel number; in KISS mode KISS is checked | detect a wrong program without disturbing valid sessions | 10 | `tnc_emu/transport.py` `probe_expect` |
| E2 | HTTP requests to the TCP port are detected and execute no command | a browser can POST to 127.0.0.1; in terminal mode ESC lines would otherwise be commands | 10 | `transport.py` |
| E3 | TCP on 127.0.0.1 only by default; other addresses only with an active security whitelist ("tnc_emu"); PTY with mode 0600 | host mode has no login | 10, 11 | `tnc_emu/config.py`, `transport.py` |
| E4 | Without radio over an INTERN port pair: PoPT stations connect the client calls directly | reach the TF terminal from PoPT without a radio | – | `ax25Port_Intern.py` |
| E5 | Transport `serial` (`TRANSPORTS` = `tcp`, `pty`, `serial`): pyserial device `ser_dev`, `ser_baud` (default 9600), `ser_format` (default 8N1), `ser_rtscts`; a lost device is reopened every `SER_REOPEN` = 5 s | a program that needs a real serial line | 10 | `tnc_emu/config.py`, `transport.py` |

### F. TAPR command interface (`start_mode='tapr'`, plan T10; no TF counterpart)

For programs and users that expect a TAPR TNC-2. Details: `doc/specs/tnc_emu_spec.txt` §14; code `tnc_emu/tapr.py`.

- Command mode with the prompt `cmd:`; a line with CR is one command. The TAPR commands are translated into the
  TF commands (channel 0 = unproto, channel 1 = the one stream), so both interfaces share one state.
- Converse mode (`CONVERS` or `K`; also after CONNECTED): each line goes to the link, without a link as UI to
  UNPROTO; ^C leads back. Transparent mode (`TRANS` or `T`): bytes go out unchanged; back only after at least
  `GUARD_S` = 1.0 s silence and then three ^C.
- One stream only (channel 1); further connects get DM and `*** CONNECT REQUEST fm …`.
- Answers: unknown command `?EH`, bad value `?bad parameter`, errors of the TF part as `?` + TF text, KISS without
  a KISS part at the port `?KISS not available`. Monitor lines in the TNC-2 form `SRC>DST,DIGI*:info`.
- Not built: BEACON/BTEXT, STREAMSW, DWAIT, PACTIME, a settable CMDTIME, XFLOW.

## 4. Compatibility with FBB, TNN and BPQ

| System | Status | Notes |
|---|---|---|
| own host mode client, TF-typical procedures | tested | I, C, CONNECTED, data, L, D, back-connect on the next free channel, monitor (spec §13: 13/13) |
| FBB, TNN, BPQ | not tested | they speak WA8DED host mode, which is fully rebuilt here (G, L, JHOST0, XHOST/channel 255); no user reports yet |

## 5. Examples

```
ESC I MD1ABC                 ; terminal mode: set own call (must be in mycalls)
ESC C MD2XYZ via MD3DIG      ; "via" is accepted (B8)
* (1) CONNECTED to MD2XYZ *     ; status line: CR LF "* " text " *" BEL, with channel number (spec §4.2)
```

Host mode blocks and KISS: see `doc/specs/tnc_emu_spec.txt` §8 and §6.

## 6. References

- `doc/specs/tnc_emu_spec.txt` (German, full specification; stays as the detailed reference, this file replaces its
  role as entry point).
- Content: DEV-TNC, internal contribution.
- TF 2.7 and WA8DED host mode: described in own words, no source copied.
