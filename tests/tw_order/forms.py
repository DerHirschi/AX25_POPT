"""
TESTWACHE-206: the forms of the AXIP line of the order tests - the port values of the test configuration (only there,
never a product default) and the relay of the line (tests/tw_order/relay.py). One place for the agents and helpers:

    form_port('mock')   -> dict of port keys for the agent spec ('port'), FORMS[name]['delay'/'jitter'] for the relay
"""
# the forms of the line (KOORDINATION, user rule 31.12.): port values of the test configuration + relay
FORMS = {
    # the hard case: mock line without any wait, full duplex, no TXD, T2 0 - both ways at once
    'mock': dict(port=dict(parm_full_duplex=True, parm_TXD=0, parm_T2_auto=False, parm_T2=0, parm_T1_min=500),
                 delay=0.0, jitter=0.0),
    # counter-check: the real AXIP way (half duplex) with the smallest allowed values
    'real': dict(port=dict(parm_full_duplex=False, parm_TXD=0, parm_T2_auto=False, parm_T2=10, parm_T1_min=500),
                 delay=0.0, jitter=0.0),
    # delay: factory timing (TXD 50 as the AXIP tests), 150 ms +- 50 ms each way
    'delay': dict(port=dict(parm_TXD=50), delay=0.15, jitter=0.05),
}


MOCK_PORT = dict(FORMS['mock']['port'])     # full duplex, TXD 0, T2 0 (auto off), T1 min 500 ms


def form_port(name: str) -> dict:
    """ a copy of the port values of a form ('mock', 'real', 'delay') """
    return dict(FORMS[name]['port'])
