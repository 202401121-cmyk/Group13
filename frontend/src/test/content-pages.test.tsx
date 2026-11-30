/**
 * The content pages (Features, About, Contact, FAQ, Privacy), each drawn by its own route module in a real router
 * (US-32): its title for the browser tab, its heading, and where its links go.
 */
import { afterEach, describe, expect, it } from "vitest";
import type { AnyRoute } from "@tanstack/react-router";
import { Route as AboutRoute } from "@/routes/about";
import { Route as ContactRoute } from "@/routes/contact";
import { Route as FaqRoute } from "@/routes/faq";
import { Route as FeaturesRoute } from "@/routes/features";
import { Route as PrivacyRoute } from "@/routes/privacy";
import {
  allByRole,
  click,
  getByRole,
  hasText,
  landedOn,
  renderPage,
  unmountPage,
} from "./helpers/memoryRouter";

afterEach(unmountPage);

type Head = { meta: { title?: string }[] };
const titleOf = (route: AnyRoute) =>
  (route.options.head as () => Head)().meta.find((m) => m.title)?.title;

const open = (route: AnyRoute, path: string) => renderPage(route, { path, url: path });

describe("the content pages' titles", () => {
  it.each([
    ["Features", FeaturesRoute, "Features — ShopSense"],
    ["About", AboutRoute, "About ShopSense — ShopSense"],
    ["Contact", ContactRoute, "Contact — ShopSense"],
    ["FAQ", FaqRoute, "FAQ — ShopSense"],
    ["Privacy", PrivacyRoute, "Privacy — ShopSense"],
  ])("%s names itself in the browser tab", (_, route, title) => {
    expect(titleOf(route as AnyRoute)).toBe(title);
  });
});

describe("Features", () => {
  it("lists what ShopSense does, each feature under its own heading", async () => {
    await open(FeaturesRoute, "/features");
    expect(getByRole("heading", /^From a vague need to a decision you can defend/)).toBeTruthy();
    for (const name of ["Plain-English requests", "A short interview", "Prices, checked"]) {
      expect(getByRole("heading", name)).toBeTruthy();
    }
  });
});

describe("About", () => {
  it("leads to a new search, and to the team", async () => {
    await open(AboutRoute, "/about");
    expect(getByRole("heading", "Shopping research, without the guesswork.")).toBeTruthy();
    const main = getByRole("main");
    expect(allByRole("link", undefined, main).map((a) => a.getAttribute("href"))).toEqual(
      expect.arrayContaining(["/research", "/contact"]),
    );
    await click(
      allByRole("link", undefined, main).find((a) => a.getAttribute("href") === "/contact")!,
    );
    expect(await landedOn()).toBe("/contact");
  });
});

describe("Contact", () => {
  it("points questions to the FAQ and data to Privacy", async () => {
    await open(ContactRoute, "/contact");
    expect(getByRole("heading", "Talk to the team")).toBeTruthy();
    expect(getByRole("link", "Read Privacy").getAttribute("href")).toBe("/privacy");
    await click(getByRole("link", "Read the FAQ"));
    expect(await landedOn()).toBe("/faq");
  });
});

describe("FAQ", () => {
  it("answers each question under it, and links to sign-in and Privacy", async () => {
    await open(FaqRoute, "/faq");
    expect(getByRole("heading", "Questions, answered")).toBeTruthy();
    expect(hasText("Is ShopSense free?")).toBe(true);
    expect(hasText("Yes. ShopSense is a student project, and there is nothing to pay.")).toBe(true);
    expect(getByRole("link", "sign in with Google").getAttribute("href")).toBe("/sign-in");
    expect(getByRole("link", "Privacy", getByRole("main")).getAttribute("href")).toBe("/privacy");
  });
});

describe("Privacy", () => {
  it("says what is kept, section by section", async () => {
    await open(PrivacyRoute, "/privacy");
    expect(getByRole("heading", "Privacy")).toBeTruthy();
    for (const name of ["What we save", "If you search as a guest", "How long we keep it"]) {
      expect(getByRole("heading", name)).toBeTruthy();
    }
  });
});
