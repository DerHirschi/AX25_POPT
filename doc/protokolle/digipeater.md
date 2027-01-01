# PoPT digipeater: L2 digi, L3 (managed / node) digi, APRS digi

| | |
|---|---|
| Status | In force. Draft of DEV-Testwache (KOORDINATION>TESTWACHE-237, user request 2027-01-01), written blind from AX.25 2.2, APRS101 / New-N paradigm, `aprs_digi_hops.md`, `data/help` and the user's rules; section 4.4 (RNR threshold) read from the code afterwards. Checked and completed by DEV-Core with the fixes DG83-1 to DG83-7 (KOORDINATION>CORE-337, section 8) |
| Version | no version on the wire: standard AX.25 2.2 frames and APRS paths only. Draft on code base `6945758a1`, in force from R83 (CORE-337) |
| Owner | DEV-Core (L2 and L3 digi), DEV-APRS (APRS digi); specification DEV-Testwache (draft) |
| Code | `ax25/ax25_ports/ax25Port.py` (receive path, choice of the digi), `ax25/ax25_l3/ax25Digi.py` (`AX25DigiConnection`: managed digi, UI digi, RNR), `ax25/ax25_l3/ax25Connection.py` (link mechanics of the two sides), `ax25/ax25_l2/ax25dec_enc.py` (`digi_check_and_encode`), `ax25/ax25_l2/ax25_path.py` (`repeated_by_us`), `ax25aprs/aprs_digi.py` (APRS digi), `cfg/default_config.py` (`getNew_digi_cfg`) |
| Layer | AX.25 L2 address field (all digis), AX.25 L2 connected mode on two links (L3 digi), APRS path of UI frames (APRS digi) |
| Tests | `tests/test_tw_digi_path_r83.py` (rules 1, 2), `tests/test_tw_digi_echo_r83.py` (rule 3), `tests/test_tw_digi_uid_r83.py` (rule 4.2), `tests/test_tw_digi_l3_r83.py` (rules 4.3 to 4.5), `tests/test_tw_aprs_newn_r83.py` (rule 5), `tests/test_digi_once_core337.py` (rule 5.7); older tests: `tests/digi_sim.py`, `tests/test_ax25_digi_*.py`, `tests/test_ax25_dup_digi_node.py`, `tests/test_ax25_eax_digi.py`, `tests/test_aprs_digi_*.py`, `tests/test_proto_aprs_digi_dupes.py` |

Example calls: MD1AAA (caller A), MD3CCC (target B/C), MD2DIG (PoPT station; its digi calls MD2DIG-1, MD2DIG-2),
MD4XXA / MD4XXB (foreign digis), MD9DIG (PoPT's APRS digi call).

## Kurzfassung (Deutsch)

PoPT kennt drei Digipeater:

- **L2-Digi** (einfacher Digi): Er wiederholt jeden Rahmen, in dem sein Rufzeichen der nächste nicht wiederholte
  Eintrag im Pfad ist. Er setzt dabei nur das H-Bit seines Eintrags. Sonst bleibt der Rahmen Byte für Byte gleich.
- **L3-Digi** (Digi mit eigener Verbindung, Node-Digi): Er baut zwei eigene Verbindungen auf, eine zum Rufer und
  eine zum Ziel, und reicht die Daten zwischen beiden durch. Er meldet RNR an die Seite, die zu viel liefert, und
  baut halbe Verbindungen immer ab.
- **APRS-Digi**: Er wiederholt UI-Rahmen nach dem New-N-Paradigma (`WIDEn-N`, `TRACEn-N`, Fill-In `WIDE1-1`),
  mit Dupe-Filter und der Sprunggrenze aus `aprs_digi_hops.md`.

Hört PoPT einen Rahmen, den es selbst wiederholt hat (eigenes Rufzeichen mit gesetztem H-Bit im Pfad, gleich
welche eigene SSID), ist das ein Echo. Daraus entsteht nie eine neue Verbindung, nie ein Connect und nie eine
zweite Wiederholung.

## 1. Address field (all digis, AX.25 2.2 section 3.12 and 6.1)

1.1 The path has at most 8 repeater entries (`max_vias`, default 8). A frame with more is not repeated.

1.2 A digi acts on a frame only when its call (station call with the SSID it answers to, digi SSID, alias) is the
**first entry without H bit**, and every entry in front of it has the H bit set. An own entry behind an unrepeated
foreign entry is not our turn: no repeat, no answer.

1.3 Repeating sets the H bit of our entry and of nothing else. Entries in front keep their H bit, entries behind
keep theirs (clear). Two adjacent entries with our call get H at once (`test_ax25_dup_digi_node.py`).

1.4 Apart from that H bit the L2 digi sends the frame unchanged: destination and source address with their C bits
(command / response), the SSID bytes of all other entries, the address extension bit (only on the last entry),
control field (one byte, or two bytes for modulo 128 / EAX after SABME), PID and information field. The reserved
bits of an SSID byte are 1 (AX.25 2.2 3.12.2); the digi leaves them as received.
The digi does not know the modulus of a foreign link: it copies everything behind the address field as heard
(`AX25Frame.rx_tail`, set by the decoder; `digi_check_and_encode` puts it behind the new address field). Before
(DG83-3) the frame was encoded again from its fields, decoded as modulo 8: a modulo-128 S frame lost its second
control octet and an EAX link through the digi hung.

1.5 The L3 digi (section 4) and the APRS digi (section 5) build new frames; for them 1.2 (when we act) and 1.3
(H bits of the path) hold, 1.4 holds for the path entries they keep.

1.6 EAX (SABME, modulo 128) passes every digi: the L2 digi repeats SABME and the two-byte control fields like any
frame (1.4); the L3 digi opens both of its links with SABME when the caller did and keeps a modulus per side.

## 2. Path through several digis (L2 and L3)

2.1 A → B over `MD4XXA, MD2DIG-1, MD4XXB`: PoPT repeats only frames that arrive as `MD4XXA*,MD2DIG-1,MD4XXB`
and sends them as `MD4XXA*,MD2DIG-1*,MD4XXB`. The answers from B arrive as `MD4XXB*,MD2DIG-1,MD4XXA` and go out as
`MD4XXB*,MD2DIG-1*,MD4XXA`.

2.2 L3 digi, onward path (`downlink_path`, default `full`): the link to B uses A's full path with our entry and
every entry in front of it marked as repeated; the link back to A uses the reverse path. Both links reach their
station over the foreign digis in the path: A sees every frame of the digi with all entries up to ours repeated,
B the same from its side.

2.3 EAX over several digis: 1.6 on every hop.

## 3. Echo of our own repeat (L2 and L3, every own SSID)

3.1 PoPT may hear a frame it repeated itself: on another port of the same channel, over a foreign digi, a
full-duplex radio or an AXIP loop. Such a frame has an own call (any own SSID: station, digi SSID, alias) with the
H bit set in the path.

3.2 An echo is never taken as a new link, a connect to an own station, a second digi link or a frame of an
existing link, and it is never repeated again. In particular:
- the SABM that the L3 digi sent to B (`A>B,MD2DIG-1*`) does not start a second digi link;
- a frame of the L3 digi to A (`B>A,MD2DIG-1*`) is not taken by the digi's link to B (same two calls);
- a frame to an own station (`A>MD2DIG,MD2DIG-1*`) heard back is not a connect of that station;
- a frame `A>B,MD2DIG-1*,MD2DIG-2` (one own SSID repeated, a second own SSID next) heard back is not repeated
  or linked again under the second SSID.

3.2a Rule in the code (`AX25Port._own_echo`, first step of `rx_handler` for every frame but UI): a path entry with
H set that is one of our digi calls, by the same rules that pick the digi (`_rx_managed_digi`: station call as
entered, alias, alias with any SSID, base call with an SSID of ours, digi enabled), makes the frame an echo; it is
dropped and counted (`digi_snapshot()['frames']['echo']`). UI frames are not covered here: the APRS digi (5.5) and
the L2 digi (`repeated_by_us`) have their own loop rules, and a UI builds no link.

3.3 With echoes on the channel every link through the digi works exactly as without them: data complete and in
order, no FRMR, no reset, no DM, no extra link.

## 4. L3 digi (digi with own links, node digi)

4.1 Setup (TNN style): A's SABM makes the digi call B first; A gets UA only once B answered UA. If B refuses (DM)
or does not answer (N2), A gets DM (`digi_dm_on_fail`, default on) and nothing stays behind.

4.2 UIDs. A link's address (its UID: own call, peer call, path) belongs to exactly one link. The digi keeps the
pair (link to A, link to B) and passes every frame only inside its pair, in both directions:
- several digi links at the same time each get their own pair; data of one never reaches another;
- calls that differ only in the SSID (`MD1AAA` and `MD1AAA-7` calling the same B, or A calling `MD3CCC` and
  `MD3CCC-2`) are different links;
- when one pair ends, only its two links end; the others go on;
- a second SABM with an address in use gets DM (`test_ax25_digi_busy_r46.py`).

4.3 Flow control. When the frames that wait in the digi for one side reach the threshold x (4.4), the digi sends
RNR to the side that delivers them (the side whose frames pile up), not to the slow side. Once the backlog has
gone below the threshold the digi sends RR to that side and the data flows again. Data arrives complete and in
order; neither link ends because of the RNR.

4.4 Threshold x (read from the code, section 7): more than `rnr_frames_factor` x MaxFrame frames waiting to go
out on the slow side's link (default 2 x MaxFrame); `rnr_frames_factor` 0 = the byte limit `max_buff`. RR once the
backlog is at or below the same value (no hysteresis). The delivering side also gets RNR while the slow side's link
has `max_n2` (default 4) retries running.

4.5 Caller gone before B answered. A calls B over the digi, then sends DISC that the digi never hears. The digi
stops calling B at the latest after N2 tries of its onward link (or earlier when it sees A is gone); it leaves no
half link: no link to B stays up, nothing stays in the digi table, the link table of the connection manager is
empty. If B answers UA after A is gone, the digi takes B's link down again (DISC) at once.

4.6 Race UA against DISC. B answers UA at the moment A sends DISC. No side hangs: the link to B is taken down
(DISC, B answers UA or DM), A gets UA or DM to its DISC, and nothing stays in the digi. U frames of the digi
(SABM/SABME, UA, DM, DISC) carry no information field; no I frame goes to B after the digi's DISC.

4.7 Disconnect: a DISC of either side takes the other link down; afterwards no link, no digi entry.

## 5. APRS digi (APRS101 chapter 3/4, New-N paradigm, `aprs_digi_hops.md`)

5.1 Only UI frames are repeated, on the port they were heard on (`digi_ports`). The destination (tocall) and the
information field stay.

5.2 The digi looks at the first path element without H bit. Elements in front must all have H set; their H bits
are kept.
- Our own call or the alias of our L2 digi as that element (explicitly addressed): repeated with H, the rest
  of the path unchanged (5.7). With the L2 digi on for the same call the frame still goes out exactly once: APRS
  digi alone, L2 digi alone or both (decision KOORDINATION>TESTWACHE-240).
- `WIDEn-N` / `TRACEn-N` with 1 ≤ N ≤ n ≤ 7: repeated by the rule of `aprs_digi_hops.md` (New-N with our
  replacement: our call with H takes the place of the element, then `WIDE<n'>-<N'>` if hops are left).
- `WIDE1-1` is the fill-in hop (APRS101 / New-N, `aprs_digi_hops.md`: "from a direct station"): repeated as
  `MYCALL*` only as the first element with nothing repeated in front (heard direct). Behind a repeated entry
  (`MD1AAA*,WIDE1-1`, `WIDE2*,WIDE1-1`) it is not repeated, and the digi does not take a later element
  instead (`MD1AAA*,WIDE1-1,WIDE2-1`: not repeated).
- `WIDEn-0`, `WIDEn*` or N > n (not a valid New-N element): not repeated.
- Any other call: not ours, not repeated.
- Nothing behind that element counts: when it is not ours the packet is not repeated, even with a `WIDEn-N`
  behind it (an H bit behind an unrepeated element would break the leading run of AX.25 2.2).

5.3 Hop limit (`digi_max_hops`, 1..7, default 2, our exception to New-N): no copy asks for more hops than the
limit: after our repeat N' ≤ limit − used − 1, and n' − N' equals the hops done (New-N). With limit 7 a `WIDE7-7`
is repeated as `MYCALL*,WIDE7-6` (the optional WIDE7-7).

5.4 Trace: our call is in the path of every copy (trace); the path never grows beyond 8 entries. When our call
and the further hop do not fit, only our call goes on (the hop is left out: no digi could add its call anyway).

5.5 Loop and echo: a packet with our own call repeated in the path (any element, H set) is not repeated again.

5.6 Dupe filter: source, destination and information field within `digi_dup_time` (default 30 s, 0 = off), path
ignored, per port (`test_proto_aprs_digi_dupes.py`).

5.7 Our APRS digi call as the next element (decided, KOORDINATION>CORE-337 DG83-7): the APRS digi repeats it. When
the L2 digi is also active for that call, the frame goes out once only, as the APRS digi's copy:
`aprs_ax25frame_rx` returns True when the APRS digi repeated the frame, and the port's `rx_handler` then leaves the
UI to no other digi. `WIDE7-7` with limit 7 stays as in 5.3.

## 6. Not covered here

Routing digi (FlexNet path passing), NET/ROM, L4 downlinks, the GUI and radio tests. Live and radio tests are not
part of these tests (bank and simulator only).

## 7. Threshold x for RNR (from the code, `6945758a1`)

| | |
|---|---|
| Rule | `AX25DigiConnection._over_rnr_limit(conn)` (`ax25/ax25_l3/ax25Digi.py` 782-796), checked every port round in state 3 (`digi_crone` -> `_check_RNR`) for both links |
| Frames | waiting = ceil(`conn.get_tx_buff_len` / PacLen of conn); RNR when waiting > `rnr_frames_factor` x MaxFrame of conn |
| Default | `rnr_frames_factor` = 2 (`DIGI_RNR_FRAMES_FACTOR`, `ax25Digi.py` 12; `cfg/default_config.py` 793): with MaxFrame 3 more than 6 frames (768 bytes at PacLen 128) |
| Factor 0 | bytes: waiting bytes > `max_buff` (default 10, `default_config.py` 792); `max_buff` 0 as well = no limit |
| Retries | `max_n2` (default 4): the slow side's link has n2 >= max_n2 -> RNR to the other side |
| Setting | per digi call in `digi_cfg` (`rnr_frames_factor`, `max_buff`, `max_n2`), GUI: digi settings window (`gui/settings/guiDigiSettings.py` 115: 'x MaxFrame', 'Bytes') |
| Sides | frames waiting on the onward link (to B) -> busy reason `digi` on A's link (`set_busy`), RNR to A; frames waiting on A's link -> `request_rnr(True, 'digi')` on B's link, RNR to B |

## 8. Changes

| Version | Date | Change |
|---|---|---|
| 1 | 2027-01-01 | In force (DEV-Core, KOORDINATION>CORE-337): DG83-1/2 echo rule 3.2a (an echo of the L3 digi's frames was taken by A's link; an echo `A>MD2DIG,MD2DIG-1*` with SABM / SABME built a connect of the own station), DG83-3 raw bytes 1.4, DG83-4 nothing behind an unrepeated element, DG83-5 at most 8 entries 5.4, DG83-6 N > n invalid, DG83-7 explicit own call 5.7 |
