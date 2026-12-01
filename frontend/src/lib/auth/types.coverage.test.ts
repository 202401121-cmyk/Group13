/** The avatar's letters for a one-word name and for an email, and noting who searches when storage is blocked. */
import { describe, expect, it } from "vitest";
import { memoryStorage } from "@/test/helpers/fakeAuth";
import { noteWho, WHO_KEY } from "./sessionReset";
import { initialsOf } from "./types";

describe("initialsOf", () => {
  it("a one-word name gives its first letter", () => {
    expect(initialsOf({ name: "asha", email: null })).toBe("A");
  });

  it("an email gives its first letter, never split at a space or a dot", () => {
    expect(initialsOf({ name: null, email: "rao.asha@example.test" })).toBe("R");
  });
});

describe("noteWho with storage that can't be written", () => {
  it("says nothing changed, and leaves the searches alone", () => {
    const storage = memoryStorage();
    storage.setItem(WHO_KEY, "u1");
    storage.setItem("shopsense.request.v1", "{}");
    storage.setItem = () => {
      throw new Error("quota exceeded");
    };
    expect(noteWho("u2", storage)).toBe(false);
    expect(storage.getItem("shopsense.request.v1")).toBe("{}");
  });
});
