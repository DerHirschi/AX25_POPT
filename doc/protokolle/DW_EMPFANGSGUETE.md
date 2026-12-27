# Receive quality per station from Dire Wolf's console lines

| | |
|---|---|
| Status | **Draft** (P99 part A, DEV-Direwolf). Line formats fixed from a real capture. Built: parser, matching, aggregation, service, peer_params part records, display model and facade queries. Open: start from `popt_core` (DEV-Core), MH column and station view (owner set by the coordination), meaning of the FX.25 field |
| Owner | DEV-Direwolf (lines, matching, aggregation), DEV-AX25 / DEV-UserDB / DEV-DB (`peer_params` record and table), DEV-Statistik (MH), DEV-GUI-2 (display) |
| Code | `core/ext_process/rx_quality.py` (`parse_level`, `parse_rx`, `RxMatcher`, `RxAggregate`, `RxQualityService`, `port_for`, `quiet_args`), `core/ext_process/core_setup.py` (`start_rx_quality`, `get_rx_quality`, `stop_rx_quality`), `core/ext_process/rx_quality_view.py` (`text_cell`, `detail_rows`, `fx25_hint`), `core/ext_process/ext_ui_port.py` (`ext.rx_quality`, `ext.rx_hints`) |
| Tests | `tests/test_rx_quality.py`, `tests/test_rx_quality_view.py` |
| Layer | log lines of a Dire Wolf that PoPT starts itself → per (call, port) aggregates → `peer_params`, MH |
| Basis | capture of the user's console output, 27.12., anonymised (calls `MD<n>xxx`, payload as length only), ~8000 lines, 1200 bd, one radio channel. The capture is **not** in the repo; tests build their lines synthetically (section 8) |
| Related | `TX_BESTAETIGUNG.md` (same log lines, section 5b lines from the air), `AX25_GEGENSTATION_PARAMETER.md` (record), sketch `DEV-Direwolf/planung/SKIZZE_DW_GUETE_GPIO.md` |

## Kurzfassung (Deutsch)

Dire Wolf schreibt vor jedem empfangenen Frame eine Zeile `CALL audio level = N(m/s)`, bei FX.25 mit dem Zusatz
`FX.25` und einem Feld aus 9 Zeichen. PoPT liest diese Zeile nur bei Instanzen, die es selbst startet.
Es ordnet sie der Empfangszeile `[k.s] SRC>DST…` direkt danach zu, sonst nichts.
Je Station und Port entstehen Pegel (Median, Bereich) und der Anteil der Frames mit FX.25.
Gespeichert wird in `peer_params`, die MH zeigt nur den letzten Wert.
Hört PoPT eine Station mit FX.25, während der eigene Port ohne FX.25 sendet, erscheint ein Hinweis mit Knopf.
PoPT schaltet nie selbst um. `-q h` oder `-q x` in der Kommandozeile werden nur angezeigt, nicht entfernt.
Die Bedeutung der Zeichen im FX.25-Feld ist in der lokalen Doku nicht belegt. Darum wird nur „FX.25 erkannt“
gedeutet, das Feld selbst bleibt Rohdaten.

## 1. Purpose

- Show per station how strong it arrives (audio level) and whether it sends FX.25. This helps to set the own
  input level and to decide on own FX.25 transmission.
- Only for Dire Wolf instances that PoPT starts (`core/ext_process`). PoPT knows their command line, and their
  lines come through PoPT's reader. A foreign instance gives nothing.
- Not a goal: a signal strength in dB or S units (see sketch part C), or decoder statistics.

## 2. Preconditions on the command line

| Option (`man direwolf`) | Effect on this feature | PoPT |
|---|---|---|
| `-t 0` | no ANSI colours | always set (`DW_BASE_ARGS`) |
| `-q h` | "Heard line with the audio level" suppressed: no level lines | feature without data; the settings show a hint, PoPT does not remove the option |
| `-q x` | "Silence FX.25 information": no `FX.25` part | level still counted, FEC shown as unknown; hint as above |
| `-q d` | no decoded APRS text | needed (section 6): an instance without it is not read (hint `no_quiet_decode`). It is set with `tx_confirm` (TX_BESTAETIGUNG §5b) |
| `-d x` | more FX.25 output | not needed; lines it adds are ignored |

## 3. Lines (as in the capture)

Patterns are ASCII only. `CALL` is an AX.25 call: `[A-Z0-9]{1,6}(-[0-9]{1,2})?`.

### 3.1 Level line (L)

```
CALL audio level = N(M/S)    FIELD                 without FX.25 (4 spaces)
CALL audio level = N(M/S)   FX.25   FIELD          with FX.25 (3 spaces, 'FX.25', 3 spaces)
```

- `N`, `M`, `S`: 1–3 ASCII digits. In the capture `N` 145–187, `M`/`S` two digits. PoPT keeps `N`
  (0–999) as the level. It keeps `M` and `S` raw, because the local documentation does not explain them.
- `FIELD`: exactly 9 characters in the capture, from `0-9 _ | +`. Seen without FX.25: e.g. `_|||||___`,
  `||||||___`. Seen with FX.25: e.g. `00000____`, `20000+___`, `|0000____`, `00000d___`.
  - **Meaning not documented locally.** PoPT stores only the field length and the counts of `_`, `|`, `+` and
    digits as raw statistics.
  - It never reads a digit as "corrected bytes" until a source is named (open question 1).
- Pattern:
  `^(CALL) audio level = ([0-9]{1,3})\(([0-9]{1,3})/([0-9]{1,3})\)(?: {4}| {3}(FX\.25) {3})([0-9_|+]{1,16})$`
- **Digipeater form.** The first version of the capture contained
  `Digipeater CALL audio level = N(M/S)   FX.25   FIELD`. The current version drops these lines, so their place
  in the order is not confirmed.
  - Until it is, PoPT ignores this form. Every frame heard via a digipeater (`*` in the path) has **no** level:
    the level would belong to the digipeater, not to the source.
  - In the capture, all 132 RX lines without a level line are such digipeated frames.

### 3.2 Receive line (R)

```
[K.S] SRC>DST[,DIGI[*]]...:<rest>
```

- `K` channel, `S` subchannel/slicer as Dire Wolf writes it. In the capture `[0.1]`–`[0.4]`, mostly `[0.2]`.
- The head pattern is `_MON_RE` of `tx_confirm.py` plus a leading `^\[([0-9]{1,2})\.([0-9]{1,2})\] `.
- Lines `[KL]`, `[KH]` (sent) and `[ig]` (IGate) are not receive lines.

### 3.3 Lines between L and R

- Seen: after every L above a threshold the three lines `Audio input level is too high. This may cause distortion
  and reduced decode performance.`, `Solution is to decrease the audio input level.`,
  `Setting audio input level so most stations are around 50 will provide good dyanmic range.` (spelling as
  written by Dire Wolf).
  - In the capture every level was 145–187, so every L was followed by these lines and none without them.
  - The threshold is therefore not measured. PoPT takes the hint from the line itself, not from a number.
- They count as **known filler**: allowed between L and R, at most 3 lines, and they set the instance hint
  "input level too high" (section 5).

### 3.4 FX.25 transmit lines (own TX)

```
FX.25[K]: Frame length of N + overhead is too large to encode.
Unable to send FX.25.  Falling back to regular AX.25.
```

- Seen 75 times each, right after the `[KL]` line of the frame, with a frame length of 245–265 (payload 240–267).
  Used only as a port hint: "frames too long for FX.25, sent as plain AX.25 (paclen?)". Counted per hour, no
  line per event.

## 4. Matching

1. L opens a slot `(call, level, m, s, fec, field, t)` per instance. PoPT's own monotonic time is used, not a
   Dire Wolf time stamp.
2. The **next** line that is not known filler (3.3) must be an R line. Otherwise the slot is dropped and counted
   as `unmatched`.
3. R matches only if its `SRC` equals `CALL` of the slot and its path has **no** `*`. Otherwise the slot is
   dropped (counted).
4. A match gives one sample `(call, port, channel K, level, fec)`.
   - `port`: the PoPT port bound to the instance and channel K (`port_link`).
   - No port: no sample.
5. Nothing is guessed. A lost or reordered line costs one sample, never a wrong one.

## 5. Aggregation and storage

- **In memory per (call, port):** at most one sample per 60 s and kind enters the ring (the median of that
  minute). A beacon station can then not flood it.
  - Ring per kind: `RING_LEN` (32) as in `peer_params`.
  - At most `RXQ_MAX_CALLS` (default 2000) entries in memory; the oldest `last` is evicted.
- **Kinds:**
  - `rx_level`: audio level N, 0–999.
  - `rx_fec`: 0 = plain AX.25, 1 = FX.25, None = unknown (`-q x`).
- **Derived, never stored:** `rx_level` med/lo/hi/n/last as in `peer_params`. `rx_fec` share of FX.25 over the
  kept samples.
- **peer_params:** part records with `links=0` (as `next_part()`), at most every 10 min and at the end of PoPT,
  never per frame.
  - `RxAggregate.take_new()` hands out each finished minute once; the running minute goes only at the end.
  - The thread `rx_quality_flush` builds a record with `UserDB.peer_params.rx_part(call, port, rx_level=[(ts, n)],
    rx_fec=[(ts, 0|1)])`. It hands the record to the one peer_params writer
    (`ax25.ax25_l3.peer_params.submit`), so the write order per peer stays.
  - The rings are new keys `rx_level` / `rx_fec` in the record data (DEV-AX25 for DEV-UserDB, branch
    `feature/ax25-p99-peer-params-rx`). Neither `ROW_COLUMNS` nor the record version change: derived values are
    never stored, and an older PoPT keeps reading the rows (it drops the lists).
  - Reading: `rx_stats(record)` gives `rx_level` (med/lo/hi/n), `rx_fec_share` and `rx_fec_n`.
  - Without `rx_part` (older peer_params) nothing is stored, and one INFO line says so.
  - A station heard only in UI frames gets a record too, with `links=0`.
- **MH:** the last level and the last FEC kind per entry, volatile (not saved, not in retention). Owner
  DEV-Statistik.
- **Instance hints (no station data):** "input level too high" (3.3), "FX.25 fallback" (3.4), "level lines
  missing" (`-q h`), "FX.25 info missing" (`-q x`).
  - Each hint is shown at most once per hour per instance.
  - Hints are not written to the PoPT log, except when they change, at INFO level.

## 6. Security: lines from the air

- Every R line carries data from the air in `<rest>`. A station could try to send a text that becomes a line of
  its own, e.g. a fake `MD1AAA audio level = 50(25/25)    _||||____`, to change another station's values.
- **Rule 1:** `-q d` is set (as TX_BESTAETIGUNG §5b), so no decoded APRS text appears as a line.
- **Rule 2:** A fake L line counts only if the very next line is a matching R line from Dire Wolf with that
  `SRC`. A forged pair L+R in one payload would need a line break in the payload.
  - Test 8.7 checks with real Dire Wolf on a simulated channel (gen_packets/atest as in the TX confirmation
    tests) that a payload with CR/LF does not produce a line of its own.
  - If it does, the feature stays off for that Dire Wolf version.
- **Rule 3:** A call comes only from the L/R heads (patterns of section 3), never from the rest of a line. The
  value is bounded to 0–999. A wrong value can at most shift one median.
- **Personal data:** the record says who is heard how strongly on which port.
  - It is deleted with `peer_params_delete`.
  - Remote read only for the sysop (decision 25.12.).
  - Nothing of the payload is stored.
- No paths from lines; no file is written per line; the log ring of the instance stays as is.

## 7. Display and hint (owners named, details with them)

Data for the GUI only through the facade (`ext.rx_quality` call/port, `ext.rx_hints` instance; admin,
`local_only` until DEV-Security decides on remote reading by the sysop). Formatting in `rx_quality_view`:
- MH cell: last level plus ` FX`.
- Station rows: median (range), n; FX.25 share.
- Hint: at least 3 FX.25 frames in the kept samples while the own FX25TX is off.


| Where | What | Owner |
|---|---|---|
| MH list | column "Pegel" (last level), mark `FX` for FX.25; column can be switched off | DEV-Statistik, DEV-GUI-2 |
| Station / UserDB | level median and range with n, FX.25 share, per port | DEV-GUI-2, DEV-UserDB |
| Dire Wolf tab | instance hints of section 5 | DEV-Direwolf |
| Hint with button | "MD1ABC sends FX.25 (n frames), own FX25TX of this port is off" → button opens the setting; never switched by PoPT (decision 25.12.) | DEV-Direwolf (logic), DEV-GUI-2 (view) |

## 8. Tests (synthetic lines only)

1. L without and with FX.25, every field shape of section 3.1; wrong spacing, non-ASCII digits, level > 999,
   field with other characters → no match.
2. L, filler (0–3 lines), R with same SRC → one sample; 4 filler lines → none.
3. L, then a different line, then R → none, `unmatched` +1.
4. R via digipeater (`*`) → no level for SRC; Digipeater form ignored.
5. L with SRC ≠ R's SRC → none.
6. Aggregation: 100 samples in one minute → one ring entry; ring 32; eviction at `RXQ_MAX_CALLS`.
7. Lines from the air (real Dire Wolf, test host): payload with CR/LF and a fake L text → no extra sample.
8. `-q h` / `-q x` in the command line → hint, no samples or FEC unknown.
9. Port binding: channel without port → no sample.
10. Cost: one line in O(1); no disk write per line.

## 9. Open questions

1. Meaning of `FIELD` and of `M`/`S` in `N(M/S)` (user guide?). Until answered: raw only.
2. Order and attribution of the `Digipeater CALL audio level` lines (a capture with them kept, anonymised).
3. Version of Dire Wolf in the capture (not in the lines).
