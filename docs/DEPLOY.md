# Deploy CHRONOS to the cloud (Render) — step by step

> **Status: deployed (2026-12-15).** Live at **https://chronos-web-vahi.onrender.com**
> with backend https://chronos-backend-3sm6.onrender.com (services
> `chronos-web` / `chronos-backend`, region Virginia, free plan, commit
> `6ba3619`). Verified post-deploy: `/api/status` → `tiger_connected: true`,
> CORS allows the web origin, the frontend bundle is baked with the backend
> URL, and public AI ask answers via `direct-postgres-readonly` (MCP sidecar
> isn't in the container; the label says so honestly). The steps below are
> the reproducible runbook for recreating/moving this deployment.

This takes about 10 minutes, most of it waiting for the first build. You need:
a free [Render](https://render.com) account and this repository pushed to GitHub
(it already is: `main`). Nothing to install locally.

**How it fits together:** CHRONOS is two programs — the **backend** (API + data,
in `backend/`) and the **web site** (what people see, in `apps/web/`). Both run
as separate services, and the backend keeps using your existing **Tiger Cloud**
database, so all data (including the 800k GTFS bus rows) is already there.
Secrets (database password, API keys) are entered only in Render's dashboard —
never in code.

## Steps

1. **Create the account & Blueprint**
   - Sign up at <https://dashboard.render.com> (free plan is enough to start).
   - **New → Blueprint**, connect the `Chronos` GitHub repo. Render reads
     `render.yaml` in the repo root and will prompt you for the secret values:
     - `DATABASE_URL` — your Tiger Cloud connection string. Get it with
       `tiger service get etx5p7b2p5` (the `chronos-app` service) or from the
       Tiger Cloud console. Paste it exactly; it looks like
       `postgresql://…@…:2889/…` — it is a secret, treat it like a password.
     - `TOMTOM_API_KEY`, `OPENAQ_API_KEY` — same values as in your local `.env`
       (optional: leaving them blank just disables live traffic / ground stations).
     - `CORS_ORIGINS` — leave blank for now (step 3).
     - `NEXT_PUBLIC_API_BASE` (on the web service) — leave blank for now (step 3).
   - Click **Apply**. Render builds both Docker images (first build ~5–10 min).

2. **Note your two URLs**
   - Backend: `https://chronos-backend-xxxx.onrender.com`
   - Web: `https://chronos-web-xxxx.onrender.com` (exact names in the dashboard)

3. **Wire the two services together** (both redeploy automatically on save)
   - On **chronos-backend** → Environment: set
     `CORS_ORIGINS=https://<your-chronos-web-url>`
   - On **chronos-web** → Environment: set
     `NEXT_PUBLIC_API_BASE=https://<your-chronos-backend-url>`
   - Wait for both to finish deploying ("Live").

4. **Verify**
   - Open `https://<chronos-backend-url>/api/status` → you should see
     `"tiger_connected": true` and `"mode": "tiger-cloud-postgres"`.
     (`"local-simulation-fallback"` means `DATABASE_URL` is wrong/missing —
     check the backend's Environment settings and redeploy.)
   - Open the web URL → the app loads, the top pill shows **Tiger: connected**,
     and the AI page answers via read-only SQL. (In the cloud container the
     Tiger MCP sidecar isn't installed, so AI runs through the backend's
     direct read-only SQL — each answer labels its execution source honestly.)

## Good to know

- **Free plan sleeps:** Render's free web services spin down after ~15 minutes
  idle and take ~30–60s to wake on the next visit. Everything still works;
  upgrade to a paid instance (one click, per service) for always-on.
- **No database on Render:** your Tiger Cloud service is the database; Render
  only hosts the two programs. Migrations already ran there, so nothing to set up.
- **Updating the app:** push to GitHub `main` → Render auto-deploys both services.
- **Costs:** free tier $0 (sleeping). Tiger Cloud stays on its own plan.
- **Security:** keys live only in Render env vars + your local `.env`. If you
  ever pasted a key into chat/shared it, rotate it in the provider dashboard
  and update both places.

## Troubleshooting

| Symptom | Likely cause / fix |
|---|---|
| Web page loads but spinners forever / API errors in browser console | `NEXT_PUBLIC_API_BASE` on chronos-web not set to the backend URL (step 3), or backend still deploying. |
| `/api/status` shows `local-simulation-fallback` | `DATABASE_URL` missing/wrong on chronos-backend. Copy it fresh from Tiger (`tiger service get etx5p7b2p5`). |
| Browser console shows CORS errors | `CORS_ORIGINS` on chronos-backend must be exactly your web URL including `https://`, no trailing slash. |
| Live green dot never lights | WebSocket `/ws/live` needs the same `NEXT_PUBLIC_API_BASE`; also normal for the first ~minute after wake-up. |
| Build fails in Docker | Check the service's **Logs** tab; the same Dockerfiles are runtime-tested locally via `docker compose up`. |

## Alternative hosts

The same two Dockerfiles run unchanged on Railway or Fly.io (set `PORT` is
handled automatically by the backend image; set the same env vars). The local
`docker-compose.yml` remains the development/offline setup.
