# `data/cache` — the committed replay store

`$MARITIME_CACHE_DIR` points here (see the repo root `.env.example` and
`docker-compose.yml`), so everything the live connectors record lands
*inside the repository* and gets pushed to origin.

    data/cache/
      ais/YYYY-MM-DD.ndjson   AIS replay store, one JSON object per line,
                              partitioned by UTC day
      <source>-<hash>.json    cached archived HTTP responses (gpsjam,
                              open-meteo, gfw)

Why this is checked in: no free API serves historical raw Black Sea AIS, so
the archive is whatever this system recorded while it was running
(`maritime_sa/sources/ais_store.py`). Committing it makes the demo
deterministic and fully offline — `maritime-sa demo --at <t>` replays real
recorded tracks with no key, no network and no aisstream dependency.

Compose mounts this directory **read-only** into the api container
(`./data:/data:ro`). A bind mount keeps its host ownership and the image runs
as uid 10001, so a writable mount would have to match whoever cloned the
repo; reading a committed 0644 file does not. Recording is therefore a
host-side job — which is right, since it is the step that produces commits.

Populate it with:

    export MARITIME_CACHE_DIR="$PWD/data/cache"
    maritime-sa record --for 30m

then commit the new `ais/*.ndjson` day files. Recorded rows are appended, so
repeated runs accumulate; day files from different runs merge cleanly.
