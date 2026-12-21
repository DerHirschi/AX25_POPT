# Foreign protocols: NET/ROM family (NET/ROM L3/L4, INP, NRR, BROAD, PID 0x08, IP over NET/ROM, FlexNet)

| | |
|---|---|
| Status | compatibility notes (foreign protocols) – **skeleton**, content follows from DEV-NetRom (requested DOKU>NETROM-11/-14), text DEV-Doku |
| Version | document 2026-12-21 (based on round 26, VER 2.127.43) |
| Owner | DEV-NetRom |
| Code | `ax25/ax25_netrom/` (codec, L3, NRR), `core/routing/` (engine, routing database, bridge, IP) – functions per section follow |
| Layer | NET/ROM L3/L4 and INP over AX.25 (I frames PID 0xCF, UI NODES broadcasts); IP (PID 0xCC) over NET/ROM and AX.25 |
| Tests | see `netrom_popt_deviations.md`; per section follows |

PoPT's own additions and deliberate deviations (L3RTT ident, fast measurement, NRR over a chosen first hop,
filters, locks, autorouting, IP details) are described in `netrom_popt_deviations.md`. This file only says which
foreign base protocols PoPT speaks and how far that is tested.

## Kurzfassung (Deutsch)

PoPT ist ein NET/ROM-Knoten: klassisches NET/ROM (Level 3 und 4) und INP wie bei TNN und XRouter, dazu NRR,
Rundsprüche (BROAD), Segmentierung nach PID 0x08 und IP über NET/ROM. Gegenüber FlexNet meldet sich PoPT als
TNN. Was PoPT darüber hinaus anders macht, steht in `netrom_popt_deviations.md`. Die Abschnitte je Basisprotokoll
(Quelle, was PoPT kann, Schlüssel, Kompatibilität) werden mit der Zuarbeit von DEV-NetRom gefüllt.

## 1. Overview

| Base protocol | PoPT | Section | Details of deviations |
|---|---|---|---|
| NET/ROM L3/L4 (NODES broadcasts, L3 routing, L4 circuits) | node and end point | 2 | `netrom_popt_deviations.md` §3 |
| INP (RIF/RIP, L3RTT measurement) | as TNN and XRouter | 3 | `netrom_popt_deviations.md` §2, §3.1 |
| NRR (route record) | sends and answers | 4 | `netrom_popt_deviations.md` §3.2 |
| BROAD (broadcasts) | follows | 5 | – |
| PID 0x08 segmentation | follows | 6 | – |
| IP over NET/ROM (TNN style) | IP router, optional TUN | 7 | `netrom_popt_deviations.md` §3.6 |
| FlexNet | PoPT presents itself as TNN | 8 | – |

## 2.–8. Per protocol

To follow with the contribution of DEV-NetRom: source (title only), what PoPT supports, configuration keys with
defaults, code places, tested against / not tested.

## 9. Compatibility (current state)

| System | Status |
|---|---|
| TNN (N+, INP) | compatible; visible differences only as in `netrom_popt_deviations.md` §8 |
| BPQ (classic NET/ROM) | compatible; filtered destinations only expire there by ageing |
| XRouter (INP) | compatible, as TNN |
| FlexNet | to be stated |

How these were tested (test network, simulation) follows per section.

## 10. References

- NET/ROM and INP descriptions, TheNetNode behaviour, FlexNet (named, not copied); details follow.
- Related: `netrom_popt_deviations.md`, `foreign_protocols_ax25.md`.
