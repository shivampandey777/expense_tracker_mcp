# Cloudflare Keep-Alive Worker

Cloudflare Worker with a **Cron Trigger every 5 minutes** that requests the static
`https://expense-tracker-mcp-r84n.onrender.com/logo.svg` route.

- Keeps the Render Free web service warm so MCP clients do not hit 15-minute idle sleep.
- Uses `/logo.svg` (does not touch the database) so Neon Free stays scale-to-zero and
  CU-hours are not consumed.
- Does not need any secrets: the target URL is a public variable in `wrangler.toml`.

## Deploy

```bash
cd cloudflare/keep-alive
npx wrangler@latest login   # add --device --browser false if the browser callback fails with a CSRF cookie error
npx wrangler@latest deploy
```

Wrangler prints the Worker URL and registers the `*/5 * * * *` cron trigger. Verify:

- Worker URL returns a short plain-text message.
- Cloudflare dashboard → Workers & Pages → `expense-tracker-keepalive` → Settings → Triggers
  shows the cron trigger.
- Workers logs show `keep-alive ping ok: HTTP 200 in ...ms` every 5 minutes.

## Deployed worker

- Worker: `expense-tracker-keepalive`
- URL: `https://expense-tracker-keepalive.shivampandey777.workers.dev`
- Cron trigger: `*/5 * * * *` (UTC)

## Monitoring

- Live logs: `npx wrangler@latest tail --format pretty` while a cron fires.
- Cloudflare dashboard → Workers & Pages → `expense-tracker-keepalive` →
  Observability/Logs shows scheduled invocations, subrequest counts, and errors.
- The scheduled handler logs `keep-alive ping ok: HTTP 200 in ...ms` and throws
  on non-2xx/timeout so failed pings appear as invocation errors in Cloudflare
  analytics.
- This Worker only keeps Render warm; request IDs, metrics, and failure hints
  for the MCP service itself live at `/api/status`, `/metrics`, `/livez`,
  `/healthz`, and `/troubleshoot` (see `docs/OBSERVABILITY.md`).
