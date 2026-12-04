# ADR-0024: One login in api/, Open WebUI trusts it
- Date: 2026-12-04
- Status: superseded by ADR-0026
- Context: ADR-0019 says accounts and sessions are our own code with no third-party login. ADR-0023 adds Open WebUI, which ships its own login and user database. Two logins would make skiers sign in twice and keep two user lists.
- Decision: `api/` owns accounts: register, login, logout and session check, with users and sessions in SQLite, argon2 password hashes and an httpOnly session cookie. `web/` gets sign-up and login pages. A reverse proxy checks the session and forwards chat requests to Open WebUI with the user's email in a header; Open WebUI is configured for trusted-header auth and its own login page is off. Status: design only, nothing is built yet. Email verification and password reset wait for the email service decision. Which reverse proxy is still open.
- Alternatives: Open WebUI's built-in login only (no custom auth work, but the rest of the site would have no accounts and the chat would hold the only user list); two separate logins (least work, worst experience).
- Consequences: Open WebUI must never be reachable except through the proxy, or anyone could send the header. Account data lives in our SQLite, so it needs the R2 backup from ADR-0019. Open WebUI's role handling is bypassed, so admin access needs a separate path.
