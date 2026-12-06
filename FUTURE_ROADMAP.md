# FUTURE ROADMAP (after production closure)

Feature freeze is active. These are explicitly **not** approved for the current
release and must not be implemented without a new owner decision.

1. CSP nonce migration: extract inline scripts to static files and remove
   inline event handlers, then drop `unsafe-inline`.
2. Redis-backed rate limiting only if the platform moves beyond one shared
   database or requires multi-region failover.
3. Authenticated Binance/Gate testnet qualification and production exchange
   adapter sign-off.
4. Integrate `recovery/final-acceptance-v4` execution-journal and reservation
   work as a dedicated project (currently incompatible with the frozen
   acceptance contracts; see FINAL_PRODUCTION_READINESS.md).
5. H8 Crypto Trend qualification and any strategy promotion decision.
6. External penetration test and independent final audit.
7. Production-host restore/deploy drill and disaster-recovery sign-off.
8. Real payment-provider sandbox, live SMTP and Telegram delivery verification.
