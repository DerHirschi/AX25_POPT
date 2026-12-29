# Receive quality per station from Dire Wolf's console lines

| | |
|---|---|
| Status | **Draft** (P99 part A, DEV-Direwolf). Line formats from a real capture and the Dire Wolf User Guide. Built: parser, matching (also digipeater lines), aggregation, service with start/stop in `popt_core`, peer_params part records, display model, facade queries (sysop, also remote). Open: MH column and station view (DEV-GUI-2), test 8.7 with real Dire Wolf. DEV-Security: section 6 OK (SECURITY>DIREWOLF-6) |
| Owner | DEV-Direwolf (lines, matching, aggregation, start/stop in `popt_core` as owner exception), DEV-AX25 (`peer_params` record and table, owner exception for DEV-UserDB / DEV-DB), DEV-GUI-2 (MH column, station view) |
| Code | `core/ext_process/rx_quality.py` (`parse_level`, `parse_rx`, `RxMatcher`, `RxAggregate`, `RxQualityService`, `port_for`, `quiet_args`), `core/ext_process/core_setup.py` (`start_rx_quality`, `get_rx_quality`, `stop_rx_quality`), `core/ext_process/rx_quality_view.py` (`text_cell`, `detail_rows`, `fx25_hint`), `core/ext_process/ext_ui_port.py` (`ext.rx_quality`, `ext.rx_hints`) |
| Tests | `tests/test_rx_quality.py`, `tests/test_rx_quality_view.py`, `tests/test_rx_quality_core_hook.py` |
| Layer | log lines of a Dire Wolf that PoPT starts itself → per (call, port) aggregates → `peer_params`, MH |
| Basis | capture of the user's console output, 27.12., anonymised (calls `MD<n>xxx`, payload as length only), ~8000 lines, 1200 bd, one radio channel. The capture is **not** in the repo; tests build their lines synthetically (section 8) |
| Sources | Dire Wolf User Guide (`doc/User-Guide.pdf` of the Dire Wolf sources), section 7.2 ("heard" line, level, decoder field); `doc/AX25_plus_FEC_equals_FX25.pdf` (Dec. 2019, rev. 2: bytes corrected); `multi_modem.c` of the Dire Wolf sources (`+`); `man direwolf` (`-q`) |
| Dire Wolf | 1.6 to 1.9 (the live station: 1.9 B development). Lines that 1.6 does not write (IL2P since 1.7) simply do not come |
| Related | `TX_BESTAETIGUNG.md` (same log lines, section 5b lines from the air), `AX25_GEGENSTATION_PARAMETER.md` (record), sketch `DEV-Direwolf/planung/SKIZZE_DW_GUETE_GPIO.md` |

## Kurzfassung (Deutsch)

Dire Wolf schreibt vor jedem empfangenen Frame eine Zeile `CALL audio level = N(m/s)`, bei FX.25 oder IL2P mit
dem Modus davor. Danach folgt ein Feld mit einem Zeichen je parallelem Decoder.
PoPT liest diese Zeile nur bei Instanzen, die es selbst startet, und nur mit `-q d`.
Es ordnet sie der Empfangszeile `[k.s] SRC>DST…` direkt danach zu, sonst nichts.
Eine Zeile `Digipeater CALL audio level = …` gehört zum Digipeater, den PoPT gehört hat, nicht zur Quelle.
Je Station und Port entstehen Pegel (Median, Bereich) und der Anteil der Frames mit FX.25.
Gespeichert wird in `peer_params`, die MH zeigt nur den letzten Wert.
Hört PoPT eine Station mit FX.25, während der eigene Port ohne FX.25 sendet, erscheint ein Hinweis mit Knopf.
PoPT schaltet nie selbst um. `-q h` oder `-q x` in der Kommandozeile werden nur angezeigt, nicht entfernt.
Das Decoder-Feld ist im User Guide beschrieben (Abschnitt 7.2). PoPT speichert davon nur Zählwerte. Ein Feld mit
einem unbekannten Zeichen liefert den Pegel, aber keine FEC-Probe.

## 1. Purpose

- Show per station how strong it arrives (audio level) and whether it sends FX.25. This helps to set the own
  input level and to decide on own FX.25 transmission.
- Only for Dire Wolf instances that PoPT starts (`core/ext_process`). PoPT knows their command line, and their
  lines come through PoPT's reader. A foreign instance gives nothing.
- Not a goal: a signal strength in dB or S units (see sketch part C). The level is not calibrated (User Guide
  7.2); it compares stations on one receiver only.

## 2. Preconditions on the command line

| Option (`man direwolf`) | Effect on this feature | PoPT |
|---|---|---|
| `-t 0` | no ANSI colours | always set (`DW_BASE_ARGS`) |
| `-q h` | "Heard line with the audio level" suppressed: no level lines | feature without data; the settings show a hint, PoPT does not remove the option |
| `-q x` | "Silence FX.25 information": no `FX.25` part | level still counted, FEC shown as unknown; hint as above |
| `-q d` | no decoded APRS text | needed (section 6): an instance without it is not read (hint `no_quiet_decode`). It is set with `tx_confirm` (TX_BESTAETIGUNG §5b) |
| `-d x` | more FX.25 output | not needed; lines it adds are ignored |

## 3. Lines (as in the capture and the User Guide)

Patterns are ASCII only. `CALL` is an AX.25 call: `[A-Z0-9]{1,6}(-[0-9]{1,2})?`.

### 3.1 Level line (L)

```
CALL audio level = N(M/S)    FIELD                                  plain AX.25 (4 spaces)
CALL audio level = N(M/S)   FX.25   FIELD                           FX.25 (3 spaces, mode, 3 spaces)
CALL audio level = N(M/S)   IL2P   FIELD                            IL2P (same; User Guide 7.2, not in the capture)
Digipeater CALL audio level = N(M/S) ...                            heard from a digipeater (CALL its call)
Digipeater ALIAS (probably CALL) audio level = N(M/S) ...           heard from a digipeater that sent an alias
```

- `N`: the overall audio level, not calibrated (User Guide 7.2). The guide advises to keep most stations around
  50. PoPT keeps `N` (0–999) as the level. In the capture `N` is 145–187, so every level line is followed by the
  "too high" lines of 3.3.
- `M`/`S`: relative strength of the mark and the space tone with AFSK (User Guide 7.2). PoPT does not keep them.
- `FIELD`: one character per parallel decoder (demodulator or slicer, User Guide 7.2). Its length is variable,
  1–16. With several slicers (`-P+`) 9 is common, as in the capture.
  - Plain AX.25: `|` decoded without error, `:` decoded after one bit was changed (`FIX_BITS`), `_` this decoder
    did not decode it. With `FIX_BITS` Dire Wolf may also write `[NONE]` or `[SINGLE]`; that is no level line.
  - FX.25 / IL2P: a digit is the number of symbols (bytes) corrected (FX.25 paper: "bytes corrected", up to 32).
    `0` means no error, `_` nothing received. `+` means more than 9; this comes from `multi_modem.c` (source
    code), the guide does not name it.
  - `.` is accepted as a character too; the guide does not explain it, PoPT only counts it.
  - Character set: `| : . _ 0-9 +`. Seen in the capture: without a mode `_|||||___`, `||||||___`; with FX.25
    `00000____`, `20000+___`, `|0000____` (only `_`, digits, `+` and `|`).
  - PoPT stores no field, only counts per station: length, `_`, `|`, `:`, `.`, `+`, digits and `fixed` (the
    sum of the digits, `+` counted as 10).
  - A field with any other character, or longer than 16, is **not understood**. The level still counts, the
    sample has no FEC value (`fec` unknown), and `bad_field` is counted. A field over 16 characters does not
    match at all.
- Pattern (the field is checked in a second step against `^[0-9_|:.+]{1,16}$`):
  `^(?:Digipeater (CALL)(?: \(probably (CALL)\))? |(CALL) )audio level = ([0-9]{1,3})\(([0-9]{1,3})/([0-9]{1,3})\)(?: {4}| {3}(FX\.25|IL2P) {3})([^ ]{1,16})$`
- The spacing is fixed as in the capture (Dire Wolf 1.9). An empty field or other spacing is no level line.
- **Digipeater form** (User Guide 7.2). The current capture drops these lines.
  - The level belongs to the digipeater PoPT heard: for `ALIAS (probably CALL)` to `CALL`, else to `CALL`.
  - The frame's source gets no level.

### 3.2 Receive line (R)

```
[K.S] SRC>DST[,DIGI[*]]...:<rest>
```

- `K` channel, `S` subchannel/slicer as Dire Wolf writes it. In the capture `[0.1]`–`[0.4]`, mostly `[0.2]`.
- The head pattern is `_MON_RE` of `tx_confirm.py` plus a leading `^\[([0-9]{1,2})\.([0-9]{1,2})\] `.
- With `-T fmt` Dire Wolf writes its time before `]`: `[0.2 12:34:56] SRC>DST…:`, also `[0L 12:34:56]`. The
  level line has no time. PoPT accepts a space and 1–40 printable ASCII characters without `]`
  (`ext_const.DW_HEAD_TIME`; `fmt` is a strftime format, so only this shape is fixed) and keeps its own clock.
  Without it a station with `-T` gave no sample at all (capture of 28.12.; `tests/test_dw_head_time_r79.py`).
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

1. L opens a slot `(call, level, fec, field, t, digi)` per instance. PoPT's own monotonic time is used, not a
   Dire Wolf time stamp.
2. The **next** line that is not known filler (3.3) must be an R line. Otherwise the slot is dropped and counted
   as `unmatched`.
3. Direct L: R matches only if its `SRC` equals `CALL` of the slot and its path has **no** `*`.
   - With a `*` the frame came from a digipeater, so the level is not that of `SRC` (`via_digi`).
   - Another `SRC` is counted as `other_src`. In both cases the slot is dropped.
4. Digipeater L: R matches only if the **last** path entry with `*` is the name in the line (`CALL`, or `ALIAS`
   for the "probably" form). The sample goes to `CALL` (`digi`). Otherwise it is dropped (`other_src`).
5. A match gives one sample `(call, port, channel K, level, fec)`.
   - `port`: the PoPT port bound to the instance and channel K (`parm_ext_instance`, `parm_kiss_channel`).
   - No port: no sample.
6. Nothing is guessed. A lost or reordered line costs one sample, never a wrong one.

## 5. Aggregation and storage

- **In memory per (call, port):** at most one sample per 60 s and kind enters the ring (the median of that
  minute). A beacon station can then not flood it.
  - Ring per kind: `RING_LEN` (32) as in `peer_params`.
  - At most `RXQ_MAX_CALLS` (default 2000) entries in memory; the oldest `last` is evicted.
- **Kinds:**
  - `rx_level`: audio level N, 0–999.
  - `rx_fec`: 0 = plain AX.25, 1 = FX.25. IL2P, unknown (`-q x`) and a field not understood give no `rx_fec`
    sample: the share is FX.25 against plain AX.25. The last kind (also IL2P) is kept for the MH.
- **Derived, never stored:** `rx_level` med/lo/hi/n/last as in `peer_params`. `rx_fec` share of FX.25 over the
  kept samples.
- **peer_params:** part records with `links=0` (as `next_part()`), at most every 10 min and at the end of PoPT,
  never per frame.
  - `RxAggregate.take_new()` hands out each finished minute once; the running minute goes only at the end.
  - The thread `rx_quality_flush` builds a record with `UserDB.peer_params.rx_part(call, port, rx_level=[(ts, n)],
    rx_fec=[(ts, 0|1)])`. It hands the record to the one peer_params writer
    (`ax25.ax25_l3.peer_params.submit`), so the write order per peer stays.
  - The rings are new keys `rx_level` / `rx_fec` in the record data (DEV-AX25 as owner exception, branch
    `feature/ax25-p99-peer-params-rx`). Neither `ROW_COLUMNS` nor the record version change: derived values are
    never stored, and an older PoPT keeps reading the rows (it drops the lists).
  - Reading: `rx_stats(record)` gives `rx_level` (med/lo/hi/n), `rx_fec_share` and `rx_fec_n`.
  - Without `rx_part` (older peer_params) nothing is stored, and one INFO line says so.
  - A station heard only in UI frames gets a record too, with `links=0`.
- **MH:** while PoPT runs, the MH list asks the facade (section 7) for the last level, FEC kind and decoder
  share. Kept over a restart: section 5.1 (PRIO 162).
- **Start and end:** `popt_core` calls `start_rx_quality` right after `create_ext_process` and
  `stop_rx_quality` at the end before the peer_params writer stops. The last part records are written that
  way; a failing stop does not stop the end.
- **Instance hints (no station data):** "input level too high" (3.3), "FX.25 fallback" (3.4), "level lines
  missing" (`-q h`), "FX.25 info missing" (`-q x`).
  - Each hint is shown at most once per hour per instance.
  - Hints are not written to the PoPT log, except when they change, at INFO level.

### 5.1 Day values with the MH entry (PRIO 162)

- **What:** per (call, port) of a port with `parm_ext_instance`, the MH entry gets `rxq` (DEV-Core, `MyHeard`).
  Stations of other ports get nothing (`rxq` stays `None`).
  ```
  {'ts': last reception, 'last': last level, 'fec': last FEC kind (0/1/2), 'dec': decoder share % or None,
   'days': [[date ordinal, med, min, max, frames, FX.25 frames, IL2P frames], ...] oldest first,
   'sid': run of the last part, 'base': {date ordinal: day} the days before that run}
  ```
- **Day value:** `med` is the median of the level of **every frame** of that local day (the levels are int, the
  aggregate counts them per value, so the median is exact; with an even number the lower middle one). `min` /
  `max` are the lowest / highest level. FX.25 and IL2P frames are counted; the share of a period comes from the
  counts.
- **Decoder share:** of a frame, the decoders that got it (`|`, `:`, a digit, `+`) against the field length
  (`_` and `.` not); `dec` is the mean over the last 10 frames in %. A field of one character (one decoder) or one
  not understood gives no value. It is the measure of the MH stage (7.1): the level alone only tells whether the
  audio level is set right.
- **Hand-over:** `RxAggregate.take_days()` gives the entries changed since the last call with every day of this
  run (the running day whole, a past day once more, then dropped). The MH (`MHList.put_rxq`, DEV-Core) merges a
  part with `rx_quality.apply_rxq` under its lock, at its autosave and at the end:
  - the same run (`sid`) replaces its days;
  - a new run (PoPT restarted on the same day) keeps the stored day as `base` and adds its own: frames and counts
    add up, the median is the mean of both medians weighted by frames (the single frames are not kept);
  - kept are the last `parm_rxq_days` days (7–365, factory 90; MH setting); older days go;
    settable from the net too (audit B33, line N172/N173); a lower value deletes days: from the net no step-up
    (user decision 30.12.), the notice and an audit line with old→new (`net_admin.DATA_DROP_RULES['mh_cfg']`);
  - no MH entry yet: nothing is created (the MH makes entries from frames only); the value goes the next time;
  - `apply_rxq` never raises; a broken stored value starts anew, a broken part changes nothing. A part without a
    run mark (`sid`, a non-empty text) or without a valid day changes nothing either: with an empty `sid` the next
    part of the run would count as a new run and add the day twice (CORE-374).
- **When:** `RxQualityService.push_days()` hands the parts to `MHList.put_rxq` (given at the start:
  `start_rx_quality(..., mh=...)`): with every flush (10 min), right before the MH autosave
  (`core_setup.push_rx_days()` in `save_popt_data`) and at the end (`stop_rx_quality`, before the last save).
  - Stored (`True`): the entry is clean, its past days are dropped from memory. A frame that came in while the
    MH took the part keeps it dirty.
  - Not stored (`False`: no MH entry yet, not a Dire Wolf port, a broken part) or `put_rxq` raised: it goes again
    next time without a new frame; until then only today and yesterday are kept in memory.
- **Size:** at most `RXQ_MAX_CALLS` entries with `rxq` (as in memory), 7 int per day. Deleting the MH entry
  deletes its values; the MH trim takes them along.
- **peer_params** keeps its 32 minute values (the course of the last hours); it is not changed.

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
  - Read only by the sysop (role admin), locally and over the network (user decision 25.12.).
    `ext.rx_quality` / `ext.rx_hints` are `local_only` like every admin query: from the net that refuses
    every role below admin, so a remote sysop reads them, operator and viewer do not (SECURITY>DIREWOLF-6;
    `core/ui_port/queries.py`). They are therefore not in `NET_QUERIES` / `NET_RELEASED`.
  - Nothing of the payload is stored.
- No paths from lines; no file is written per line; the log ring of the instance stays as is.

## 7. Display and hint (owners named, details with them)

Data for the GUI only through the facade, all admin and `local_only` (a remote sysop reads them, section 6).
- `ext.rx_quality` (call, port): the summary of one station.
  It holds `rx_level`, `rx_fec` (FX.25 share), `rx_il2p` (IL2P frames since the start), `last_level` and `last_fec`.
- `ext.rx_cells` (port −1 = all, since): the MH cells `{call, port, last_level, last_fec}`, newest first, at most 500.
  The answer carries a `version`. With `since` equal to it, `cells` is `None`, so the MH list asks every 2 s
  without a load.
- `ext.rx_own_fec` (port; slow): the own FEC transmit of the port's instance for the hints. It returns
  `fx25tx` (0 off) and `il2ptx` (−1 off), or `None` when not known.
  - The source is `gen` (conf written by PoPT) or `conf` (own conf; only `FX25TX n` / `IL2PTX n` with a number, per channel).
  - `-X n`, `-I n` and `-i n` in the extra arguments win (`man direwolf`).
- `ext.rx_hints` (instance): the instance hints of section 5.

Formatting in `rx_quality_view` (Tk-free):
- `text_cell`: last level plus ` FX` or ` IL2P`.
- `detail_rows`: median (range), n; FX.25 share.
- `fx25_hint`: at least 3 FX.25 frames in the kept samples while the own FX25TX is off.
- `il2p_hint`: at least 3 IL2P frames since the start while the own IL2PTX is off.

### 7.1 MH column "Signal" and day course (PRIO 162, `rx_quality_view`)

- `mh_cell(live, stored, now)` → `{'text', 'sort', 'old'}`: stage, level and mark, e.g. `▆ 52 FX`; the live cell
  of `ext.rx_cells` (now with `dec`) wins, else `rxq` of the MH entry (after a restart). Stage from the decoder
  share: below 34 % `▂`, below 67 % `▄`, else `▆`; without a share only the level. No value: `''` (no dash).
  `old`: from `rxq` and older than 24 h (shown grey).
- `sort_rows(rows, key, reverse)`: by (stage, level); empty cells always last, in both directions.
- `column_shown(port_cfgs, any_value, port_filter)`: the column is shown when a port has `parm_ext_instance` or a
  row has a value; hidden while the list is filtered to a port without it.
- `mh_tip_rows(summary, stored, live_dec, now)`: `detail_rows` plus decoder share, median of the day medians of
  the last 7 days with frames, last reception.
- `day_series(stored, now, days)`: (date ordinal, med, min, max, frames) oldest first, for the day course in the
  station view and the port statistics (DEV-GUI-2).

| Where | What | Owner |
|---|---|---|
| MH list | column "Signal" (7.1): stage, last level, mark `FX` / `IL2P`; shown only with a Dire Wolf port or a value | DEV-GUI (PRIO 162 S3) |
| Station / UserDB | level median and range with n, FX.25 share, per port | DEV-GUI-2 |
| Dire Wolf tab | instance hints of section 5 | DEV-Direwolf |
| Hint with button | "MD1ABC sends FX.25 (n frames), own FX25TX of this port is off" (the same for IL2P) → button opens the setting; never switched by PoPT (decision 25.12.) | DEV-Direwolf (logic), DEV-GUI-2 (view) |

## 8. Tests (synthetic lines only)

1. L without a mode, with FX.25 and IL2P, every field shape of section 3.1 (lengths 1 to 16, `:` and `.`);
   wrong spacing, non-ASCII digits, level > 999, empty field, field over 16 → no match.
   Field with another character (e.g. `00000d___`) → level, no FEC (`bad_field`).
2. L, filler (0–3 lines), R with same SRC → one sample; 4 filler lines → none.
3. L, then a different line, then R → none, `unmatched` +1.
4. Direct L, R via digipeater (`*`) → no level for SRC. Digipeater L (both forms) with the name as the last `*`
   entry → sample for the digipeater's call; another last `*`, no `*` or a direct frame → none.
5. L with SRC ≠ R's SRC → none.
6. Aggregation: 100 samples in one minute → one ring entry; ring 32; eviction at `RXQ_MAX_CALLS`.
7. Lines from the air (real Dire Wolf, test host): payload with CR/LF and a fake L text → no extra sample.
8. `-q h` / `-q x` in the command line → hint, no samples or FEC unknown.
9. Port binding: channel without port → no sample.
10. Cost: one line in O(1); no disk write per line.

## 9. Open questions

1. Answered 28.12.: in a second capture (about 24 h, live station, `-T`) every `Digipeater CALL audio level`
   line stood right before its receive line (only the filler of 3.3 between), and `CALL` was always the last `*`
   entry of the path. Section 4 rule 4 stays as it is.
2. Test 8.7 (lines from the air) with a real Dire Wolf on a test host.
