import { afterEach, describe, expect, it, vi } from "vitest";
import intentExample from "@contracts/examples/intent.json";

const SID = "sess_0123456789abcdef01234567";

afterEach(() => {
  vi.unstubAllEnvs();
  vi.unstubAllGlobals();
  vi.useRealTimers();
  vi.resetModules();
});

async function freshService() {
  vi.resetModules();
  return (await import("./service")).getRequestService;
}

describe("getRequestService", () => {
  it("calls the backend's intake in live mode, at the configured address, as one service", async () => {
    vi.stubEnv("VITE_API_MODE", "live");
    vi.stubEnv("VITE_API_BASE_URL", "http://backend.test/");
    vi.stubEnv("VITE_SUPABASE_URL", "");
    const fetchMock = vi.fn(
      async (_url: string, _init?: RequestInit) =>
        new Response(
          JSON.stringify({ session_id: SID, intent: intentExample, ready_for_research: true }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        ),
    );
    vi.stubGlobal("fetch", fetchMock);
    const getRequestService = await freshService();
    const service = getRequestService();
    const r = await service.understand({ text: "laptop for coding" });
    expect(r).toMatchObject({ kind: "understood", sessionId: SID, brief: { product: "Laptop" } });
    expect(fetchMock).toHaveBeenCalledTimes(1);
    expect(fetchMock.mock.calls[0]?.[0]).toBe("http://backend.test/api/presearch/intake");
    expect(getRequestService()).toBe(service);
  });

  it("uses the mock in mock mode: no backend call, and a session in the backend's format", async () => {
    vi.stubEnv("VITE_API_MODE", "mock");
    const fetchMock = vi.fn();
    vi.stubGlobal("fetch", fetchMock);
    vi.useFakeTimers();
    const getRequestService = await freshService();
    const pending = getRequestService().understand({ text: "laptop for coding under 70k" });
    await vi.advanceTimersByTimeAsync(700);
    const r = await pending;
    expect(r).toMatchObject({ kind: "understood", brief: { product: "Laptop" } });
    expect(r.sessionId).toMatch(/^sess_[0-9a-f]{24}$/);
    expect(fetchMock).not.toHaveBeenCalled();
  });
});
