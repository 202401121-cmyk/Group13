/**
 * US-36 (S6-25, D-112): a claim quoted from a comment that may be promotional is labelled, never hidden or deleted.
 * The source drawer shows "May be promotional" and the reason in words beside its quote, in the claim's own list item;
 * the printout and the CSV say so too. The label reaches the page from a live result, the evidence route and a shared
 * result opened signed out; a result saved before 1.15.0, with neither field, reads as not flagged.
 */
import type { ReactElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";
import evidenceDisputed from "@contracts/examples/evidence_disputed.json";
import searchExample from "@contracts/examples/search_result.json";
import sharedResult from "@/test/fixtures/shared_result.json";
import { PrintEvidence } from "@/components/results/PrintEvidence";
import { SourceDrawer, type SourceTarget } from "@/components/results/SourceDrawer";
import { createLiveResearchService, resultFromSearch } from "@/lib/results/liveAdapter";
import {
  PROMOTIONAL_LABEL,
  PROMOTIONAL_REASON_WORDS,
  promotionalWords,
} from "@/lib/results/promotional";
import type { ClaimView, ProductResult, ResearchResult } from "@/lib/results/types";
import { createLiveShareService } from "@/lib/share/liveAdapter";
import type { SearchResult } from "@/types/contracts/SearchResult";
import { BASE, fakeBackend, json } from "./helpers/fakeBackend";

const FLAGGED = "clm_46feb890769b8225"; // the made-up Reddit comment on Kestrel Slim 15's disputed battery life
const HONEST = "clm_2c31271c5c981d18"; // the maker's page on the same value
const T0 = Date.parse(searchExample.started_at);

type Json = Record<string, unknown>;

/** Claims or citations as the backend sends them since 1.15.0, with the Reddit comment's labelled. */
function labelled(list: readonly object[], reason = "repeated_text"): Json[] {
  return list.map((c) => {
    const copy = { ...(c as Json) };
    if (copy["claim_id"] === FLAGGED)
      Object.assign(copy, { promotional: true, promotional_reason: reason });
    return copy;
  });
}

/** As a row saved before 1.15.0 holds them: neither field. */
function before115(list: readonly object[]): Json[] {
  return list.map((c) => {
    const { promotional: _p, promotional_reason: _r, ...rest } = c as Json;
    return rest;
  });
}

const allClaims = (r: Pick<ResearchResult, "products">) =>
  r.products.flatMap((p) => p.criteria.flatMap((c) => c.claims ?? []));

function show(ui: ReactElement): HTMLElement {
  const host = document.createElement("div");
  host.innerHTML = renderToStaticMarkup(ui);
  return host;
}

const quoted = (id: string, quote: string | null, typeLabel: string): ClaimView => ({
  claimId: id,
  side: "supporting",
  quote,
  quoteWithheld: quote === null ? "Reddit's words aren't kept in saved results." : null,
  source: {
    id: `src_${id}`,
    name: typeLabel === "Reddit" ? "r/SampleDeals" : "reviews.example.com",
    typeLabel,
    url: "https://example.com/source",
    dateLabel: null,
  },
});
const honest = quoted("clm_a", "Battery lasts about nine hours in our test.", "Review site");
const promo: ClaimView = {
  ...quoted("clm_b", "Grab it with my code before the sale ends.", "Reddit"),
  promotional: true,
  promotionalReason: "links",
};

function drawer(claims: ClaimView[]) {
  const target: SourceTarget = {
    productId: "prd_x",
    productName: "Sample laptop",
    criterion: { criterionId: "battery_life", label: "Battery life", state: "verified", claims },
  };
  const evidence = { state: null, claims, withheldReason: null, from: "citations" } as const;
  return show(<SourceDrawer target={target} evidence={evidence} onClose={() => {}} />);
}

describe("the words for a label", () => {
  it("names each reason in plain words, and nothing for a claim that isn't flagged", () => {
    expect(PROMOTIONAL_LABEL).toBe("May be promotional");
    expect(PROMOTIONAL_REASON_WORDS).toEqual({
      links: "contains links",
      repeated_text: "repeated in several comments",
      promotional_wording: "reads like an advert",
    });
    expect(promotionalWords({ promotional: true, promotionalReason: "repeated_text" })).toBe(
      "repeated in several comments",
    );
    expect(promotionalWords({})).toBeNull(); // a result saved before 1.15.0
    expect(promotionalWords({ promotional: false, promotionalReason: null })).toBeNull();
    expect(promotionalWords({ promotional: true, promotionalReason: null })).toBeNull();
  });
});

describe("the source drawer", () => {
  it("labels a flagged comment beside its quote, and not the honest source beside it", () => {
    const d = drawer([honest, promo]);
    const [first, second] = [...d.querySelectorAll("li")];
    // The flagged claim stays, with its quote; the badge and the reason are in its own list item, read with it.
    expect(second).toHaveTextContent("Grab it with my code before the sale ends.");
    expect(second).toHaveTextContent(/May be promotional\s*:\s*contains links/);
    expect(second!.querySelector("blockquote")).not.toBeNull();
    const note = [...second!.querySelectorAll("p")].find((p) =>
      p.textContent?.includes(PROMOTIONAL_LABEL),
    )!;
    expect(note.closest("[aria-hidden]")).toBeNull();
    expect(note.querySelector("svg")?.getAttribute("aria-hidden")).toBe("true"); // the icon is extra; words carry it
    expect(first).not.toHaveTextContent(PROMOTIONAL_LABEL);
    expect(d.querySelectorAll("li")).toHaveLength(2); // nothing hidden or left out
  });

  it("keeps the label where a saved result withheld the quote", () => {
    const withheld: ClaimView = {
      ...quoted("clm_c", null, "Reddit"),
      promotional: true,
      promotionalReason: "repeated_text",
    };
    const item = drawer([withheld]).querySelector("li")!;
    expect(item).toHaveTextContent("Reddit's words aren't kept in saved results.");
    expect(item).toHaveTextContent(/May be promotional\s*:\s*repeated in several comments/);
  });
});

describe("the printout", () => {
  it('says "May be promotional" and why next to a flagged quote only', () => {
    const product = {
      id: "prd_x",
      name: "Sample laptop",
      rank: 1,
      score: 80,
      confidence: "high",
      offers: [],
      criteria: [
        {
          criterionId: "battery_life",
          label: "Battery life",
          state: "verified",
          value: "9 hours",
          claims: [honest, { ...promo, promotionalReason: "promotional_wording" }],
        },
      ],
    } as ProductResult;
    const lines = [
      ...show(<PrintEvidence products={[product]} />).querySelectorAll("[data-print-claim]"),
    ];
    expect(lines[0]).not.toHaveTextContent(PROMOTIONAL_LABEL);
    expect(lines[1]).toHaveTextContent("Grab it with my code before the sale ends.");
    expect(lines[1]).toHaveTextContent("(May be promotional: reads like an advert)");
  });
});

describe("the label from the backend", () => {
  it("reaches a live result's claims, beside the honest claim on the same value", () => {
    const data = { ...searchExample, citations: labelled(searchExample.citations) };
    const r = resultFromSearch(data as unknown as SearchResult, [], T0);
    const claims = allClaims(r);
    const flagged = claims.filter((c) => c.claimId === FLAGGED);
    expect(flagged.length).toBeGreaterThan(0);
    expect(flagged.every((c) => c.promotional && c.promotionalReason === "repeated_text")).toBe(
      true,
    );
    const others = claims.filter((c) => c.claimId !== FLAGGED);
    expect(others.some((c) => c.claimId === HONEST)).toBe(true);
    expect(others.every((c) => !("promotional" in c) && !("promotionalReason" in c))).toBe(true);
  });

  it("reads a result saved before 1.15.0 as not flagged", () => {
    const data = { ...searchExample, citations: before115(searchExample.citations) };
    const r = resultFromSearch(data as unknown as SearchResult, [], T0);
    expect(allClaims(r).length).toBeGreaterThan(0);
    expect(allClaims(r).every((c) => promotionalWords(c) === null && !c.promotional)).toBe(true);
  });

  it("reads a label with no reason as not flagged, as the contract never sends one", () => {
    const citations = labelled(searchExample.citations).map((c) =>
      c["claim_id"] === FLAGGED ? { ...c, promotional_reason: null } : c,
    );
    const r = resultFromSearch({ ...searchExample, citations } as unknown as SearchResult, [], T0);
    expect(allClaims(r).some((c) => c.promotional)).toBe(false);
  });

  it("reaches the evidence route's claims, beside the honest claim", async () => {
    const answer = { ...evidenceDisputed, claims: labelled(evidenceDisputed.claims, "links") };
    const { client } = fakeBackend(() => json(200, answer));
    const svc = createLiveResearchService(client, {
      baseUrl: BASE,
      openStream: () => {
        throw new Error("no stream is needed here");
      },
    });
    const { search_id: search, product_id: product, criterion_key: key } = evidenceDisputed;
    const ev = await svc.evidence(search, product, key, []);
    expect(ev.from).toBe("route");
    const byId = new Map(ev.claims.map((c) => [c.claimId, c]));
    expect(byId.get(FLAGGED)).toMatchObject({ promotional: true, promotionalReason: "links" });
    expect(byId.get(HONEST)).toBeDefined();
    expect(byId.get(HONEST)!.promotional).toBeUndefined();
  });

  it("shows on a shared result opened signed out, with the quote withheld, through the same drawer", async () => {
    const owner = fakeBackend(() => json(500, {}));
    const anyone = fakeBackend(() =>
      json(200, { ...sharedResult, citations: labelled(sharedResult.citations) }),
    );
    const service = createLiveShareService(
      owner.client,
      anyone.client,
      () => "https://shopsense.example",
    );
    const shared = await service.open("Ab3_-9xxxxxxxxxxxxxxxx");
    expect(anyone.calls[0]!.headers["Authorization"]).toBeUndefined(); // nobody signed in
    const kestrel = shared.result.products.find((p) => p.name === "Kestrel Slim 15")!;
    const battery = kestrel.criteria.find((c) => c.criterionId === "battery_life")!;
    const flagged = battery.claims!.find((c) => c.claimId === FLAGGED)!;
    expect(flagged).toMatchObject({
      quote: null,
      promotional: true,
      promotionalReason: "repeated_text",
    });
    const items = [...drawer(battery.claims!).querySelectorAll("li")];
    const labelledItems = items.filter((li) => li.textContent?.includes(PROMOTIONAL_LABEL));
    expect(labelledItems).toHaveLength(1);
    expect(labelledItems[0]).toHaveTextContent("repeated in several comments");
    expect(items.length).toBe(battery.claims!.length); // the honest maker's claim is still there, unlabelled
  });
});
