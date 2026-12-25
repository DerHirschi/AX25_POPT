"""
Mail servers of the BBS (KOORDINATION>BBS-126, user decision N158): POP3 now, NNTP and SMTP later.
Spec: doc/protokolle/bbs_pop3.md. Tk-free, standard library only (ssl for STLS).

    mail_net       local addresses (127/8, ::1, ::ffff:127.x), masked hosts for logs
    mail_security  the services pop3/nntp/smtp in the PoPT security system (fail closed, own FailLock)
    mail_auth      mail password (PBKDF2 hash in the UserDB field mail_pw, access mail_access)
    maildrop       PN mailbox of a call -> RFC 5322 messages (no header injection)
    pop3_session   POP3 state machine without sockets
    pop3_server    TCP listener, TLS, limits, timers, worker thread
    manager        start/stop by the config, state, revocation, setup check
"""
