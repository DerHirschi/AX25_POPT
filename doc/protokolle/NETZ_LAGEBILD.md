# Network picture and route search (Netz-Lagebild, PRIO 101)

| | |
|---|---|
| Status | Specification, released by the user over KOORDINATION (26.12.) with changes: the NET/ROM view stays apart from the picture (§3.4), a NET/ROM route search with a chain of hand connects is new (§6). Read by DEV-Security: facade released (SECURITY>KOORDINATION-420, no MUST), three SHOULD taken in (§4.3, §4.4, §8). Built: stage 1 (`core/netgraph` model and both searches), stage 2 D1–D4 (`core/netgraph/live.py`, config area `net_live_edges`) and the facade (`core/netgraph/sources.py`, `netgraph_ui_port.py`). Open: Pacman as a view of `net.live_edges` (DEV-GUI), `fern_gui.md` section. Target R70. |
| Version | No wire change. Nothing in this document sends a frame, except the NRR check of §6.6, which is the existing command `routing.trace` and runs only on a click. |
| Owner | DEV-Core (core/netgraph, live paths, facade `net.*`); DEV-GUI (Pacman as a view, §4.6), DEV-GUI-2 (picture, map, route window), DEV-Security (§8), DEV-Testwache (§10) |
| Code (planned) | `core/netgraph/` (model, merge, rules, search, limits), `core/netgraph/live_edges.py` (D4), `core/netgraph/netgraph_ui_port.py` (facade); hooks in `core/connection_manager.py` and `ax25/ax25_l3/ax25Connection.py` (typed `livepath`) |
| Background | Sketch `DEV-Core/berichte/SKIZZE_PRIO101_CORE.md` (26.12.), review `DEV-GUI/berichte/REVIEW_PACMAN_PRIO101.md` §5 (D1–D6), decision D4 of the coordination (26.12.) |
| Tests | §10; core tests `tests/test_netgraph_*.py`, independent tests of DEV-Testwache |

Example calls: MD1NOD (own node, alias NOD1), MD2NBA and MD3NBB (NET/ROM neighbours), MD4DST to MD6DST (distant nodes), MD7USR and MD8USR (users), MD9DIG (digi). Addresses from RFC 5737 only.

## Kurzfassung (Deutsch)

- Der Kern baut auf Anfrage **einen Netzgraphen** aus allen eigenen Quellen: MH mit Digi-Pfaden, eigene Verbindungen, Weiterconnects, die gelernten Pacman-Kanten und, nur wenn eingeschaltet, NET/ROM und das Netz-Inventar. Die GUI zeichnet nur.
- Jede Kante hat eine **Schicht** (AX.25, Weiterconnect, live, NET/ROM) und eine **Gewissheit** (gesichert, gemeldet, unsicher). Ein Weiterconnect aus einem Knotentext wird nie stillschweigend zu „gesichert“.
- **NET/ROM bleibt getrennt:** Im Lagebild ist es eine eigene Schicht, ab Werk aus, nur zum Vergleich. Die NET/ROM-Sicht bleibt der NET/ROM-Reiter (`routing.snapshot`).
- **Die gelernten Pacman-Pfade wandern in den Kern** (D4). Eine Kantenliste mit Art, Zeit und Zähler ersetzt `gui_pacman`. Die alten Daten werden einmal übernommen.
- **Zwei Routensuchen, beide nur lesend:**
  - `net.route` findet einen AX.25-Weg und schlägt `C ZIEL via D1 D2` vor.
    Seit PRIO 144 findet es auch gemischte Ketten über Nodes: zuerst AX.25 bis zu einem Node, dort `C` weiter, auch über mehrere Nodes. Jede Stufe hat ihren eigenen Text zum Tippen (§5.4). Gesendet wird nichts.
  - `net.nr_route` findet über NET/ROM eine Kette von Hand-Connects (`C MD2NBA`, dann `C MD4DST`, dann `C MD7USR`). Sie hat höchstens 8 Glieder und keine Schleifen, und jedes Glied hat Gewissheit und Begründung.
- Es gibt **keinen automatischen Connect**. NRR läuft nur auf Klick, über den vorhandenen Befehl `routing.trace`.
- In Stufe 1 ist alles nur lokal (`local_only`). Für Fern-GUI und Web braucht es die Lesung durch Security.

## 1. Principles

1. **Read only.** No query of this document changes a setting, a table or a connection. A route is a suggestion: text the user may type, never executed by PoPT. The only exception is the NRR check (§6.6), which sends frames and therefore runs only when the user clicks it.
2. **One truth in the core.** The core builds the graph and the searches; GUI, remote GUI (S4) and later Web (PRIO 100) only draw. The core is Tk-free, `core/netgraph` imports nothing from `gui/`.
3. **Every edge says how sure it is.** A hop the station heard itself is never mixed up with one that another node reported or that came out of a node's text. A search never takes an uncertain edge silently: the result names it (§5.3, §6.4).
4. **Separate views.** The network picture (`net.graph`) is AX.25, onward connects and live paths. NET/ROM is its own layer `netrom`, off by default and always marked; the NET/ROM view of its own stays `routing.snapshot` and the NET/ROM tab.
5. **Short locks.** The sources are copied under their own locks, each copy short (target < 20 ms at station size); building and searching run without any lock, in the job thread of the facade (slow queries).
6. **Limits everywhere** (§9): nodes, edges, hops, chain links, answer size, cache. A limit reached is said in the answer (`truncated`), never hidden.

## 2. Sources

| Source | Where | Gives | Certainty | Layer |
|---|---|---|---|---|
| MH with digi paths | `MyHeard.route`, `all_routes`, `path_stats` (ax25/ax25_util/ax25MHList.py) | station → digis (H bit) → us, per path first/last/frames | `proven` for the hops up to the last repeated digi | `ax25` |
| Own AX.25 connections | connection manager, `conn.via_calls` | us → digis → station, live | `proven` | `ax25` |
| Onward connect | `fwd_connect.FwdConnect.hops`, `conn.call_unproven` | node → reached call, from the node's text | `uncertain` before §3.3 | `onward` |
| Live edges (D4, §4) | `core/netgraph/live_edges.py` | edges of all own channels: digi, node_ax25, netrom, uncertain | as stored (`proven` flag) | `live` |
| NET/ROM neighbours | `RoutingDB.peers` | own link, port, digis, state, quality | `proven` (link up) | `netrom` (§3.4) |
| NET/ROM destinations | `Peer.routes`, `getquality`, `find_best` | per destination: neighbour, transport time | `reported` | `netrom` |
| NRR results | `engine.nrr.get_results()` (`hops`) | whole NET/ROM way, round trip time | `proven` while fresh (§6.3) | `netrom` |
| Heard NODES broadcasts | `engine.heard_nodes` | sender, port, alias, `digis_h` | `reported` | `ax25` (sender is heard) |
| L4 circuits | `NetRomL4.active()` | l3node, state, srtt | `proven` (live) | `netrom` |
| Net inventory (off by default) | `core/net_inventory`, SQL `net_link` / `net_station` | edges with first/last/n, positions | as its kind, `uncertain` when older than `since_h` | its kind |
| Positions | user DB lat/lon, APRS node table, user DB / MH locator, inventory | position with its origin | — | — |

Positions, in this order (§7 of the sketch): user DB lat/lon → APRS position → locator (centre of the field, `approx`) → inventory. The origin always comes with the position; a station without one is in the scheme only, not on the map.

## 3. Graph model

### 3.1 Station and edge

```
Station: call, alias, typ (own|digi|node|bbs|user|unknown), sources {mh, conn, live, nr, nrr, l4, inv, aprs},
         last (epoch s), pos (lat, lon, src, approx) or None
Edge:    a, b, layer, cert, sources, first, last, n, port (-1 = unknown), quality (NET/ROM 0..255 or None),
         rtt_ms (NRR/L4 or None), dir ('ab'|'ba'|'both'), kind (live edges only)
```

### 3.2 Layers

| layer | Meaning | In `net.graph` |
|---|---|---|
| `ax25` | one AX.25 hop: heard directly, over a digi, own connection, heard NODES broadcast | always |
| `onward` | onward connect over a node, kind unknown (§3.3 rule 3) | always |
| `live` | an edge of the live edge list (§4), with its `kind` | always |
| `netrom` | NET/ROM: own links (`netrom_link`), NRR ways (`netrom_link`), logical routes "X over neighbour Y" (`netrom_route`, no physical hop) | **only with `layers` containing `netrom`; off by default** |

The NET/ROM layer carries a sub-kind in `kind` (`netrom_link` / `netrom_route`). A GUI draws it apart (own colour, own legend line "NET/ROM, for comparison").

### 3.3 Classifying an onward connect

In this order:
1. The reached call (or alias) is a known NET/ROM node (`RoutingDB.nodes`) and the node before it is one of our neighbours or stands in an NRR way: `kind=netrom`, `cert=reported`, hint "probably NET/ROM".
2. The reached call is in the MH of the port with a path over the node before it: `kind=node_ax25`, `cert=reported`.
3. Else: `kind=uncertain`, `cert=uncertain`.

A call with `call_unproven` stays unproven: it is never merged into a proven station, its station gets the flag `?`.

### 3.4 Certainty

- **`proven`**: heard by the station itself with the H bit; own connection; own NET/ROM link in state `up`; NRR way younger than `NRR_PROVEN_S` (§9); live L4 circuit; a live edge stored with `proven=True` (digi of an own connection).
- **`reported`**: reported by another node: NODES routes, heard NODES broadcasts, digi paths of frames not to us with complete H bits, onward connects after rule 3.3-1/2, NRR ways older than `NRR_PROVEN_S`.
- **`uncertain`**: text of a node (rule 3.3-3), `call_unproven`, data taken over from `gui_pacman`/`netplan` (§4.5), inventory older than `since_h`.

### 3.5 Merge

- Calls: upper case, `-0` dropped, SSID kept. The alias is shown, never a key (two nodes may share an alias).
- The same (a, b, layer) from several sources: the strongest certainty wins; sources and times are joined, `n` added.
- Direction: MH paths count as station → digis → us. Drawn without direction; `dir` stays for the searches (a digi may be heard one way only).
- Age: `since_h` (default 24, 1–720) for live sources; NET/ROM by its own obsolescence; inventory only with `history_days` > 0 and only when it runs.

## 4. Live paths in the core (D1–D4)

### 4.1 Typed `livepath` event (D2, D3)

The event `livepath` gets two fields; the old fields stay for older readers:
- `my_call`: the own call of the connection (instead of the GUI's "HOME");
- `hops`: `[[call, kind, proven, alias]]`, `kind` in `digi` | `dest` | `node_ax25` | `netrom` | `uncertain`.

An accepted connection sends its digis (`digi`, proven) and the station (`dest`, proven unless `call_unproven`). An onward connect (`ax25Connection`, the node's "connected to") sends the reached call with the kind of §3.3 and `proven=False`.

Built (R70): both sites call `core/netgraph/live.learn_livepath` before they publish (the core learns, the event goes out as before, a failure to learn is logged and never stops the connection); `onward_kind` gives the kind of §3.3. A "reconnected to" back to a call already in the channel's path goes back there and learns no edge. Channel 0 keeps no path (many connections share it): an onward hop there is not learnt.

Since R83 (CORE-FWDCONN-R83, WEITER_CONNECT 3.7.4), an onward connect updates the channel's path at once. Its edge
is learnt only when the next prompt or C text of the node names the reached call (`learn_onward_edge`). Otherwise
the connect is "nicht eindeutig" and gives no edge.

### 4.2 Path per channel (D1)

The snapshot `channels` gets the field `path` per channel: `[{call, kind, proven, since}]`, the current link last, at most `LIVE_PATH_HOPS` (32). A reset (disconnect) empties it. A GUI that starts while connections run (local restart, remote GUI) reads it instead of starting at "HOME".

### 4.3 Edge list (D4)

The core fills it itself on every typed event; no GUI writes it any more (`mh.netplan_add` is not called for new data).
- Edge: (a, b, port, kind) with `first`, `last`, `n`, `proven` (true once any event proved it).
- Limits: `EDGES_MAX` 5000 in all, `EDGES_PORT_MAX` 1000 per port, `EDGE_NEXT_MAX` 64 successors per node. When a limit is reached, an edge with `proven=False` goes first (the oldest `last` of them); a proven edge goes only when no unproven one is left in that limit (Security SHOULD 3: a flood of node texts cannot push out what the station proved itself).
- Names: a call (3.5) or a NET/ROM alias; anything else (empty, longer than 9 characters, control characters, "HOME") is refused and counted.
- Only edges of the current connection are learned, with its port (review F5).

### 4.4 Storage

Own config area `net_live_edges` (DEV-Config schema), written like `netplan` (autosave, no write per event): `{version: 1, migrated: bool, edges: [[a, b, port, kind, first, last, n, proven]]}`. Loading checks every field; a broken entry is dropped and counted, never raises.

**Never exported** (Security SHOULD 2): the area is a picture of this station's net. The config export leaves it out (`cfg/cfg_transfer.py` `NOT_EXPORTED_PATHS` or the runtime sections of `cfg/schema`), an import keeps the local area as it is; neither PRP nor Web hands it on.

### 4.5 Taking over the old data (once)

At the first start with this version (marker `migrated` false):
- every edge of `gui_pacman` (all channels) and of `mh.netplan` becomes an edge with `kind=uncertain`, `proven=False`, `first=last=` time of the takeover, `n=1`;
- "HOME" becomes the own call of the port when it is unique, else the main call;
- the old areas stay as they are until after the next release (way back possible); `migrated` prevents a second takeover.
- the takeover is written at once (the area with `migrated` true); the autosave writes the area only when the list changed (`dirty`).

### 4.6 Snapshot `net.live_edges`

(Named `livepath.edges` in the first draft; renamed so that every name of the module is in the area `net`, core/ui_port/REGISTRIEREN.md 3.)

Role viewer, `local_only` in stage 1 (§8), `dirty_on=('livepath',)`, with a version for `snapshot_versions` (fern_gui.md §5.1b). Content: the edge list, newest first, at most `EDGES_MAX`. Pacman becomes a pure view of it (choose a channel, draw a part); `pacman_store` keeps only seed and layout (DEV-GUI).

## 5. AX.25 route search `net.route`

### 5.1 Graph

Layers `ax25` and `live` with kind `digi` only: real AX.25 hops. Onward connects are no AX.25 hops; NET/ROM is not searched here (that is §6).

### 5.2 Modes

- `short`: fewest hops (breadth first).
- `best`: Dijkstra, cost per hop `AX25_HOP_COST` (100) plus an age charge (`last` older than 6 h: +50, older than 24 h: +100) and a charge for little traffic (`n` < 3: +50); certainty factor `reported` ×1.5, `uncertain` ×3.
- `safe`: like `best`, `proven` edges only.
- `all` (default): the three, the same way only once.

### 5.3 Result

```
{dest, dest_known, paths: [{mode, kind, cost, hops: [[a, b, cert, cost, reason, link]], connect, stages}], nearest,
 truncated}
```
- `connect`: `C MD7USR via MD9DIG` on the port of the first hop (`port_id`); at most 8 digis (AX.25), longer ways are left out with the reason `too_many_digis`.
- Not found: `paths` empty, `nearest` = `{call, reason}` with `reason` in `no_route`, `limit` (search room full), `no_start`, `no_dest`. Stage 1 names the start; a "closest reached station" needs a distance the graph does not have (a later stage with positions).

### 5.4 Mixed chains over nodes (PRIO 144, R75)

`net.route` also finds chains that leave AX.25 at a node: AX.25 (over digis) to node X, there `C Y`, and on over
more nodes. No new arguments; the graph of `net.route` carries all layers (`ROUTE_LAYERS`, NET/ROM included).
Contract with DEV-GUI (A1 ChainPanel, GUI>PRP-11).

- **Links** (`ax25_route.link_kind`): `digi` = an AX.25 hop (layer `ax25`, live `digi`; also the last hop);
  `node_connect` = a connect at a node (layer `onward`, live `node_ax25` / `uncertain`); `netrom` = NET/ROM at a
  node (layer `netrom`, live `netrom`). Node links have a direction (`dir` of the edge: from the node onward).
- **Stages:** stage 1 is always AX.25 from the own station, at least one hop, at most `AX25_DIGIS_MAX` (8) digis.
  Each node link after it is a stage of its own, typed at the node it starts from. A node link never starts at the
  own station (our NET/ROM link to a neighbour is stage 1 as AX.25), and an AX.25 hop never follows a node link.
- **Limits:** at most `max_hops` (12) links in all; no loops (a call once per chain, also across the two phases);
  search room `SEARCH_NODES_MAX` (2000) states (call, phase), reached it sets `truncated`.
- **Cost:** `hop_cost` (§5.2) for every link, plus `STAGE_COST` (50) per stage after the first: an AX.25 way of the
  same cost wins. `short` counts links; `safe` takes `proven` links only (skipped when the `best` chain is all
  `proven`: the same chain).
- **Order:** the AX.25 ways first, as before; then the mixed chains (mode short / best / safe), only with at least
  one node link and when not already in the list. No search for mixed chains when no node link leads into the
  destination.
- **Result**, per path, new fields beside the old ones:
  - `kind`: `ax25` | `mixed`;
  - `hops`: a 6th column, the link kind (`digi` | `node_connect` | `netrom`); readers of 5 columns keep working;
  - `stages`: always there (an AX.25 way has one stage): `[{at, kind, to, via, port, cert, connect, span}]` -
    `at` where it is typed (stage 1: the own call), `kind` `ax25` | `node_connect` | `netrom`, `via` the digis
    (stage 1 only), `port` (stage 1, else -1), `cert` the weakest of its links (values of the hops), `connect` the
    text to type (`C MD2NBA via MD9DIG`, then `C MD7USR`; empty with `too_many_digis`), `span` = `[i, j]` its links
    in `hops` (j exclusive);
  - `connect`: for `mixed` the text of stage 1 (what a "Connect..." dialog fills in); the further stages are hints.
- **Nothing is sent**, nothing is connected; like §6.5 the chain is a suggestion: whether a node lets the user
  connect onwards is not known.
- **Computing time** (test `test_netgraph_route_p144`, x20 graph: 2000 stations, ~5000 edges of every kind): under
  100 ms CPU per search in mode `all` (measured ~35 ms).

## 6. NET/ROM route search `net.nr_route`

### 6.1 Purpose

A way to a distant destination as a **chain of hand connects**: the user connects the first node, types `C` there for the next one, and so on. PoPT only suggests the chain; it never connects, never types a command at a node.

### 6.2 Node graph

Nodes: own node(s), NET/ROM nodes of `RoutingDB.nodes`, senders of heard NODES broadcasts, the station at the end of a live edge. Links (directed, from → to):

| Link | Source | Certainty | Reason text (key) |
|---|---|---|---|
| own → neighbour | `RoutingDB.peers`, link `up` | `proven` | `nr_link_up` (port, quality) |
| own → NODES sender | `heard_nodes` (not a link) | `reported` | `nodes_heard` (port, digis, last) |
| neighbour → destination | `Peer.routes[dest]`, quality > 0 | `reported` | `nr_reported` (quality, obsolescence) |
| node → node | NRR way of a result with status `ok`, younger than `since_h` | `proven` when younger than `NRR_PROVEN_S`, else `reported` | `nrr_way` (age, rtt) |
| node → station | live edge, kind `netrom` or `node_ax25` | `proven` if the edge is proven, else `uncertain` | `live_seen` (last, n) |
| node → station | live edge, kind `uncertain` | `uncertain` | `live_text` |

A neighbour link that is not `up`, a route with quality 0 (or at HORIZON) and a locked way (`locks`) are no links. Loopback and internal links (`internal`) are no links.

### 6.3 Search

- Modes: `best` (Dijkstra, cost = certainty base `proven` 100, `reported` 150, `uncertain` 300, plus the NET/ROM transport time of the link where known, `getquality` in 10 ms), `short` (fewest links), `safe` (no `uncertain` link), `all` (default; each different chain once).
- **At most `NR_CHAIN_MAX` (8) links.** A longer way is not offered.
- **No loops:** a node may appear once in a chain. Equal means the same call with SSID, or the same alias of a NET/ROM node; an own call (any own port or SSID) only as the start.
- Search room at most `NR_SEARCH_NODES` (2000) nodes; reached, the answer says `truncated`.
- The destination may be given as call or alias. An alias that several nodes carry gives `ambiguous` with the candidates (calls), no chain.

### 6.4 Result

```
{dest, dest_resolved, dest_kind ('node'|'station'|'unknown'), ambiguous: [calls],
 chains: [{mode, cost, links: [{from, to, alias, cert, reason, args, connect, port}], hint}],
 nearest: {call, links, reason}, truncated, nrr_hint}
```
- `connect` per link, plain text:
  - first link: `C MD2NBA` on its port; with digis of the neighbour link `C MD2NBA via MD9DIG`;
  - each further link: `C <call>` (the alias in `alias`, shown beside it; the call is the safe one to type);
- `hint`: one line per chain, e.g. `C MD2NBA, then C MD4DST, then C MD7USR` (string table of the GUI; the core gives keys and arguments, not language).
- Every link with `cert` = `uncertain` is marked in the chain; a chain with such a link never comes first in `best` when a chain without one exists within 1.5 × its cost.
- `nrr_hint`: the destination node for an NRR check (§6.6) and whether one is possible (a NET/ROM node in `RoutingDB.nodes`).
- Not found: `chains` empty, `nearest` = `{call, links, reason}` with `reason` in `no_route` (known, no chain within the limits), `not_in_table` (unknown), `limit` (search room full).
- A destination is resolved as a known call first (an alias often looks like a call), then as an alias: one node with it gives its call, several give `ambiguous`.
- Per pair of nodes the strongest link counts: an NRR way (`proven`) over the same pair beats the reported route.

### 6.4a The audit window (PRIO 143, R75, 6abebd405)

- A reported NET/ROM route edge carries the port of the neighbour that reports it and its transport time
  (`core/netgraph/sources.add_netrom`), so `net.graph` with a chosen port shows NET/ROM routes too, not only with
  "all".
- Map: stations at one place (about 100 m, locator centres) get one label at the first, one call per line, at most
  4, then `+n`.
- The audit's port and search fields filter its own tables only; while a network frame with its own filters is
  shown they are grey, with a tooltip.
- NET/ROM network: the node list shows every known node before any search (call, alias, km, hops, transport time
  in ms), fewest hops first; with a target it is ordered by distance and the target leads; a hint line says so.
- Routing events in the statistics audit (and CLI `AUDIT`) are named `Link down`, `Link up`, `RTT-Timeout`
  (`stat_e_routing_*`, PRIO 140: the English terms stay in German too).

### 6.5 What it does not do

No automatic connect, no command at a node, no NRR without a click, no change of a route, a lock or a setting. It does not know whether a distant node lets the user connect onwards; the chain is a suggestion ("probably works").

### 6.6 NRR check (on a click only)

The button "check way (NRR)" calls the existing command `routing.trace` (role operator, slow, local_only) with the destination node of `nrr_hint`. It sends NRR frames into the net; the command keeps its own limits (one per destination and minute). Its result enters the next search as an NRR way (§6.2). A search never starts an NRR by itself.

## 7. Facade (core/ui_port)

| Name | Kind | Role, origin | Arguments | Answer |
|---|---|---|---|---|
| `net.graph` | query, slow | operator, local_only | `since_h` (1–720, 24), `layers` (list of `ax25`, `onward`, `live`, `netrom`; default the first three), `port_id` (-1 = all), `call` + `depth` (≤ 3; surroundings of one call), `history_days` (0–400, 0 = off; only with the inventory on), `limit_nodes` (≤ 1500), `limit_edges` (≤ 4000) | `{version, built, truncated: {stations, edges}, stations: [[call, alias, typ, lat, lon, pos_src, last, flags]], edges: [[a, b, layer, cert, last, n, port, quality, rtt_ms, dir, kind]]}` |
| `net.route` | query, slow | operator, local_only | `dest`, `mode`, `since_h`, `max_hops` (≤ 12) | §5.3 |
| `net.nr_route` | query, slow | operator, local_only | `dest`, `mode`, `since_h`, `max_links` (1–8) | §6.4 |
| `net.station` | query (job) | operator, local_only | `call` | sources, positions with origin, edges of the call (≤ 200), NET/ROM line, last NRR |
| `net.version` | snapshot | viewer, local_only | — | counter that grows when a source changes noticeably; the GUI asks `net.graph` again only on a new version |
| `net.live_edges` | snapshot | viewer, local_only | — | §4.6 |
| `channels` | snapshot (exists) | as today | — | new field `path` (§4.2) |

- Lists, not dicts, in the big answers; call texts, not indexes (sketch, question 6). At most `RESULT_MAX_BYTES` (192 KiB): first the surroundings of the own station, then by age; `truncated` says how much is missing.
- Arguments are checked like every query (types, ranges); an unknown layer or mode is refused (`QueryRefused`), never ignored.
- **No waiting in the Tk thread:** `net.graph`, `net.route` and `net.nr_route` are slow queries, called over `query_async`.
- `built`: the wall time (s, 0.1 s) the graph of the answer was built - the same for every answer from one cache
  entry, not the time of the answer.
- Cache: a built graph is kept `GRAPH_CACHE_S` (30 s), at most `GRAPH_CACHE_MAX` (4) argument sets, dropped on a new `net.version` and after 5 min without a query. The searches run on the kept graph.
- Size: `net.graph` measures its wire form; above `RESULT_MAX_BYTES` less 4 KiB the limits shrink by the measured share until it fits (`truncated` counts what is left out), so a big picture never fails the job.
- Sources in stage 1b (`core/netgraph/sources.py`, allow lists): MH `own_call`, `port_id`, `last_seen`, `route`, `path_stats`; connections `my_call_str`, `via_calls`, `to_call_str`, `port_id`, `call_unproven` (an L4 session gives no AX.25 hop); routing peers call, alias, port, up, quality, digis, internal; routes quality; nodes call and alias (never `ip`); heard NODES; NRR dest, status, hop calls, finished, rtt (never the text). The user DB is read with `add_new=False`. The routing tables are copied under `db.lock` with a 0.5 s timeout, else the NET/ROM part is left out.

## 8. Security (for the review)

- **Stage 1: everything `local_only`.** The picture of a station's net and its positions are sensitive in operation (who is heard where, which links). Origin `net` (remote GUI, S4) with the review: operator is acceptable (smaller limits 500 / 1500, no `history_days`, no positions of users of typ `user` unless the station shows them in its own map); a remote admin sees everything a local one does (N172, switch + warning + audit as there).
- **Allow list of fields** (Security SHOULD 1): MH entries carry `axip_add` (IP and port of an AXIP station), peers `axip`. The builder copies from every source only the fields of an allow list (call, alias, port id, times, counters, quality, digis, H bits, kind, proven); an answer never contains an IP address or a UDP/TCP port. A leak test (§10 point 11) feeds sources with AXIP addresses and checks every answer of `net.*` for them.
- No secret is read: no passwords, no AXIP addresses, no IP of a Telnet user. Calls, aliases, ports, times, qualities only.
- Every text that leaves goes through `safe_text` (control characters), calls through the call check of §4.3.
- CPU: the building is bounded by the limits of §9; one graph build at a time per origin (a second request waits for the cached one).
- The NRR check is the existing command with its rights (operator) and limits; `net.nr_route` itself sends nothing.

## 9. Limits (core/netgraph/limits.py)

| Name | Value | For |
|---|---|---|
| `GRAPH_NODES_MAX` / `GRAPH_EDGES_MAX` | 1500 / 4000 | answer of `net.graph` |
| `SEARCH_NODES_MAX` | 2000 | search room of `net.route` |
| `AX25_HOPS_MAX` | 12 | `net.route` |
| `AX25_DIGIS_MAX` | 8 | connect text of `net.route` |
| `NR_CHAIN_MAX` | 8 | links of a chain |
| `NR_SEARCH_NODES` | 2000 | search room of `net.nr_route` |
| `NRR_PROVEN_S` | 1800 | an NRR way counts as `proven` |
| `LIVE_PATH_HOPS` | 32 | `path` per channel |
| `EDGES_MAX` / `EDGES_PORT_MAX` / `EDGE_NEXT_MAX` | 5000 / 1000 / 64 | live edge list |
| `STATION_EDGES_MAX` | 200 | `net.station` |
| `GRAPH_CACHE_S` / `GRAPH_CACHE_MAX` | 30 s / 4 | cache |

Measured with `AGENTS/tools/ram_n174.py` (seed at station size plus a graph query) before the facade is released.

## 10. Test points (for DEV-Testwache)

1. Certainty: an H-bit path is `proven`, a NODES route `reported`, an onward connect from a node's text `uncertain`; `call_unproven` never merges into a proven station.
2. Rule 3.3: the three cases, in their order.
3. `net.graph` without `layers`: no `netrom` edge; with `netrom`: NET/ROM edges with `layer=netrom` and their `kind`.
4. Limits: more than 1500 stations / 4000 edges → `truncated` with the numbers; answer ≤ 192 KiB.
5. `net.route`: short / best / safe on a made-up graph; more than 8 digis → no connect text; not found → `nearest`.
6. `net.nr_route`: chain own → MD2NBA → MD4DST → MD7USR with the certainties of §6.2; a loop (MD4DST reports MD2NBA reports MD4DST) never comes out; 9 links → not offered; an alias carried twice → `ambiguous`; a neighbour link down → no chain over it.
7. Nothing sent: `net.nr_route` and `net.route` send no frame and change no table (compare the routing snapshot and sent frames before and after).
8. Live edges: limits (oldest out), refused names counted, the takeover of `gui_pacman`/`netplan` once (the marker), "HOME" → own call.
9. `channels.path` after an accepted connection, after an onward connect, after a disconnect.
10. Facade: roles and `local_only` refused for origin `net`; unknown layer or mode refused; slow queries never run in the Tk thread.
11. Leak test: sources with AXIP addresses (MH `axip_add`, peer `axip`, RFC 5737 IPs and ports 10093+n) - no answer of `net.*` contains such an IP or port (text search over the JSON).
12. Live edges full: an unproven edge is dropped before a proven one; `net_live_edges` is not in a config export, an import keeps the local area.

## 11. Stages of the build (R70)

1. `core/netgraph` model, merge, rules, `net.route`, `net.nr_route` on made-up graphs, with tests.
2. D1–D4: typed `livepath`, `channels.path`, live edge list with storage and takeover, snapshot `net.live_edges`; with DEV-GUI for Pacman.
3. Facade `net.*`, section in `fern_gui.md`, measurement, review by DEV-Security, tests of DEV-Testwache.
