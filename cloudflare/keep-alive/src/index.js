const DEFAULT_URL = "https://expense-tracker-mcp-r84n.onrender.com/logo.svg";

export default {
  async fetch() {
    return new Response(
      "Expense Tracker MCP keep-alive Worker. Cron pings /logo.svg every 5 minutes.\n",
      { headers: { "content-type": "text/plain; charset=utf-8" } },
    );
  },

  async scheduled(controller, env, ctx) {
    const url = env.KEEP_ALIVE_URL || DEFAULT_URL;
    const started = Date.now();
    try {
      const response = await fetch(url, {
        method: "GET",
        headers: { "user-agent": "expense-tracker-keepalive/1.0" },
        signal: AbortSignal.timeout(25000),
      });
      const elapsed = Date.now() - started;
      if (!response.ok) {
        console.error(`keep-alive ping failed: HTTP ${response.status} in ${elapsed}ms`);
        throw new Error(`keep-alive ping failed: HTTP ${response.status}`);
      }
      console.log(`keep-alive ping ok: HTTP ${response.status} in ${elapsed}ms`);
    } catch (error) {
      console.error(`keep-alive ping error after ${Date.now() - started}ms: ${error}`);
      throw error;
    }
  },
};
