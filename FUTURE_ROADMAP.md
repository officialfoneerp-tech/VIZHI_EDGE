# FUTURE ROADMAP (after production closure)

Feature freeze is active. These are explicitly **not** approved for the current
release and must not be implemented without a new owner decision.

1. CSP nonce migration: extract inline scripts to static files and remove
   inline event handlers, then drop `unsafe-inline`.
2. Redis-backed rate limiting only if the platform moves beyond one shared
   database or requires multi-region failover.
3. Authenticated Binance/Gate testnet qualification and production exchange
   adapter sign-off.
4. Further strategy promotion decisions; H8 is rejected on its gate.
5. External penetration test and independent final audit.
7. Production-host restore/deploy drill and disaster-recovery sign-off.
8. Real payment-provider sandbox, live SMTP and Telegram delivery verification.
