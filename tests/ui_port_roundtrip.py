"""
Fern-GUI S2 (SKIZZE_FERN_GUI §7, DEV-Testwache): RoundTripClient - a UiClient that sends every query, command and
event through the JSON wire form (core/ui_port/wire.py) before the other side sees it.

Purpose: test already in one process what a network client (S3/S4) will see. The facade's answers, errors and
events must survive dumps -> text -> loads unchanged (int keys stay int, tuples become lists, the facade's own
error classes come back as the same class); whatever does not travel (a live object, bytes, NaN) shows up as an
error at the caller instead of slipping through as it would in the same process.

    rt = RoundTripClient(core, role='operator')          # wraps NetSession(core, 'operator') (the default)
    rt = RoundTripClient(inner=LocalClient(core))        # or any core-side client (LocalClient: cfg.*)
    rows = rt.query('channels')                          # plain JSON data (dict/list/str/int/float/bool/None)
    job_id = rt.call('chan.set_rnr', ch_id=3, on=True)
    rt.subscribe(handler, kinds={'job_done'})            # handler(kind, fields) after the round trip
    rt.stats                                             # counters: bytes and messages per direction

Wire messages (one JSON text each, built only with wire.dumps/loads):
    request   {"op": "query"|"call", "name": ..., "args": {...}}          client -> core
    answer    {"ok": true, "value": ...} | {"ok": false, "error": wire.error_to_wire(ex)}   core -> client
    event     {"kind": ..., "fields": {...}}                               core -> client
An answer the wire refuses (bytes, NaN, a live object) becomes an error answer of its own (RuntimeError
'TypeError: ...' / 'ValueError: ...' at the caller); an event the wire refuses is recorded in event_errors and
raised in the subscription's handler (the bus logs it), it never reaches the handler.

Limits: no transport - no concurrency, no latency, no partial or lost messages, no TLS, no login or tokens; the
"server" side runs in the caller's thread (job queries still wait for the core tasker as with the inner client).
The message frame (op/name/args, ok/value/error, kind/fields) is this test's own, not S3's protocol.

Python >= 3.8, standard library only (plus core/ui_port).
"""
from core.ui_port import wire
from core.ui_port.client import NetSession, UiClient

DIRECTIONS = ('to_core', 'from_core')


class RoundTripClient(UiClient):

    def __init__(self, core=None, role: str = 'viewer', inner=None):
        if inner is None:
            if core is None:
                raise ValueError('RoundTripClient needs a core or an inner client')
            inner = NetSession(core, role)
        self.inner = inner
        self.origin = inner.origin          # what the core sees: the inner client's class constant
        self.role = inner.role
        self.client_id = inner.client_id
        self.stats = {'requests': 0, 'answers': 0, 'errors': 0, 'events': 0,
                      'bytes_to_core': 0, 'bytes_from_core': 0}
        self.last_request = ''              # the last texts on the wire (tests look into them)
        self.last_answer = ''
        self.last_event = ''
        self.event_errors = []              # (kind, 'Class: msg') of events the wire refused
        self._subs = {}                     # Subscription -> handler wrapper

    # ------------------------------------------------------------ the wire
    def _send(self, value) -> str:
        """ client -> core """
        text = wire.dumps(value)
        self.stats['bytes_to_core'] += len(text.encode('utf-8'))
        self.last_request = text
        return text

    def _reply(self, value) -> str:
        """ core -> client; a value the wire refuses becomes an error answer """
        try:
            text = wire.dumps(value)
        except (TypeError, ValueError) as ex:
            text = wire.dumps({'ok': False, 'error': wire.error_to_wire(ex)})
        self.stats['bytes_from_core'] += len(text.encode('utf-8'))
        self.last_answer = text
        return text

    def _serve(self, text: str) -> str:
        """ the core side: decode, ask the inner client, encode the answer or the error """
        req = wire.loads(text)
        fnc = self.inner.query if req['op'] == 'query' else self.inner.call
        try:
            value = fnc(req['name'], **req['args'])
        except Exception as ex:
            return self._reply({'ok': False, 'error': wire.error_to_wire(ex)})
        return self._reply({'ok': True, 'value': value})

    def _round_trip(self, op: str, name, args: dict):
        self.stats['requests'] += 1
        answer = wire.loads(self._serve(self._send({'op': op, 'name': name, 'args': args})))
        self.stats['answers'] += 1
        if not answer['ok']:
            self.stats['errors'] += 1
            raise wire.error_from_wire(answer['error'])
        return answer['value']

    # ------------------------------------------------------------ UiClient
    def query(self, name: str, /, **args):
        return self._round_trip('query', name, args)

    def call(self, name: str, /, **args) -> int:
        return self._round_trip('call', name, args)

    def subscribe(self, handler, kinds=None, name: str = None):
        def on_event(kind, fields):
            try:
                text = wire.dumps({'kind': kind, 'fields': fields})
            except (TypeError, ValueError) as ex:
                self.event_errors.append((kind, f'{type(ex).__name__}: {ex}'))
                raise
            self.stats['events'] += 1
            self.stats['bytes_from_core'] += len(text.encode('utf-8'))
            self.last_event = text
            msg = wire.loads(text)
            handler(msg['kind'], msg['fields'])
        sub = self.inner.subscribe(on_event, kinds=kinds, name=name)
        self._subs[sub] = on_event
        return sub

    def unsubscribe(self, sub):
        self._subs.pop(sub, None)
        self.inner.unsubscribe(sub)

    def close(self):
        self._subs.clear()
        self.inner.close()
