# Official Aired Bout Logs

Only official bouts run with `aired=true` (and not `NO CONTEST`) belong in this directory.

- Test and rehearsal bouts (`aired=false`) must **never** be committed here so they cannot affect official Elo rankings or title belt lineage.
- The [`deploy-site.yml`](../.github/workflows/deploy-site.yml) workflow enforces this check automatically before committing an aired bout and rebuilding the public site.
- Every JSON file here follows the `afl.bout/1` schema and is published verbatim under `site/logs/` for public inspection and research.
