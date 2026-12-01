/**
 * The contract checker's own code is downloaded on first use. A download that arrives broken is a lost connection,
 * and the next check downloads it again rather than keep the broken one.
 */
import { afterEach, describe, expect, it, vi } from "vitest";
import { checkContract } from "./schemas";

const download = vi.hoisted(() => ({ broken: false }));

// ajv-formats as the bundler hands it over. While `broken`, its default export is missing, so the module itself is
// what arrives: the checker must then fail as the network, not crash or keep that answer.
vi.mock("ajv-formats", async (importOriginal) => {
  const real = await importOriginal<{ default: unknown }>();
  return {
    get default() {
      return download.broken ? undefined : real.default;
    },
  };
});

const me = { signed_in: false, user_id: null, display_name: null };

afterEach(() => {
  download.broken = false;
});

describe("checkContract when its code arrives broken", () => {
  it("says the connection was lost, then works once the download comes through", async () => {
    download.broken = true;
    await expect(checkContract("MeResponse", me)).rejects.toMatchObject({ kind: "network" });
    download.broken = false;
    await expect(checkContract("MeResponse", me)).resolves.toEqual(me);
    await expect(checkContract("MeResponse", { signed_in: "yes" })).rejects.toMatchObject({
      kind: "bad_response",
    });
  });
});
