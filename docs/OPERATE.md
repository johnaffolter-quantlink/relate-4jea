---
title: Keep the store safe: version, upgrade, durability
description: "Keep the store safe: version, upgrade, durability, any S3-compatible provider"
type: how-to
status: stable
verified: 2026-12-10 on d7d0389
prerequisites:
  - docs/MAP.md
related:
  - docs/SERVE.md
  - docs/DEPLOY.md
  - docs/FORKS.md
---
# Keep the store safe: version, upgrade, durability

## We pin Relate 1.6.0

The committed store was built and checked with 1.6.0. Check what you have:

```bash
relate --version                       # Relate v1.6.0
relate info --database store/sovctx.rl # reads metadata only, never migrates
```

Our store today: `.rl bundle`, superblock version 1, codec parquet, **format version 10**, 3,023 nodes, 6,344 relationships, 54 indexes.

## Before any upgrade: back up

A newer Relate migrates a store on its first **writable** open, and there is no way back; the older binary then refuses it. So:

```bash
relate clone store/sovctx.rl /tmp/sovctx-backup.rl   # reads the source, never writes it
relate upgrade --check                               # changes nothing
```

Only then upgrade, and only on a copy. The committed store is never opened for writing; a `--read-only` open never migrates. If a new release changes the format version, rebuild the store with `make` and commit it in the same change as the version pin.

## Durability: what a crash can lose

Set per process (`--durability-mode` or `RELATE_DURABILITY_MODE`), not per store. Default `full`.

| Mode | A crash can lose | Use it for |
|---|---|---|
| `full` (default) | nothing that was acknowledged | `relate serve`, the page server, agent writes in `store/work/` |
| `everysecond` | about the last second | caches you can rebuild |
| `snapshot` | everything since the last checkpoint (up to 300 s by default) | bulk loads you can rerun |

- **Serve:** keep `full`. Do not set the variable.
- **Bulk pack loads** (`make packs`, a throwaway store in /tmp): `snapshot` is safe because the load can be rerun. Bound it with a checkpoint interval:
  ```bash
  RELATE_DURABILITY_MODE=snapshot python3 tools/load_all_packs.py --out /tmp/sovctx-union.rl
  relate --database /tmp/u.rl --durability-mode snapshot --checkpoint-interval-secs 30 ...   # CLI form
  ```
  Measured at 21 packs (before the 22nd was added), 41,686 nodes / 75,863 relationships either way, 31.6 s (`full`) vs 31.8 s (`snapshot`). No speedup at this size, because the loader commits in large batches. Keep `full` unless a load gets much bigger.

## Persistence across providers: snapshot plus update log
A Relate store is one file, and its own write-ahead log (WAL, set with the durability mode above) protects it on one machine.
`sovctx.storage` carries it across machines and providers the way Yjs persistence providers do: a snapshot plus a log of updates.

| Yjs idea | Here |
|---|---|
| Doc snapshot | the `.rl` file, stored under its SHA-256 (`objects/<hash>.rl`), plus `<name>.latest.json` |
| Update | one agent's delta (`sovctx delta`), stored as `updates/<hash>.jsonl`; the same update twice is one update |
| Update log | `updates.json`, a set that only grows |
| Apply updates | `sovctx store-restore`: snapshot, then replay the log through `merge` (idempotent, order-free: `tests/test_merge_converges.py`) |
| Compaction | `storage.compact`: new snapshot, `covers_updates` says where replay can start; nothing is deleted |
| State vector | `fork.state_vector`: the ids a store holds |
| Never edit, never delete | every verdict is a new record; a disposition id carries its writer, so two agents at one instant never share an id |
| Relate WAL | Relate's own crash safety inside one process (`full` by default); the update log is the safety across processes and hosts |

```bash
sovctx --db store/sovctx.rl store-push ./backup            # a folder, a mounted disk, a synced folder
sovctx --db store/sovctx.rl store-push s3://bucket/sovctx  # S3, or R2, GCS, B2, MinIO via SOVCTX_S3_ENDPOINT (pip install boto3)
sovctx log-append ./backup a1.delta.json                   # an agent's work, as an immutable update
sovctx store-restore ./backup /tmp/restored.rl             # snapshot + replay; a hash mismatch is refused
```
Checked with a folder and an in-memory S3 client (`tests/test_storage_providers.py`). Not checked: a real S3, R2 or GCS account.

See also: [SERVE](SERVE.md), [DEPLOY](DEPLOY.md), [FORKS](FORKS.md). Terms: [GLOSSARY](GLOSSARY.md).
