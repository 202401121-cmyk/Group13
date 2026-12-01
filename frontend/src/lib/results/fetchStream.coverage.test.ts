/**
 * S4-10: the fetch-read progress stream uses the browser's own fetch when none is given, and reads the Server-Sent
 * Events fields EventSource reads with no colon or an empty value. fetch is faked: no network.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { fakeBearer } from "@/test/helpers/fakeAuth";
import { CLOSED, FetchEventStream } from "./fetchStream";

const URL_ = "http://backend.test/api/search/runs/srch_" + "b".repeat(24) + "/events";

function sse(chunks: string[]): Response {
  const encoder = new TextEncoder();
  const body = new ReadableStream<Uint8Array>({
    start(controller) {
      chunks.forEach((chunk) => controller.enqueue(encoder.encode(chunk)));
      controller.close();
    },
  });
  return new Response(body, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function listen(stream: FetchEventStream) {
  const seen: { type: string; data?: unknown }[] = [];
  let done: () => void = () => undefined;
  const ended = new Promise<void>((resolve) => (done = resolve));
  for (const type of ["progress", "message"]) {
    stream.addEventListener(type, (e) => seen.push({ type, data: e.data }));
  }
  stream.addEventListener("error", () => done());
  return { seen, ended };
}

afterEach(() => {
  vi.unstubAllGlobals();
});

describe("FetchEventStream", () => {
  it("reads with the global fetch when it is given none, with the token in the header", async () => {
    const fetchSpy = vi.fn((_url: string, _init: RequestInit) =>
      Promise.resolve(sse(["data: hello\n\n"])),
    );
    vi.stubGlobal("fetch", fetchSpy);
    const stream = new FetchEventStream(URL_, fakeBearer("t9").bearer);
    const { seen, ended } = listen(stream);
    await ended;
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(fetchSpy.mock.calls[0]![0]).toBe(URL_);
    expect(fetchSpy.mock.calls[0]![1].headers).toMatchObject({ Authorization: "Bearer t9" });
    expect(seen).toEqual([{ type: "message", data: "hello" }]);
    expect(stream.readyState).toBe(CLOSED);
  });

  it("doesn't ask again after a 404 when no fresh token can be had, and says the stream ended", async () => {
    const { bearer, counts } = fakeBearer("t1", null);
    const fetchSpy = vi.fn(() => Promise.resolve(new Response(null, { status: 404 })));
    const stream = new FetchEventStream(URL_, bearer, fetchSpy);
    const { seen, ended } = listen(stream);
    await ended;
    expect(counts.refreshed).toBe(1);
    expect(fetchSpy).toHaveBeenCalledTimes(1);
    expect(seen).toEqual([]);
    expect(stream.readyState).toBe(CLOSED);
  });

  it("reads a field with no colon as an empty value, and an empty event name as a plain message", async () => {
    const stream = new FetchEventStream(URL_, fakeBearer("t1").bearer, () =>
      Promise.resolve(
        sse([
          "event: progress\ndata\n\n", // "data" alone: one empty line of data
          "event:\ndata: two\n\n", // an empty event name: a message
          "event\ndata: three\n\n", // "event" alone: a message too
        ]),
      ),
    );
    const { seen, ended } = listen(stream);
    await ended;
    expect(seen).toEqual([
      { type: "progress", data: "" },
      { type: "message", data: "two" },
      { type: "message", data: "three" },
    ]);
  });
});
