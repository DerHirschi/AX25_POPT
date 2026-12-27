# PoPT file transfer: PoPT-own parts on the wire (B7)

| | |
|---|---|
| Status | draft, content DEV-FileTransfer (FILETRANSFER>DOKU-2, FILETRANSFER>DOKU-6), text DEV-Doku; reviewed by DEV-FileTransfer (FILETRANSFER>DOKU-3) |
| Version | no version field; follows PoPT version (VER) – document 2026-12-22 (R39 `f9087a03`; WinSTOP `feature/ft-winstop` 06062234; G2 `fix/ft-r51-g2`, R51) |
| Owner | DEV-FileTransfer |
| Code | `cli/cli_commands/cli_cmd_share.py` (`CliCmdShare`, `send_entry`, `serve_yapp_ri`), `ax25/ax25_ft/share_area.py` (file system, read only), `ax25/ax25_ft/share_upload.py` (uploads), `ax25/ax25_ft/ax25FileTransfer.py` (`send_success_line()`, `_ask()`, #BIN# answers), `ax25/ax25_ft/ft_rx_guard.py` (`decide_rx()`, `headless_decision()`), `ax25/ax25_ft/ft_ask.py`, `ax25/ax25_ft/ft_resume.py` (`resume_key`, `ResumableRxFile`), `ax25/ax25_ft/ft_yapp.py`, `ax25/ax25_ft/ft_didadit.py`; WinSTOP: `ft_resume.py` `foreign_fragment()`, `ResumableRxFile.adopt()` (`feature/ft-winstop` 06062234); G2: `ft_rx_guard.py` `is_guest()`, `ft_ask.py` `AskRequest.guest` (`fix/ft-r51-g2`, R51) |
| Layer | AX.25 L7, text in I frames (PID 0xF0), CR as line end; the transfers themselves use AutoBIN, YAPP or DIDADIT on the same connection |
| Tests | `tests/test_ft_share.py`, `tests/test_ft_upload.py`, `tests/test_ft_yapp_ri.py`, `tests/test_ft_ask.py`, `tests/test_ft_rx_security.py`, `tests/test_ft_bin.py`, `tests/test_ft_yapp.py`, `tests/test_ft_didadit.py`; WinSTOP: `tests/test_ft_winstop.py` (06062234); G2: `tests/test_ft_telnet_guest.py` (R51) |

## Kurzfassung (Deutsch)

PoPT überträgt Dateien mit den fremden Protokollen AutoBIN (#BIN#), YAPP und DIDADIT (siehe
`foreign_protocols_file_transfer.md`). PoPT-eigen auf dem Draht sind nur: der Text-Dialog des Freigabebereichs
`FS` (eine verbundene Station blättert in `data/ft_share/` und holt Dateien, auch per YAPP RI), die optionale
Zeile `BIN-TX OK #<crc>` nach einem #BIN#-Versand und das Verhalten nach außen bei der Annahme-Rückfrage
(Antwort verzögert) und beim Fortsetzen (nur Standard-Rahmen, aber PoPT-eigene Regel, wann fortgesetzt wird).
Das Flag `D` in der Stationskennung beschreibt `cli_station_ident_login.md`. Freigabebereich, YAPP RI und
Uploads sind ab Werk aus; der Sysop schaltet sie in `ft_cfg` ein. Echte Gegentests mit FBB, BPQ, TNN, OpenBCM
oder LinKT fehlen noch.

Neu (WinSTOP, `feature/ft-winstop` 06062234): DIDADIT darf einen AutoBIN-Rest derselben Station mit gleichem Namen und gleicher Größe
fortsetzen (Nachweis PARTMD5 beim Sender); YAPP setzt nur dieselbe Datei fort, sonst CN `resume: other file`.
Neu (R44, `feature/ft-r44`): Beim Fortsetzen AutoBIN → DIDADIT werden die Namen so verglichen, wie der
PoPT-AutoBIN-Sender sie schreibt (groß, `_` statt Leerzeichen, `ü` → `UE`). Der
gesendete Dateiname ist nur der letzte Pfadteil, in NFC (macOS-Umlaute); was der Kopf nicht tragen kann, wird
Grundbuchstabe (AutoBIN: `ü` → `ue`) oder `_`, nie `?`. Grenze YAPP: Ein Rest wird nur an seinen letzten 256 Byte
geprüft. Empfangene Namen: kein UTF-8 → mit Bytes 0xC0–0xFF CP1252 (Windows), sonst mit Bytes 0x80–0x9F CP437 (DOS),
sonst Latin-1; ein `:` ist nur als
Laufwerk am Anfang (`A:`) Trenner, sonst wird es `_`.
Neu (G2, `fix/ft-r51-g2`, R51): Ein Telnet-Gast gilt beim Dateiempfang nie als bekannte Station.
Neu (PRIO 109, R72): private Dateien je Rufzeichen. Ab Werk ist das aus (`share_private_enabled`). Nach dem
SYS-Login mit bewiesenem Rufzeichen sieht eine Station ihren Ordner `data/ft_share_private/<CALL>/` als `PRIVAT/`;
das gilt nicht bei Remote-Sperre oder Login-Bremse und nie über YAPP RI. Der Sysop füllt den Ordner mit
`RELEASE <call> <datei> TO <ziel>`. Privat heißt nicht vertraulich: Auf Funk ist alles mitlesbar. Ein fertiger
Upload meldet dem Sysop `ft_upload`; der Text enthält kein Rufzeichen und keinen Namen.

## 1. Purpose

PoPT sends and receives files with three foreign protocols: AutoBIN (#BIN#), YAPP and DIDADIT. They are
described, with PoPT's deviations, in `foreign_protocols_file_transfer.md` (category C). This file covers only
what PoPT adds on the wire:

1. the flag `D` in the station identification (choice of DIDADIT) – described in `cli_station_ident_login.md`
   (owner DEV-CLI); summary in section 2.1 only;
2. the text dialogue of the share area `FS` (commands and answers) and the YAPP RI server (2.2, 3.1);
3. the optional success line `BIN-TX OK #<crc>` after a #BIN# transfer (2.3); it is not part of #BIN#;
4. the outward behaviour when PoPT asks its operator (answer delayed) and on resume (standard frames of the
   three protocols, but PoPT-own rules *when* a transfer is resumed) (3.2, 3.3).

Peers: any station that connects to PoPT (share area, YAPP RI) or exchanges files with it.

Not on the wire: the ask bar, the transfer history, the resume store and the upload quarantine are local
(category D, manual "Dateiübertragung"). They are mentioned here only where they change what the peer sees.

## 2. Frame format

### 2.1 Flag `D` (reference)

Format and meaning of the station identification `{<sw_id>-<VER>-<flags>}` and its flag `D` ("this station
accepts DIDADIT") are specified in `cli_station_ident_login.md`. For file transfer: "Automatic" in the send
dialogue and `FS GET` choose DIDADIT when the peer's identification carries `D`, otherwise AutoBIN
(`core/ui_port/ft_port.py` `auto_protocol()`, `cli/cli_commands/cli_cmd_share.py` `_get()`). `D` is set while
`ft_cfg.rx_enabled` is on (default on); it promises nothing about the acceptance rule (section 3.2).

### 2.2 Share area `FS` (text dialogue)

Code: `cli/cli_commands/cli_cmd_share.py`. Model for the command names: OpenBCM "filesurf" (own
implementation, no text taken over).

Grammar: one line per command, ended by CR; command names are case insensitive; a name is the rest of the line
(spaces allowed).

```
fs-line   = "FS" [SP command]  CR        ; "FS" alone enters the mode
mode-line = command CR                   ; inside the mode, without "FS"
command   = cmd-name [SP argument]
```

- `FS` enters the mode with the prompt `\rFS:/<dir>>` (e.g. `FS:/maps>`); inside the mode the commands are
  given without `FS`.
- `FS <cmd> [arg]` runs one command without entering the mode.

| Command (aliases) | Argument | Action |
|---|---|---|
| `DIR`, `LS`, `D`, `L` | `[dir]` | list a directory |
| `CD` | `<dir>`, `..`, `/` | change directory |
| `GET` | `<file>` | send; DIDADIT if the peer has `D`, else AutoBIN |
| `BGET`, `RPRG` | `<file>` | send with AutoBIN |
| `YGET`, `RYAPP` | `<file>` | send with YAPP |
| `DGET` | `<file>` | send with DIDADIT |
| `INFO`, `I` | `<file>` | name, size, date |
| `NEW`, `N` | `[days]` | new files, 1–365 days, default 7, at most 30 hits |
| `PUT`, `UPLOAD` | `[name]` | upload; only with `share_upload_enabled` **and** SYS login; allows exactly one incoming file, which must start within 120 s; name optional (otherwise the sender's name) |
| `BPUT`, `WPRG` / `YPUT`, `WYAPP` / `DPUT` | | upload with AutoBIN / YAPP / DIDADIT; same conditions as `PUT` |
| `UPL`, `UPLOADS` | `[call]` | own uploads; file sysop (SYS login + right `file_sysop`): all uploads, or those of `<call>` |
| `RELEASE`, `REL` | `<call> <file>` | file sysop only; moves the upload into the **current** directory of the area |
| `UDEL` | `<file>` | delete an own upload (SYS login needed) |
| `UDEL` | `<call> <file>` | delete an upload of `<call>`; file sysop only |
| `RELEASE`, `REL` | `<call> <file> TO <target>` | file sysop only, `share_private_enabled`; moves the upload into the private folder of `<target>` (base call) (PRIO 109) |
| `CD`, `DIR`, `GET`, `INFO` | `PRIVAT` / `PRIVAT/<file>` | the own private folder; only for a proven call (3.1 private files) |
| `UDEL` | `PRIVAT/<file>` / `PRIVAT <call> <file>` | delete an own private file / (file sysop) a private file of `<call>` |
| `PACSAT` | `<file>` / `PRIVAT/<file>` / `UPL/<file>` | R72 PRIO 110: put a listed file into the PACSAT broadcast; right `pacsat_tx` (explicit_only), SYS login, proven call, `pb_tx_enabled` with a port; see `PACSAT_BROADCAST.md` 3.6 point 14 |
| `PACSAT` | `[LIST]` / `DEL <name>` | own broadcasts / withdraw one (file sysop: any user broadcast) |
| `HELP`, `H`, `?` | | help |
| `QUIT`, `EXIT`, `Q` | | leave the mode |
| `//<cmd>` | | normal CLI command |

Answers (text, separated by CR):

| Situation | Text |
|---|---|
| enter mode | ` # File area, HELP for commands`, then the prompt |
| leave mode | ` # File area left`, then the normal prompt |
| `DIR` head | ` /<dir>:` |
| `DIR` entry | ` <name, 40 chars, left>` ` <size, 7 chars, right>` `  <DD.MM.YY HH:MM>` |
| `DIR` end | ` <n> entries`; empty directory: ` /<dir>: empty` |
| `INFO` | ` <name>` / ` Size: <n> bytes` / ` Date: <DD.MM.YY HH:MM>` |
| `GET` (all variants) | ` # Sending <name> (<n> bytes) with <AutoBin\|Yapp\|DIDADIT>` |
| upload without SYS login | ` # Upload only after the login (SYS)` |
| bad file name | ` # Bad file name` |
| no file transfer possible on this connection | ` # No file transfer on this connection` |
| upload granted | ` # Ready: send the file with <AutoBIN\|YAPP\|DIDADIT\|YAPP, AutoBIN or DIDADIT> within 120 s (at most <n> KB).`, then ` # It waits in the quarantine until the sysop releases it.` |
| `UPL`, nothing waiting | ` # No uploads waiting` |
| `UPL` head | ` Uploads in the quarantine:` (the only answer without ` # `) |
| not file sysop | ` # Only for the file sysop (SYS login)` |
| `RELEASE` syntax | ` # RELEASE <call> <file>` |
| `RELEASE` done | ` # Released as /<dir>/<name>` |
| `UDEL` syntax | ` # UDEL <file>` |
| `UDEL` done | ` # Deleted` |
| `UDEL` without SYS login | ` # Only after the login (SYS)` |

- Size column: `<DIR>`, bytes (< 10 KiB), `nK` (< 10 MiB) or `nM`. Names longer than 40 characters are cut
  with `~`.
- After the `# Sending` line the transfer starts on the same connection with the normal header of the protocol.
- Errors always start with ` # `: `No such file`, `No such directory`, `File name missing`,
  `File too large (limit <n> KB)`, `File is empty`, `A transfer is running, try again later`,
  `Limit reached, try again later`, `File cannot be read`, `File area not enabled`, `File area not available`,
  `Unknown command '<cmd>', HELP for help`, `Uploads are not enabled`.

YAPP RI ("YAPP server"), code `serve_yapp_ri()`: a YAPP station requests a file without `FS` with an RI packet
(`05 02 <len> <filespec>`). The path counts from the root of the area, separator `\` or `/`, a leading `C:` is
ignored, no wildcards. Answer: a normal YAPP transfer, or NR with a reason (`No server`, `Not allowed`,
`No such file`, `Wildcards not supported`, …; more in section 9).

YAPP packet names (as in the specification): SI send init, RI receive init, HD header, DT data, EF end of
file, ET end of transmission, NR not ready, CN cancel; acknowledgements RR receive ready, RF ready for file, AF ack
EOF, AT ack EOT, CA cancel ack, RT receive TPK/YappC; RE resume (extended header only).

### 2.3 Success line after #BIN#

Code: `ax25/ax25_ft/ax25FileTransfer.py` `send_success_line()`, `mode_tx_end_resp()`.

```
success-line = CR "BIN-TX OK #" crc CR CR    ; crc decimal, as in the #BIN# header
```

Sent by PoPT as sender after a complete #BIN# transfer, depending on `ft_cfg.bin_tx_ok_line`:

| Value | Effect |
|---|---|
| `on` | always sent |
| `off` | never sent |
| `auto` (default) | not on BBS connections and not to stations whose UserDB type is BBS, NODE or similar (they would read the line as a command) |

## 3. Procedures

### 3.1 Share area

```
MD2XYZ -> MD1ABC   FS
MD2XYZ <- MD1ABC   # File area, HELP for commands
MD2XYZ <- MD1ABC   FS:/>
MD2XYZ -> MD1ABC   GET readme.txt
MD2XYZ <- MD1ABC   # Sending readme.txt (812 bytes) with AutoBin
MD2XYZ <- MD1ABC   #BIN#812#|12345#$5A3C6B20#readme.txt     ; continues as AutoBIN
```

Uploads (`PUT` …) are accepted only with `share_upload_enabled` and after SYS login; each grant allows exactly one
incoming file, which must start within 120 s (`share_upload.GRANT_WAIT_S`). Uploaded files go to the quarantine
`data/ft_share_upload/<CALL>/` and reach the area only after `RELEASE` by the file sysop (SYS login and right
`file_sysop`), into the current directory of the area. A complete upload sends the notice `ft_upload` to the
sysop (notify hub, on by default): its text has no call and no file name; both go only into the detail (targets
with details on), the name cut to 64 characters; one key for all calls, so the hub groups a burst.

Private files (PRIO 109, `ft_cfg.share_private_enabled`, off by default; `ax25/ax25_ft/share_private.py`): one
folder per base call, `data/ft_share_private/<CALL>/` (created with 0700, never a link, a direct child of the root;
no sub folders offered). Only the sysop fills it (`RELEASE <call> <file> TO <target>`, the facade
`ft.private_release`, or by hand); nobody uploads into it, nothing is deleted after a GET. The CLI shows the folder
as the fixed name `PRIVAT/` (not translated) only to its own call and only when all of these hold
(`cli_cmd_share.private_call`, SECURITY>FILETRANSFER-23): SYS login on this connection; the call proven by the
common rule (`core.routing.local_link.call_unproven` and the CLI's `call_unproven` are False: no alias or
reconnect claim, no Telnet guest); no remote lock; no SYS login brake on the call. Any error counts as not proven.
The folder comes from that call (without SSID), never from an input. Foreign folders are never visible, not even
that they exist (`No such file` / `No such directory` as for a missing name). For such a station a public folder
`PRIVAT` in the root of the area is hidden. YAPP RI never serves private files (no login). **Private is not
confidential**: every transfer on the air can be read by anyone. A SSID with its own SYS password of another
person in the user DB sees the files of the base call (sysop note in the help).

```
MD1ABC -> MD2XYZ   FS DIR                     ; after //SYS
MD1ABC <- MD2XYZ    /:
MD1ABC <- MD2XYZ    PRIVAT                                     <DIR>  27.12.26 09:30
MD1ABC <- MD2XYZ    readme.txt                                   812  27.12.26 10:00
MD1ABC -> MD2XYZ   FS GET PRIVAT/plan.txt
MD1ABC <- MD2XYZ   # Sending plan.txt (2048 bytes) with AutoBin
```

### 3.2 Asking the operator (delayed answer)

Code: `ax25/ax25_ft/ft_rx_guard.py` `decide_rx()` / `headless_decision()`, `ax25/ax25_ft/ft_ask.py`,
`ax25FileTransfer.py` `_ask()`, YAPP state `RA` (`ft_yapp.py`), DIDADIT state `ASK` (`ft_didadit.py`).

No new frame. With `rx_policy='ask'` (default) and the PoPT GUI open, PoPT answers the header only after the
operator has decided: AutoBIN no `#OK#`, YAPP no answer to HD, DIDADIT no `#OK#`/START. Then as usual:
accepted → normal answer; refused → `#NO#<reason>` (AutoBIN), NR with reason (YAPP), `#ABORT#` instead of
`#OK#` (DIDADIT, DIDADIT v0.91, chapter 33.4).

| Case | Result | Time / key |
|---|---|---|
| call in `rx_deny_calls`, file too large | refused at once, never asked | `rx_deny_calls`, `rx_max_size_kb` (1024 KiB) |
| call in `rx_allow_calls`, GUI open | accepted at once, never asked | `rx_allow_calls` |
| no GUI (headless) | at once by `rx_policy_headless` (`always`/`known`/`never`); `never` also refuses known calls | `rx_policy_headless` (default `known`) |
| nobody answers | after the delay `rx_policy_headless` decides | `rx_ask_timeout_s` 60 s (10–600) |
| too many open questions | `rx_policy_headless` | `ft_ask.MAX_PENDING` = 50 |

Reasons in clear text (`ft_rx_guard.REASON_*`): `Not accepted`, `File too large`, `Not enough space`,
`Cannot store file`, `Bad header`, `Too many files`.

Telnet guest (G2, `fix/ft-r51-g2`, R51):

- A telnet guest logged in with a call only, without password (`telnet_login_mode = guest`, rights level
  `telnet_guest`).
- For file reception it is never a checked station. `rx_policy = known` and `rx_allow_calls` do not accept it.
  `rx_deny_calls` still works on the claimed call.
- The operator question shows "telnet guest – call unconfirmed" (`ft_det_guest`). "Always accept/refuse" is locked for it
  (local).
- No change on the wire. Refusal as usual: `#NO#…` (AutoBIN), NR (YAPP), `#ABORT#` (DIDADIT).
- Code: `ft_rx_guard.py` (`is_guest`, `peer_calls`), `ft_ask.py` (`AskRequest.guest`). Test:
  `tests/test_ft_telnet_guest.py`.

Compatibility: the sender waits while PoPT asks. A sender with its own timer shorter than `rx_ask_timeout_s`
aborts; on its side that is a normal abort. Not measured against FBB, BPQ or TNN.

### 3.3 Resume

Code: `ax25/ax25_ft/ft_resume.py`; answers in `ax25FileTransfer.py` (#BIN#), `ft_yapp.py` (`RESUME_BACK`),
`ft_didadit.py` (OFFSET/PARTMD5). Keys: `ft_cfg.rx_resume` (on), `rx_part_keep_days` 14, `rx_part_max` 50.

On the wire only the standard frames of the protocols:

- #BIN#: the sender announces resume with `?` after the date field (`#$<dosdate>?`). PoPT as receiver answers
  `#OK#<name>#$<n>#<crc>` (it has n bytes with this CRC), otherwise `#OK#`. The sender checks the CRC of its
  first n bytes before it continues.
- YAPP (TPK/FBB): only with the extended header (date). Answer RE (resume); PoPT resumes 256 bytes before the end of the
  fragment (as FBB, `RESUME_BACK`).
- DIDADIT: START with `OFFSET=<n>` and `PARTMD5=<md5 of the n bytes>` (also reads `PART_MD5`).

PoPT-own rule (local, but visible to the peer by *whether* PoPT resumes): a fragment is resumed only for the
same peer (base call of the L2 connection), the same protocol, name, size, date and CRC (key = SHA-256 over
these). The same name with other content → new file, nothing appended. The partial file lies in
`<rx_dir>/.popt_ft/<key>.popt-part` plus `.json` (local).

WinSTOP (`feature/ft-winstop` 06062234):

- Exception to "same protocol": DIDADIT may continue an AutoBIN rest. Key: station + name + size; the names are
  compared as PoPT's AutoBIN sender writes them (`autobin_name()`: ASCII with `ü` → `UE`, blank → `_`, capitals;
  `Probe Datei.Bin` = `PROBE_DATEI.BIN`, FT-N1). The sender
  proves the content with PARTMD5. PoPT asks again for the last `didadit_resume_back` bytes (512, 0–65536) and
  answers without `COMPRESS=`. Details: `foreign_protocols_file_transfer.md` section 1.
- YAPP: the 256 bytes that come again must equal the dropped end of the rest. Otherwise CN
  `resume: other file`, the rest is deleted and the next try starts at 0.
- Limit (YAPP): a rest is only checked by its last 256 bytes. Another file with the same name, size and
  DOS date (2 s steps) that differs only further up is continued and arrives wrong. YAPP has no checksum of
  the whole file; AutoBIN (CRC in the header) and DIDADIT (PARTMD5) do not have this limit.

Announced name (TX, all protocols): only the last path element, also of a Windows path. NFC (macOS writes
umlauts decomposed). A character the header cannot carry (AutoBIN: ASCII, YAPP/DIDADIT: Latin-1) becomes its
base letter (`é` → `e`; AutoBIN also `ä ö ü ß` → `ae oe ue ss`) or `_`, never `?`. Code: `tx_name()` /
`autobin_name()` in `ft_bin.py`.

Received name (RX, all protocols, R44): bytes that are valid UTF-8 are UTF-8. Otherwise: a byte 0xC0-0xFF in
the name (Latin-1/CP1252 letters, `ü` = 0xFC) → CP1252 (Windows programs; `Grüße €.txt` stays right), the five
bytes CP1252 leaves undefined (0x81, 0x8D, 0x8F, 0x90, 0x9D) become `_`; else a byte 0x80-0x9F (C1 controls in
Latin-1) → CP437 (DOS programs, `M\x81ller` → `Müller`); else Latin-1. A CP437 name with a byte ≥ 0xC0
(`ß` = 0xE1) is read as CP1252. `/` and `\` separate path elements, only the last one counts; a
drive prefix (one letter + `:` at the start, `A:DATEI.TXT`) goes, any other `:` becomes `_`
(`Notiz 12:30.txt` → `Notiz 12_30.txt`). Code: `decode_peer_name()` / `sanitize_filename()` in `ft_rx_guard.py`.

## 4. States

| Holder | States relevant on the wire |
|---|---|
| `CliCmdShare` | normal CLI ↔ `FS` mode (prompt `FS:/<dir>>`) |
| `YappEngine` (`ft_yapp.py`) | `RA`: header received, operator asked, no answer yet |
| `DidaditEngine` (`ft_didadit.py`) | `ASK`: `#DIDADIT#` received, operator asked, no `#OK#` yet |
| `ax25FileTransfer.py` (#BIN#) | after the last data: success line (if on), then end |

## 5. Errors and timeouts

| Case | Value | Key |
|---|---|---|
| share area on | off | `ft_cfg.share_enabled` |
| largest file sent from the area | 1024 KiB (0–8192; 0 = 8192, never unlimited) | `share_max_file_kb` |
| fetches per call and hour | 10 (1–1000) | `share_gets_per_hour` |
| YAPP RI | off | `share_yapp_ri` |
| uploads | off | `share_upload_enabled` |
| private files (`PRIVAT/`) | off | `share_private_enabled` |
| upload per file / per call / total | 1024 / 4096 / 32768 KiB (1–MAX_SIZE_KB) | `share_upload_max_file_kb`, `share_upload_call_kb`, `share_upload_total_kb` |
| upload grant must start within | 120 s (fixed) | `share_upload.GRANT_WAIT_S` |
| depth / entries per directory / name length | 8 / 500 / 120 (fixed) | `share_area.MAX_DEPTH`, `MAX_ENTRIES`, `MAX_NAME` |
| operator does not answer | 60 s (10–600) | `rx_ask_timeout_s` |
| resume fragments kept | 14 days, at most 50 | `rx_part_keep_days`, `rx_part_max` |
| protocol timer (YAPP Tc, DIDADIT) held by the link | own frames unacknowledged or L2 frames of the peer hold the timer for at most 3 timeouts without protocol bytes (our repeats do not reset that time); an acknowledgement of our frames counts as progress | `ft_yapp.HEARD_MAX`, `ft_didadit.HEARD_MAX` |
| longest wait without progress (worst case, holds then repeats) | YAPP: (3 + 1) Tc, in state S (3 + 3) Tc; DIDADIT: (3 + 6) timeouts | `HEARD_MAX`, `SI_RETRIES`, `RETRIES` |
| DIDADIT without progress at all | 10 timeouts (no new file bytes and no new step, also when the peer repeats the same block) | `ft_didadit.STALL_MAX` |
| YAPP after our CN | 30 s absolute, nothing holds it | `ft_yapp.CW_TIMEOUT` |

Error texts of the share area: section 2.2.

## 6. Security

- Share area, YAPP RI and uploads are off by default. Right: CLI right `FS` (levels basic/extended, not guests).
- Fixed directory `data/ft_share/` under `data/`, not configurable. A name from the peer is never joined into a
  path, only compared with listed names. No symlinks, hard links, hidden names, partial files or special files;
  opening step by step with `O_NOFOLLOW` and inode comparison (TOCTOU, R19e FT-S6). Read only.
- Uploads only after SYS login, into the quarantine; into the area only after `RELEASE` by a sysop.
- Private files (3.1) only for a proven call after SYS login, not with remote lock or login brake, never over
  YAPP RI; fail closed. Private only means "not in the list of others", not confidential. The facade
  `ft.private`, `ft.private_release`, `ft.private_discard` is admin and local_only (a network admin passes, N172);
  names are plain names and base calls only, compared with listings inside the private root.
- Callsigns are not authentic (can be forged); the right `FS` depends on the L2 call. Everything is clear text.
- A telnet guest (call without password) never counts as a known station for file reception (3.2;
  G2, `fix/ft-r51-g2`, R51).
- `D` is set only in PoPT's own `{…}` identification, never in a BBS SID, where `D` means something else.

## 7. Versions

| Part | PoPT | Change |
|---|---|---|
| flag `D` | S4, 2.127.x (Dec 2026) | first version; older PoPT without `D` → peers use AutoBIN |
| `FS`, YAPP RI, success line, ask, resume | 2.127.x (Dec 2026) | first version as described here |
| resume | WinSTOP (`feature/ft-winstop` 06062234) | DIDADIT continues an AutoBIN rest; YAPP resumes the same file only (CN `resume: other file`) |
| ask | G2 (`fix/ft-r51-g2`, R51) | telnet guest never a known station |

## 8. Compatibility with FBB, TNN and BPQ

No real interop captures yet. See the table in
`foreign_protocols_file_transfer.md` section 4.

| System | Status | Notes |
|---|---|---|
| FBB | not measured | YAPP RI per specification; success line not sent to BBS connections (`auto`) |
| OpenBCM | not measured | `FS` command names follow OpenBCM filesurf; PoPT is the server, not the client |
| TNN | not affected | node only passes the data through |
| BPQ | not tested | – |

Deliberate deviation: the answer to a header is delayed while the operator decides (3.2).

## 9. Examples

See 3.1. YAPP RI refused because the share area cannot be used (`No server`: `share_enabled` and `share_yapp_ri`
are on, but the area is not available; `_serve_ri` sends NR with the reason). With `share_enabled` or
`share_yapp_ri` off, PoPT does not take the RI as YAPP at all (`is_yapp_RI` is false): the bytes stay QSO/CLI
text and nothing is answered (`test_ft_yapp_ri.test_off_stays_text`):

```
MD1ABC <- MD2XYZ   RI  05 02 <len> "maps\area.gif"
MD1ABC -> MD2XYZ   NR  "No server"
```

On success PoPT starts a normal YAPP send (it begins with SI). Further NR reasons: `Server error`,
`File name missing`, and the `GET` limits (`File too large (limit <n> KB)`, `Limit reached, try again later`, …).

## 10. References

- Code and tests: see header. Content: DEV-FileTransfer, internal contribution (B7.1–B7.5).
- `cli_station_ident_login.md` (flag `D`), `foreign_protocols_file_transfer.md` (AutoBIN, YAPP, DIDADIT).
- The success line is not part of #BIN# (PoPT addition).
- OpenBCM, "filesurf" commands (model for command names only, nothing copied).
