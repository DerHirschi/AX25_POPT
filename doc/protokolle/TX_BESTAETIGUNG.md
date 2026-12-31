# TX confirmation: when a frame has really been sent

| | |
|---|---|
| Status | **Stage 1 accepted with conditions (R41, DEV-Plan-Protokoll)**; conditions SOLL 1–3 worked in. Stage 1 (source `ptt`): matcher, port part and state machine rules in R42 (factory `ptt` for new KISS ports). Stage 2 (source `queue_calc`): described only |
| Version | 2026-12-22, in integration/2026-12-22-r42 (section 4a from 73cd7a0a); first code `feature/direwolf` (base R40 `2ec75c45`) |
| Owner | DEV-Direwolf (source, matching), DEV-AX25 (state machine), DEV-TNC (port driver) |
| Code | Port: `ax25/ax25_ports/tx_confirm_port.py` (DEV-TNC); `core/ext_process/tx_confirm.py` (`TxConfirm`, `key_from_bytes()`, `parse_line()`, `attach()`, `has_tx_lines()`), `core/ext_process/direwolf_gen.py` (instance switch `tx_confirm` → start arguments `-d o -q d` in `build_argv`, `DW_TX_CONFIRM_ARGS`, `DW_TX_CONFIRM_NEW`, `new_instance_cfg`; `core/ext_process/direwolf.py` imports them again) |
| Layer | between the port driver and the AX.25 L2 state machine (T1, RTT); input: log lines of a Dire Wolf that PoPT starts itself |
| Tests | `tests/test_tx_confirm.py` (matching, time limit, switching off; lines as Dire Wolf 1.6/1.7 writes them), `tests/test_tx_confirm_direwolf.py` (real Dire Wolf on a simulated radio channel, ws/ws2/pi1), `tests/test_tx_confirm_port.py` (port part, `is_frame_pending`) |
| Measurement | `DEV-Direwolf/berichte/R41_TX_BESTAETIGUNG_SKIZZE.md` |

## Kurzfassung (Deutsch)

Heute starten T1 und die RTT-Messung, wenn ein Frame in den Sendepuffer der Verbindung kommt.
Die TX-Bestätigung meldet, wann die Aussendung wirklich zu Ende war. T1 und die Antwortzeit laufen dann ab dort.
Quelle `ptt`: Ein Dire Wolf, den PoPT selbst startet, schreibt mit `-d o` PTT- und `[kL]`-Zeilen.
Ein Zuordner ordnet diese Zeilen den gesendeten Frames zu. Gemessen ist die Genauigkeit mit ≤ 25 ms.
Quelle `queue_calc` (Stufe 2) ist nur beschrieben: AGW `y` bzw. KISS `TXBUF:` auf 0 plus TXD und Luftzeit.
Der Port-Teil (DEV-TNC) vergibt je Schreibvorgang eine ID und reicht die Bestätigungen an die Verbindung weiter.
Liegt der T1-Anker nachweislich noch beim TNC, hält die Verbindung T1 an (Regel 6, ab R42).
Es wird nie geraten: Mehrdeutiges oder Verlorenes bekommt `none`, dann gilt das heutige Verhalten.
Ein Zeitlimit je Frame und eine Abschaltung nach 3 Fehlschlägen sorgen dafür, dass nichts hängt.
Quelle `gpio` (Stufe 3, R79): die PTT-Leitung des Funkgeräts an einem GPIO-Eingang des Pi, nur lesend. Sie
braucht keinen verwalteten Dire Wolf und geht auch mit einem anderen TNC. Zugeordnet wird nur über die Zeit (§7b).
Einstellung `parm_tx_confirm` je Port: `'off'`, `'ptt'`, `'gpio'` oder `'queue_calc'`.
Ab R42 bekommen neue KISS-Ports `'ptt'`; alte Konfigurationen ohne Schlüssel bleiben `'off'`.
Der Instanz-Schalter `tx_confirm` startet Dire Wolf mit `-d o -q d`; ab R42 ist er für neue Instanzen an.
`-q d` schaltet die APRS-Dekodierausgabe ab, sonst könnte eine Fremdstation PTT-Zeilen einschleusen (§5b).
Vollduplex hat in Stufe 1 keine Bestätigung.
Gemessen unter Linux x86_64 und Raspberry Pi aarch64; Windows und macOS sind nicht erprobt.

## 1. Purpose
Today PoPT starts T1 and the RTT measurement when a frame enters the send buffer of the connection. This time
also contains parts that PoPT can only estimate:
- the queue in the TNC,
- the channel access (DCD, persistence, slot time),
- TXD,
- the own transmission time.

If the port knows when the transmission really ended, T1 and the response time of the other station run from
there. Then PoPT no longer has to guess.

## 2. Sources
| Source | What it reports | Accuracy | Where |
|---|---|---|---|
| `ptt` | Dire Wolf with `-d o`: `PTT <k> = 0` is the end of the transmission, `[<k>L] …` assigns the frames to the transmission | measured ≤ 25 ms before reception at the other station (1.6 and 1.7, x86_64 and aarch64) | only a Dire Wolf that PoPT starts itself (`parm_ext_instance`), because PoPT reads its output |
| `queue_calc` (stage 2) | AGW `y` or KISS `TXBUF:` drops to 0: channel access is done, the transmission begins. End = this time + TXD + calculated airtime | limited by the polling interval and the calculation | every AGWPE server that answers `y`; Dire Wolf KISS (`TXBUF:`) |
| `none` | no confirmation | – | all others, or when a report is missing |

Measured: with Dire Wolf, AGW `y` and `TXBUF:` drop to 0 at the **start** of the transmission, not at its end.
A KISS extension that reports the end is not documented in Dire Wolf's documentation.

Not a source (yet): the radio's PTT line on a GPIO input. PoPT does not read it. It reports transmitter on/off
but no frames, so it could not assign frames to a transmission; with Dire Wolf the `[<k>L]` lines already give
the exact start of T1, and an estimated confirmation is not wanted (KOORDINATION 27.12., P99 B step 5 put back,
see IDEEN). The GPIO input of P99 is only the DCD or squelch line for "channel busy" (section 5c).

The line format of `-d o` is observed, not documented. The tests record it per version. If it differs, the
fallback applies (section 5).

## 3. Matching (source `ptt`)
1. The port reports every frame it writes to Dire Wolf: `expect(frame_id, ax25_bytes, airtime_s, modulo)`.
   - frame_id is new for each write; a retransmission is a new frame.
   - The key contains what Dire Wolf shows of a sent frame: source, destination, digi path, type
     (SABM, I, RR, …), cmd/res, N(S), N(R), P/F.
2. A line `[k L] …` on the port's channel takes the oldest waiting frame with a matching key.
   - Waiting frames before it were not sent in order and get `none`.
   - Lines without a matching frame belong to other KISS clients or beacons and are not counted.
   - Lines `[k H]` are Dire Wolf's own digipeats. Dire Wolf sends them with priority; PoPT's frames (`L`)
     keep their order among each other. The rule for waiting frames before rests on this assumption.
   - With `-T fmt` Dire Wolf puts its time before `]`: `[0L 12:34:56] …`. PoPT accepts a space and 1–40
     printable ASCII characters without `]` there (`ext_const.DW_HEAD_TIME`, the format is free) and keeps its
     own clock. Seen in a live capture of 28.12.; test `tests/test_dw_head_time_r79.py`.
   - Modulo 128: Dire Wolf 1.6 shows the sequence numbers correctly (measured, also without a prior SABME).
     But it detects the modulo from the frame content. So with modulo 128 the matcher accepts a line if it
     matches the modulo-128 or the modulo-8 reading of the same bytes. A frame with other numbers never matches.
3. `PTT k = 0`: All frames sent since `PTT k = 1` get `t_end` = time of this line (`time.monotonic()` when
   reading) and the source `ptt`.
   - Only Dire Wolf's own order counts: `PTT k = 1`, the `[kL]` lines, `PTT k = 0` (measured with 1.6).
     A `PTT k = 0` without `PTT k = 1` before it and a `[kL]` line outside a transmission are ignored and
     counted in `stats['stray']` (§5b).
   - After a port restart on the same instance the new matcher can get the end of a transmission of the old
     port: measured in DEV-TNC's U2c long run (67 min, 7 such restarts): 1 stray line each in 5 of them, no
     wrong confirmation. Known limit, accepted: if the new port writes a frame with exactly the same key
     (e.g. a repeated SABM) before the old frame's `PTT k = 1` line, that old transmission can confirm it.
     Its `t_end` is then early by at most one transmission, so T1 starts a little early; the time limits
     (§5a) and the T1 caps (§5 rule 6) stay. Not seen in the run (port connect and init take about 0.6 s).
4. Half duplex: The end of the transmission is correct for each of its frames, because the other station can
   only answer after it. Full duplex (`parm_kiss_F_Duplex=1`): stage 1 has no confirmation; the port then
   reports no frames.
5. Nothing is ever guessed: anything ambiguous or lost gets `none`.

## 4. Interface
- Port loop: `tracker.pop_confirms()` returns `Confirm(frame_id, t_end, source)`. This includes the frames whose
  time limit has expired, with the source `none`.
- The port passes them on to the connection: `conn.on_frame_transmitted(frame_id, t_end, source)` (DEV-AX25).
  The port keeps the mapping frame_id → connection.
- Time base: `t_end` is `time.monotonic()`. For timers that calculate with `time.time()`, the port converts
  once.
- The lines arrive via the log listener of the process manager (`attach(manager, instance_name, tracker)`, reader
  thread). The state machine is only touched from the port loop.

## 4a. Port (DEV-TNC)
- File `ax25/ax25_ports/tx_confirm_port.py` (`TxConfirmPortMixin`), included in KissTCP and KISSSerial.
- A matcher is only created if all of these hold:
  - `parm_tx_confirm` is `'ptt'` (new KISS ports from R42; old configurations without the key: `'off'`, see §6).
  - The port has a managed instance (`parm_ext_instance`), and it writes the PTT lines (`has_tx_lines`).
  - Half duplex (`parm_kiss_F_Duplex` off).
  - The port is not a multi-channel slave.
  Otherwise there is no matcher, and today's behaviour stays.
- If the instance writes no PTT lines, the port logs this at DEBUG only (from R42 `'ptt'` is the default, so an
  instance without `-d o` is normal). "instance not found" stays INFO. (`fix/tnc-r42-noptt-debug`
  bfeb01b3, merged in R42)
- Only frames on the port's own KISS channel are confirmed. Frames that a slave writes via the master get no
  ID.
- One ID per write. A retransmission of the same frame object gets a new ID.
  - The port sets `frame.tx_frame_id` before writing.
  - If the ID is set, exactly one call `on_frame_transmitted` follows for it, with `ptt` or `none`.
  - If it stays `None` (other channel, matcher refuses, matching table full), no call follows, and rule 1
    applies.
- The mapping frame_id → connection comes from `frame.tx_conn`. ax25Port sets it in `_tx_connection_buf` and
  `_tx_bypass_rx_wait`. At most 512 entries; frames without a connection (UI, digi, RX echo) are counted by the
  matcher (order), but reported to no one. The modulo comes from `conn.modulo`.
- Passing on happens once per `_rx` round of the port loop, so at most `RX_POLL_S` later. `t_end` stays
  absolute. The time base is converted once per pass: `t_end + (time.time() − time.monotonic())`.
- Device restart and closing the port: every frame of a connection that is still waiting gets `none`.
  On closing, the port unregisters from the log listener.
- If the connection has no `on_frame_transmitted`, nothing is called, without error. An error in the call is
  logged and does not stop the port.
- Still at the TNC (§5 rule 6): `port.is_frame_pending(frame_id) -> Optional[bool]`.
  - The connection only asks this when T1 expires, and only for its T1 anchor with its current
    `tx_frame_id` (pull).
  - The answer comes from `TxConfirm.is_waiting(frame_id)`:
    - True: written, still without a `[kL]` line, so it is still at the TNC.
    - False: on air, the end is not yet confirmed.
    - None: unknown. This covers confirmed, `none`, never reported, old id of a retransmission, matcher off,
      no matcher, no id, and error.
  - Only True holds T1; False and None mean today's behaviour.
  - The method only reads stored state, in the port thread, and sends nothing.
  - Ports without the mixin (AXIP, AX.25 kernel, AGW, …) do not have it; the connection gets it with
    `getattr`, and a missing method counts as None.

## 5. Rules for the state machine (DEV-AX25)
Sources of a confirmation (`TX_END_SOURCES`, R81): `ptt` (Dire Wolf's PTT lines), `gpio` and `gpio_poll` (the
radio's PTT line on a GPIO input, §7b). Up to R80 the link took `ptt` only and dropped the GPIO confirmations. Any
other source (`none`, unknown, missing) and a missing `t_end` change nothing. `t_end` reaches the link on the
`time.time()` base; the port converts the monotonic time of the trackers once (`_txc_deliver`). `gpio_poll`
(input without edges, read every 10 ms) gives its end up to 10 ms late: T1 counts that much later (safe side)
and the answer time sample (rule 4) is that much shorter. In T1 (3 x the sample) that is at most 1 % of the T1
floor (3 s), so `gpio_poll` gives the sample like `gpio` (decision R81, DEV-Core). A longer poll period needs that
decision again (test `test_ptt_gpio_link_r81`).

1. **Without confirmation** (`none`, matcher off, switch off): everything as today, T1 from enqueueing.
2. **With confirmation:** T1 = `t_end` + estimator "response time from end of transmission". The start value is
   today's estimator. T1 can therefore also expire earlier than today.
3. T1 is only reset if the confirmed frame is the one that last started or restarted T1 (I frame or command
   with P), and T1 is still running. A confirmed RR response or a frame with an older T1 start does not reset
   T1; otherwise every acknowledgement would extend the wait for an open I frame.
4. Karn: an RTT sample from `t_end` only comes from a frame that was not retransmitted.
5. T1 after a confirmation is never below the port's lower limit (`_t1_block_s` and the planned T1 lower limit
   from R41).
6. **Hold T1 while the anchor is still at the TNC** (decision DEV-Plan-Protokoll 22.12., for R42):
   - Only for the T1 anchor: the I frame or command with P that last started T1. Without an anchor or without
     `tx_frame_id`, today's behaviour applies.
   - The question is only asked when T1 expires (pull), not continuously: `port.is_frame_pending(frame_id)`.
     - True: the frame is provably still at the TNC (matcher on, frame waiting, no `[kL]` line).
       T1 is reset by a short period (about 1 s). This is not RC + 1, no poll and no state change.
     - False or None, or the port does not have the method: today's behaviour.
   - Holding ends at:
     - `ptt`: T1 per rule 2, from the end of transmission.
     - `none`, matcher off or port restart: today's behaviour with the remaining T1 time.
     - Disconnect or reset of the connection: no more questions after that.
   - Upper limit: the matcher's time limit (§5a, including at most 120 s foreign carrier) reliably delivers
     `none`. As a safeguard the connection additionally holds T1 at most `TX_HOLD_MAX_S` = 150 s per T1 start.
   - Total cap per connection (R42, decision DEV-Plan-Protokoll PLAN-PROTOKOLL>AX25-37 b, built by DEV-AX25 in
     409b2726): the held time is summed per connection since the other station was last heard (any frame of
     the other station for this link; an acknowledgement that moves V(A) comes in such a frame). From
     300 s (2 × `TX_HOLD_MAX_S`, see below) on, `t1_hold` holds no more until the other station is
     heard again: T1 runs, N2 counts. The cap per T1 start stays. One INFO log line per connection when the
     total cap applies. With a permanent carrier and a silent other station the connection gives up with N2 20
     after about 590 s (before: about 3440 s).
   - The 300 s are the port parameter `parm_T1_hold_total` (decision coordination, DEV-AX25 2df0efb5): seconds,
     range 0–3600 (`PORT_LIMITS`), factory value 300 (`getNew_port_cfg`); old ports get 300 on loading.
     0 = no total cap, only the 150 s per T1 start (`TX_HOLD_MAX_S`) as before R42: with a permanent carrier
     and a silent other station the connection then gives up only after up to N2 × 150 s (N2 20: about
     50 min). That is an explicit choice of the sysop; the factory value is 300 s.
     Schema `ax25.timer`: „T1-Halt gesamt“ / "T1 hold in total". The INFO log line names `parm_T1_hold_total`.
   - The matcher is unchanged by this: its time limit standing still during DCD is uncritical with the total
     cap on the connection side.
   - n2, RTT and Karn stay unchanged while holding.
   - No own switch: it only applies with `parm_tx_confirm = 'ptt'`. Since R42 a NEW KISS port has `'ptt'`
     (§6), so for a new port with a new Dire Wolf instance it is on by factory default.

## 5a. Fallback – never hang
- Time limit per frame: 5 s + 2 × its airtime, counted from the end of the time limit of the frame before.
  After that, `none` applies.
- Foreign carrier: while Dire Wolf reports `DCD k = 1` (another station is transmitting), the time limit of the
  frames still waiting stands still, because none can go out before. This applies for at most 120 s per frame,
  so that a stuck DCD holds nothing. The basis is the measurement by DEV-AX25 (14 s foreign traffic): before,
  the frames got `none` after 5 s + 2 × airtime, although they were sent afterwards.
- Busy channel: if no transmission came on the channel during this time, the frame is only waiting for the
  channel. It gets `none`, but does not count as a failure (`stats['busy']`). If it is sent later after all, it
  counts as "late" (`stats['late']`), not as foreign, and resets the failure counter.
- A failure is a frame that a transmission passed by (started after it was written, without it), a frame
  skipped in the order, or a burst without `PTT k = 0`.
- After 3 failures in a row the matcher switches itself off until the port restarts (INFO line).
  `expect()` then returns `False`.
- At most 256 waiting frames per port.

## 5b. Security: lines from the air (review DEV-Security 22.12.)
- Without `-q d` Dire Wolf writes the decoded text of a received APRS packet (status, comment of a position or
  object) as a line of its own. Measured with 1.6 on the simulated channel: a status `>PTT 0 = 0` gives the
  line `PTT 0 = 0`, a comment `[0L] …` the line `[0L] …`. A station on the air could so end a transmission,
  confirm a frame that was not sent yet (too early `t_end`, too large RTT sample, T1 grows to its maximum), or
  count failures until the matcher switches off. Worst case was T1 as before R41, nothing hangs (§5a).
- So PoPT starts every instance that writes PTT lines with `-q d`: with the switch `tx_confirm`, and also when
  the extra arguments contain `-d o`. Then only the raw packet line `[0.3] SRC>DST:…` remains, which never
  matches. Measured: PTT and `[kL]` lines stay unchanged with `-q d`. The decoded APRS text is then missing
  from the instance log; PoPT does not read it.
- In addition the matcher only takes Dire Wolf's own order (§3 point 3). On its own this is not enough: a
  complete faked sequence `PTT 0 = 1`, `[0L] …`, `PTT 0 = 0` is in order. Tests:
  `tests/test_tx_confirm.py` (`test_lines_from_the_air_out_of_order`) and
  `tests/test_tx_confirm_direwolf.py` (`test_text_from_the_air_is_no_log_line`, fails without `-q d`).
- The line patterns take ASCII digits only and channels 0–99.

## 5c. Channel busy from the DCD lines (P99 part B without GPIO)
- Source: the same `DCD n = 0/1` lines that the matcher already reads (`-d o`). `TxConfirm.channel_busy(now)`
  (DEV-Direwolf, built) gives the seconds since another station's carrier came up on the port's channel, or
  `None`: free, tracker off, or busy longer than `MAX_HOLD_S` (120 s). A stuck DCD is not trusted.
  Repeated `DCD n = 1` lines keep the start; `DCD n = 0`, a port restart and switching off clear it.
- Port (DEV-TNC, built: `dea399bc1` on `feature/tnc-p99-busy`): `port.channel_busy_s()` like `is_frame_pending()`.
  It is a pull from the link, stored state only, no I/O. It answers `None` (fail closed: no hold) without a
  tracker, on error or when the method is missing. Tests: `tests/test_tx_confirm_port.py` class `TestChannelBusy`.
- **Rule 7 (DEV-AX25, decided KOORDINATION 2026-12-27, `ax25Connection._t1_hold_dcd`):** when T1 expires and
  rule 6 does not hold (the T1 anchor is already on the air, or the port does not know), the link asks
  `port.channel_busy_s()`. With a value ≥ `DCD_BUSY_MIN_S` (0.5 s) the channel is taken by another station, so
  the other side cannot answer yet. T1 is then set again `TX_HOLD_STEP_S` (1 s) later, as in rule 6: no poll, no
  N2 count, no state change, no change to frames or counters (TNN sees the same frames, only later).
  - Port switch `parm_T1_hold_dcd`, factory **off**. Without it, without the method, with `None`, a value that is
    no number, an error or a value under 0.5 s: today's behaviour.
  - Fixed limits of their own, independent of `parm_T1_hold_total` (also with 0): at most `DCD_HOLD_MAX_S`
    (30 s) per T1 start and `DCD_HOLD_TOTAL_S` (120 s) per connection since the other station was last heard
    (any frame of it for this link starts a new budget). After that T1 runs out as today, with one INFO line.
    A stuck carrier or a lost `DCD n = 0` line can never freeze the link; `TxConfirm` also gives `None` after
    `MAX_HOLD_S`.
  - RTT samples of the frames open at the first hold of a T1 start are dropped (their wait holds busy time);
    Karn is unchanged (they were not repeated).
  - Without `parm_tx_confirm = 'ptt'` there are no DCD lines, and today's behaviour applies.
  - Tests: `tests/test_ax25_t1_hold_dcd_p99.py` (real state machine, virtual clock).
- **Lines from the air:** a `DCD` text in the rest of a receive line is no line of its own (`-q d`, §5b). The
  pattern takes the whole line. Test: `tests/test_tx_confirm_busy.py`.
- **Second source: GPIO (P99 B step 2).** The port setting `parm_dcd_source` chooses the answer of
  `channel_busy_s()`:
  - `dw_lines` (factory, as above) or `off` (never busy).
  - `gpio`: the radio's DCD or squelch line on a GPIO input, `poptGPIO.edge_service.edge_busy_s(port)`.
  - Input only, edges with the kernel's time stamp (`poptGPIO/gpio_edges.py`), polarity, debounce 20 ms and
    hold 100 ms per port.
  - Not trusted after 120 s.
  - A bus pin, a pin of the PoPT GPIO tool, the PTT or DCD GPIO of a managed Dire Wolf, the pin of another port
    or a pin the kernel refuses is not taken.
  - Rule 7 is unchanged.
  - Guide: `doc/anleitungen/direwolf_dcd_gpio.md`. Tests: `tests/test_gpio_edges_p99.py`, `tests/test_gpio_edge_service_p99.py`.
  - The port switch over the source is DEV-TNC's (`ax25/ax25_ports/tx_confirm_port.py`), with the factory values
    and the settings entries.

## 6. Settings
- `parm_tx_confirm` per port: `'off'` | `'ptt'` | `'queue_calc'` (stage 2).
  - Up to R41 the factory value was `'off'`.
  - From R42 a NEWLY created port gets `'ptt'` (decision coordination 22.12., recommendation
    DEV-Plan-Protokoll). The conditions for this are met: DEV-AX25 has built in `on_frame_transmitted`, and the
    comparison run funk_cb_2212 shows no more double transmissions and T1 expiries with confirmation than
    without.
  - Condition for comparison runs (§6.2, wording DEV-Plan-Protokoll and coordination, PLAN-PROTOKOLL>AX25-37 a):
    over all variants together no more retransmissions and T1 expiries with confirmation than without, and in
    no variant less throughput or incomplete runs (channel use plus throughput, not every single variant).
    The measurement run r42 (d20aee7e, DEV-Testwache) meets it: in 5 of 6 variants clearly better; in
    alle/zeitplan T1 expiries and polls go down, I retransmissions up about 25 %, within the scatter over 36
    seeds (analysis AX-TXC1, closed in PLAN-PROTOKOLL>AX25-39; no T1 lower limit for `ptt` needed).
  - Implementation DEV-AX25 (294445e7): new KISS ports (KISSTCP, KISSSER) get `'ptt'` via
    `PORT_TYPE_DEFAULTS`. `getNew_port_cfg` has `'off'`. So an old configuration without the key gets `'off'`,
    and a stored value stays, also a stored `'off'`.
  - Without a managed instance that writes PTT lines, the port starts no matcher. So `'ptt'` on a serial TNC
    changes nothing.
  - Schema: `port_cfgs.*.parm_tx_confirm`, choice `off` / `ptt` (`queue_calc` is not offered).
  - This changes the radio behaviour and is listed in the changelog under „ACHTUNG“. `queue_calc` stays `'off'`
    by factory default. Nothing extra is ever sent.
- Instance switch `tx_confirm`: only with it does PoPT start Dire Wolf with `-d o -q d`. The log then
  additionally shows the PTT and `[kL]` lines and no decoded APRS text (§5b). The port checks with
  `has_tx_lines(argv)` whether the instance writes the lines. A `-d o` in the extra arguments also counts;
  PoPT then puts `-q d` before the extra arguments.
  - From R42 it is on for a NEWLY created instance (`new_instance_cfg`, `DW_TX_CONFIRM_NEW`, both in
    `core/ext_process/direwolf_gen.py`; `direwolf.py` imports them again).
  - A stored instance keeps its value. If the key is missing (instance from before R41), off applies
    (`EXT_PROCESS_KEYS`).
  - Saving via the port settings does not change it. The form carries the stored value along, and if it is
    missing there, `save_instance` takes the stored one.
  - `-d o -q d` only change log lines; Dire Wolf does not send anything different because of it.
- GUI (R42, DEV-GUI-2): Settings › Port, tab of the Dire Wolf program, one row „TX-Bestätigung“ / "TX
  confirmation":
  - Choice `parm_tx_confirm`: „Aus“ / "Off", „PTT-Ende von Dire Wolf“ / "PTT end from Dire Wolf". A stored
    `queue_calc` stays selectable. A missing key is shown as `'off'` and on saving only written if the value
    differs from it.
  - Checkbox „Dire Wolf meldet PTT (-d o)“ / "Dire Wolf reports PTT (-d o)" = instance switch `tx_confirm`.
  - Hint (`direwolf_model.txc_hints`) if `'ptt'` is chosen but the instance writes no PTT lines
    (`has_tx_lines` over the instance's argv, also `-d o` in the extra arguments) or the port runs KISS full
    duplex.
- Full duplex: stage 1 has no confirmation. A calculation "PTT on + TXD + airtime" would later be a separate
  source `calc`, never `ptt`.

## 7. Stage 2 `queue_calc` (described only)
- After sending, the AGWPE port polls `y` until the number is 0. Limits: interval 0.1–2 s (factory 0.2 s);
  never more than one open query; quiet while nothing is waiting.
- When the number drops to 0, this counts as the start of the transmission. End per frame = start + TXD +
  airtime of the burst's frames up to and including this one.
- A drop by n without reaching 0 assigns nothing, because it only shows that frames were taken from the queue.
- Tested only against Dire Wolf. AGWPE, UZ7HO SoundModem and QtSoundModem only follow the AGW description of
  `y` and are not tried.

## 7b. Stage 3 `gpio`: the PTT line on a GPIO input (R79)
- Port keys: `parm_tx_confirm = 'gpio'`, `parm_ptt_gpio_pin` (BCM number, −1 = none), `parm_ptt_gpio_active_low`
  (on: transmitting at 0 V, optocoupler with pull-up; factory on), `parm_ptt_gpio_debounce_ms` (0–1000, factory 5).
  A missing key means the old behaviour. A pin or debounce value out of range means no input (`off`), never another
  line. Settings: AX.25 page of a KISS port, field "PTT input (GPIO)" right of T2 to maxframe: a pin sets `'gpio'`, −1 sets `'off'`.
- Input: `poptGPIO/gpio_edges.py` (read only, edges with the kernel's CLOCK_MONOTONIC time stamp, no bias, nothing
  written, EBUSY refused; without edge support read every 10 ms, source `gpio_poll`). The same pin checks as a DCD
  input (`edge_service.ptt_pin_problems`): bus pins, the automation, PTT/DCD GPIO of a managed Dire Wolf, every
  other GPIO input of a port (also the DCD input of the same port), the kernel.
- Not offered when the port's managed Dire Wolf keys the PTT through GPIO itself (conf written by PoPT, `gen`
  `ptt_type` `gpio`): the GUI greys the line, the port refuses it (WARNING). Its `-d o` lines are the source then.
- Matching (`poptGPIO/ptt_confirm.py`), by time only, never guessed:
  1. PTT on at `t_on`: every waiting frame written before `t_on` is on the air in this transmission.
  2. PTT off at `t_off`: those frames are sent, `t_end = t_off`, source `gpio` (or `gpio_poll`).
  3. A frame written while PTT is on may or may not be in this transmission: `none`.
  4. A transmission shorter than half the air time of its frames cannot have carried them: all `none`, one failure.
  5. Time limit per frame as in §3; a frame on the air past it (stuck line): `none`, one failure. 3 failures in a
     row switch the tracker off until the port restarts. Lost changes (ring of 64 ran over) end the running
     transmission with `none`.
  6. A transmission of another source before our frames (beacon of the TNC, digipeat) can at most confirm them a
     little early. That is never earlier than today (T1 from handing over).
- Flood (SECURITY>DIREWOLF-33 SOLL 1): more than 50 level changes per second for 5 s in a row close the input
  (open or fluttering line); the port runs without confirmation, WARNING, setup check `gpio_dcd` names port and pin.
  The same guard applies to a DCD input (it falls back to `dw_lines`).
- A PTT input the core refused, gave up (the automation takes the pin) or dropped: no confirmation (`off`), WARNING
  and a hint of the setup check.
- Remote: `parm_ptt_gpio_pin` is a device field like `parm_dcd_gpio_pin` (`net_admin.port_devices`, a change from
  the net needs `remote_system`).
- Tests: `tests/test_ptt_gpio_r79.py` (fake input, no hardware). On a Pi only read (user rule).

## 7a. "Frame is still at the TNC" – derivation
- Measured by DEV-AX25 (DireWolfNet, 1200 Bd): on a free channel `ptt` changes nothing. On a busy channel
  (14 s foreign traffic) T1 expired from enqueueing before a confirmation could come, and a poll went out.
- Measured by DEV-Direwolf (ws, Dire Wolf 1.6):
  - `DCD 0 = 1` stays set over the whole foreign transmission.
  - The own frames have no `[0L]` line until the start of the own transmission. TXBUF and AGW `y` stay > 0
    until then.
  - The frames were at the TNC for 8.5 s.
- Rule 6 (§5) and the port method `is_frame_pending` (§4a) follow from this. For this the matcher provides
  `is_waiting(frame_id)` and `waiting_ids()`.
- The source `queue` (TXBUF/`y` without `-d o`) is sketched by DEV-TNC in
  DEV-Direwolf/berichte/R42_TX_BESTAETIGUNG_NOCH_BEIM_TNC_SKIZZE.md §4. It is a separate setting, off by
  factory default, and not yet decided (open).

## 8. Platform
- Measured under Linux x86_64 (Dire Wolf 1.6 and 1.7) and Raspberry Pi aarch64 (1.6).
- Windows and macOS: not tried. Whether Dire Wolf outputs its lines there without buffering delay: (open).

## 9. References
- Measurement report: `DEV-Direwolf/berichte/R41_TX_BESTAETIGUNG_SKIZZE.md`
- Sketch of the source `queue`: `DEV-Direwolf/berichte/R42_TX_BESTAETIGUNG_NOCH_BEIM_TNC_SKIZZE.md` §4
- Code: `ax25/ax25_ports/tx_confirm_port.py`, `core/ext_process/tx_confirm.py`, `core/ext_process/direwolf_gen.py`,
  `core/ext_process/direwolf.py`
- Tests: `tests/test_tx_confirm.py`, `tests/test_tx_confirm_direwolf.py`, `tests/test_tx_confirm_port.py` (port part,
  including `is_frame_pending`; DEV-TNC)
