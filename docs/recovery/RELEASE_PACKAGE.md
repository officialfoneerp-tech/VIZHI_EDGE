# RELEASE PACKAGE

Source archive:

| Artifact | Path |
|---|---|
| Source archive | `dist/vizhi-edge-recovery-<commit>.tar.gz` |
| SHA-256 sidecar | `dist/vizhi-edge-recovery-<commit>.tar.gz.sha256` |

The archive is built with `git archive HEAD`: tracked source, tests, tools and
`docs/recovery/` (including screenshots and JSON evidence) only. It contains
**no** `.env`, encryption/session key, database file, virtual environment,
bytecode or temporary cache. `.env.example` and `config.example.yaml` are
included on purpose.

Build/verify:
```
cd ~/edge
sha=$(git rev-parse --short HEAD)
git archive --format=tar.gz --prefix=vizhi-edge-recovery/ \
    -o "dist/vizhi-edge-recovery-$sha.tar.gz" HEAD
sha256sum "dist/vizhi-edge-recovery-$sha.tar.gz" > "dist/vizhi-edge-recovery-$sha.tar.gz.sha256"
sha256sum -c "dist/vizhi-edge-recovery-$sha.tar.gz.sha256"
tar -tzf "dist/vizhi-edge-recovery-$sha.tar.gz" | grep -E '\.env$|encryption|\.venv|\.git/'
```

The last command must print nothing except (optionally) `.env.example`.
Do not publish or deploy the archive until the owner approves the release.
