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
  Measured here: 21 packs, 41,686 nodes / 75,863 relationships either way, 31.6 s (`full`) vs 31.8 s (`snapshot`). No speedup at this size, because the loader commits in large batches. Keep `full` unless a load gets much bigger.
