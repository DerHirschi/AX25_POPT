"""
The keys of the sharing switches of the box (bbs_netx.md 6.4), as constants only: the GUI imports them from here
(KOORDINATION>BBS-278: ui_port architecture, runtime_import), bbs/bbs_share_audit.py writes the audit with them.
"""
SHARING_BOX = ('netx_tell_ip_links', 'wp_server')
SHARING_PARTNER = ('netx', 'netx_routes', 'netx_links', 'netx_udb')
SHARING = frozenset(SHARING_BOX + SHARING_PARTNER)
