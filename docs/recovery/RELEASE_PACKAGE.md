# RELEASE PACKAGE

Source built from code commit `bf4326c` (branch `recovery/production-v2`); this doc commit is after it and is not inside the archive.

| Artifact | Path | SHA-256 |
|---|---|---|
| Source archive | `dist/vizhi-edge-recovery-bf4326c.tar.gz` | `d8c81017e74752de72de67e806fa7933331524132f13514f7059eaa26ed5e055` |

The archive is `git archive HEAD`: tracked source, tests, tools and
`docs/recovery/` (including screenshots and JSON evidence) only. It contains
**no** `.env`, encryption/session key, database file, virtual environment,
bytecode or temporary cache. `.env.example` and `config.example.yaml` are
included on purpose.

Build/verify:
```
cd ~/edge
sha=bf4326c
sha256sum -c dist/vizhi-edge-recovery-$sha.tar.gz.sha256
tar -tzf dist/vizhi-edge-recovery-$sha.tar.gz | head
```

Do not include or publish the archive until the owner approves the release.
