# Maritime SA — frontend

Next.js (App Router) + MapLibre GL console for the `maritime_sa` pipeline.
It is the "static frontend on Vercel" from build plan §5, sitting against
`maritime_sa/api.py`. Read-only: it renders the ranked queue, the evidence
ledger, per-contact tracks, geofences, the GNSS-denial field, and the
forensic package. No engagement surface (§11).

## Run it

Two processes. First the API:

```bash
# from the repo root
maritime-sa serve            # FastAPI on http://127.0.0.1:8000
```

Then the frontend:

```bash
cd frontend
cp .env.example .env.local    # edit MARITIME_API_URL if the API isn't on :8000
npm install
npm run dev                   # http://localhost:3000
```

Node 18.18+ (or 20+) is required. The browser only ever talks to Next; every
`/backend/*` request is proxied to `MARITIME_API_URL` by the route handler
in `src/app/backend/[...path]/route.ts` (read per request, so one built image
runs against any backend),
so CORS and the API host live in one place. (The API also sets permissive
CORS for `localhost:3000` via `MARITIME_CORS_ORIGINS` if you prefer to call
it directly.)

## What's on the map

| Layer | Source endpoint |
|---|---|
| Contacts, coloured by queue verdict (critical / actionable / monitoring / suppressed) | `GET /watch/scene` |
| Declared corridor + buffer, mine-danger / NAVTEX / anchorage / platform / port zones, cameras + FOV, protected assets, occupied ports | `GET /scene/geo` |
| GNSS interference field (red shading; outline where denial is *present*) | `GET /interference/field` |
| Selected contact's track history + classified gap segments (red dashed = unexplained) | `GET /contacts/{id}/track` |
| Click open water → ambient `I(x, t)` probe | `GET /interference?lat=&lon=` |
| Evidence drawer: indicators, deciban ledger, queue decision, raw operator card | `GET /contacts/{id}/evidence` |
| Forensic tab: signed package + underwriter / IMO / sanctions / prosecutor exports | `POST /forensic/incident` |

## Layout

- `src/lib/api.ts` — typed fetchers against `/backend/*`
- `src/app/backend/[...path]/route.ts` — the server-side proxy to `MARITIME_API_URL`
- `src/lib/layers.ts` — palette, `contacts -> GeoJSON`, and all MapLibre source/layer wiring
- `src/lib/mapStyle.ts` — basemap selection: keyless CARTO dark raster by
  default, or a CARTO vector style when `NEXT_PUBLIC_CARTO_API_KEY` /
  `NEXT_PUBLIC_CARTO_BASEMAP_STYLE` are set (see `.env.example`)
- `src/components/MapView.tsx` — the map; everything else is the right-hand console
- `src/hooks/useWatchScene.ts` — loads scene + geo + interference once (the seeded
  scenario is static; set `REFRESH_MS` > 0 to model a live feed)

## Notes / follow-ups

- The forensic tab is data-only for now; it does not retarget the map to the
  historical incident scene (a different `Scene` than watch mode).
- The default basemap is raster tiles from a public CDN — fine for a demo.
  Set `NEXT_PUBLIC_CARTO_API_KEY` (and optionally `NEXT_PUBLIC_CARTO_BASEMAP_STYLE`
  with a style.json URL from your CARTO Workspace) in `.env.local` to switch to
  an authenticated CARTO vector basemap. The key ships in the browser bundle —
  domain-restrict it in the CARTO dashboard.
