"""
GCV-50: a node CLI 'C <node>' over NET/ROM, its session still in setup. No imports: AX25Conn and the L4
session both ask it.
"""


def l4_uplink_in_setup(link) -> bool:
    """ GCV-50: the link is the NET/ROM session of a node CLI 'C <node>' whose circuit is not up yet (no
        '*** Connected to' said). A session reports state 5 at once; incoming sessions never set cli_uplink """
    return (getattr(link, 'cli_uplink', False) is True and getattr(link, 'connected_said', True) is False
            and getattr(link, 'l3_state_id', 0) == 5)
