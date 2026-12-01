/**
 * US-53: the live progress stream drops mid-search, and the page picks it up again by itself. A real browser, the
 * built frontend in live mode and the backend's fake stack (backend/tests/worst_case/fake_stack.py), whose stages each
 * wait 0.5 s here, so a search runs for about 4 seconds.
 *
 * The stream goes through a small local proxy (a route sends it there; going offline would leave an open stream alone).
 * The proxy passes the backend's bytes on as they come, and on the first connection, right after the third event, it
 * closes the connection while the search is still going. The page must wait about a second, open the stream again from
 * event 3 before the search ends, get every later event exactly once (some of them live, made after it reconnected),
 * and show the result. It types a made-up request only.
 *
 * Run by e2e/merge/playwright.merge.config.ts, which starts both servers. It skips itself without MERGE_E2E=1.
 */
import {
  createServer,
  request as forward,
  type IncomingMessage,
  type ServerResponse,
} from "node:http";
import type { AddressInfo } from "node:net";
import { expect, test } from "@playwright/test";
import { startResearch } from "./flow";

const STREAM = /\/api\/search\/runs\/srch_[0-9a-f]{24}\/events/;
const CUT_AFTER = 3;

test.skip(
  process.env["MERGE_E2E"] !== "1",
  "merge: run with e2e/merge/playwright.merge.config.ts and MERGE_E2E=1",
);

interface Received {
  id: number;
  event: string;
  data: string;
}

interface Connection {
  url: string;
  /** When it reached the proxy (this machine's clock, as the backend's). */
  openedAt: number;
  received: Received[];
  cutAt: number | null;
}

/** The proxy: each stream connection forwarded to `target`, event by event; the first one cut after CUT_AFTER. */
function streamProxy() {
  const connections: Connection[] = [];
  const state = { target: "" };

  function relay(req: IncomingMessage, res: ServerResponse) {
    const conn: Connection = {
      url: req.url ?? "/",
      openedAt: Date.now(),
      received: [],
      cutAt: null,
    };
    connections.push(conn);
    const cutting = connections.length === 1;
    const target = new URL(conn.url, state.target);
    const upstream = forward(
      target,
      { method: req.method, headers: { ...req.headers, host: target.host } },
      (up) => {
        res.writeHead(up.statusCode ?? 502, up.headers);
        let buffer = "";
        up.on("data", (chunk: Buffer) => {
          if (conn.cutAt !== null) return;
          buffer += chunk.toString("utf8");
          const blocks = buffer.split(/\r?\n\r?\n/);
          buffer = blocks.pop() ?? "";
          for (const block of blocks) {
            const id = /^id: ?(\d+)\s*$/m.exec(block)?.[1];
            if (id !== undefined) {
              conn.received.push({
                id: Number(id),
                event: /^event: ?(\S+)/m.exec(block)?.[1] ?? "message",
                data: (/^data: ?(.*)$/m.exec(block)?.[1] ?? "").trim(),
              });
            }
            if (cutting && conn.received.length === CUT_AFTER) {
              conn.cutAt = Date.now();
              // The third event reaches the browser, then the connection drops, mid-search.
              res.write(`${block}\n\n`, () => {
                up.destroy();
                res.destroy();
              });
              return;
            }
            res.write(`${block}\n\n`);
          }
        });
        up.on("end", () => {
          if (conn.cutAt === null) res.end(buffer);
        });
      },
    );
    upstream.on("error", () => res.destroy());
    req.pipe(upstream);
  }

  return { server: createServer(relay), state, connections };
}

const parsedData = <T>(e: Received) => JSON.parse(e.data) as T;

test("a progress stream dropped mid-search is opened again from its last event, and the result shows", async ({
  page,
}) => {
  const proxy = streamProxy();
  await new Promise<void>((resolve) => proxy.server.listen(0, "127.0.0.1", resolve));
  const port = (proxy.server.address() as AddressInfo).port;
  try {
    await page.route(STREAM, async (route) => {
      const original = new URL(route.request().url());
      proxy.state.target = original.origin;
      await route.continue({
        url: `http://127.0.0.1:${port}${original.pathname}${original.search}`,
      });
    });

    await startResearch(page);
    await expect(page.getByRole("heading", { name: "Best match" })).toBeVisible({
      timeout: 60_000,
    });

    expect(proxy.connections).toHaveLength(2);
    const [cut, resumed] = proxy.connections as [Connection, Connection];
    expect(cut.url).not.toContain("last_event_id");
    expect(cut.received.map((e) => e.id)).toEqual([1, 2, 3]);
    expect(new URL(resumed.url, "http://x").searchParams.get("last_event_id")).toBe("3");
    expect(
      resumed.openedAt - cut.cutAt!,
      "the first wait is about a second",
    ).toBeGreaterThanOrEqual(900);

    // No event lost or repeated: 1 to 3 before the drop, then 4 to the final "run" event after it.
    const ids = [...cut.received, ...resumed.received].map((e) => e.id);
    expect(ids).toEqual(Array.from({ length: ids.length }, (_, i) => i + 1));
    const final = resumed.received.at(-1)!;
    expect(final.event).toBe("run");

    // A true mid-search drop: the new stream opened before the search ended, and progress made after it came live.
    const finishedAt = Date.parse(parsedData<{ finished_at: string }>(final).finished_at);
    expect(resumed.openedAt).toBeLessThan(finishedAt);
    const live = resumed.received.filter(
      (e) =>
        e.event === "progress" && Date.parse(parsedData<{ at: string }>(e).at) > resumed.openedAt,
    );
    expect(
      live.length,
      "progress made after the reconnect arrives on the new stream",
    ).toBeGreaterThan(0);
  } finally {
    await new Promise<void>((resolve) => proxy.server.close(() => resolve()));
  }
});
