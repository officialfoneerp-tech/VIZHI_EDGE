# RELEASE PACKAGE

Commit: `45bf499` (branch `recovery/production-v2`)

| Artifact | Path | SHA-256 |
|---|---|---|
| Source archive | `dist/vizhi-edge-recovery-45bf499.tar.gz` | `f5cd76be3068549e604fe6a15f6939ab67fda6b32672fce0a51a6a844cc53afb` |

The archive is `git archive HEAD`: tracked source, tests, tools and
`docs/recovery/` (including screenshots and JSON evidence) only. It contains
**no** `.env`, encryption/session key, database file, virtual environment,
bytecode or temporary cache. `.env.example` and `config.example.yaml` are
included on purpose.

Build/verify:
```
cd ~/edge
sha=45bf499
sha256sum -c dist/vizhi-edge-recovery-$sha.tar.gz.sha256
tar -tzf dist/vizhi-edge-recovery-$sha.tar.gz | head
```

Do not include or publish the archive until the owner approves the release.
