import { describe, expect, it } from "vitest";
import { rubricSaved, trackRubricSave } from "./rubricSaves";

describe("rubricSaved", () => {
  it("is false while a save under way fails, then true once it has settled", async () => {
    const sid = "sess_failingsave000000000000";
    let fail!: (e: unknown) => void;
    const save = new Promise<boolean>((_, reject) => {
      fail = reject;
    });
    trackRubricSave(sid, save);
    const waiting = rubricSaved(sid);
    fail(new Error("save refused"));
    await expect(waiting).resolves.toBe(false);
    await expect(rubricSaved(sid)).resolves.toBe(true);
  });

  it("is true only when every save under way lands", async () => {
    const sid = "sess_twosaves000000000000000";
    trackRubricSave(sid, Promise.resolve(true));
    trackRubricSave(sid, Promise.resolve(false));
    await expect(rubricSaved(sid)).resolves.toBe(false);
  });
});
