"""
PoPT web interface (DEV-Web; plan planung/WEB/PLAN_WEB.md). Tk-free, standard library only.

    web_cfg         settings per area ('bbs', 'sys'), off by default
    server          one HTTP(S) listener per area, limits, headers, security system
    security_hook   the mandatory connection to core.security
    session         memory sessions, cookies, CSRF
    app             routes of an area (JSON API)
    static_files    the static pages (no data in HTML, only textContent in the browser)
"""
