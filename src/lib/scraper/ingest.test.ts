import { describe, expect, it } from "vitest";

import { postedAtOf, scrapedDedupeKey } from "./ingest";

const job = {
  url: "https://example.com/jobs/123?utm_source=linkedin&ref=feed",
  company: "Example Systems",
  title: "Software Engineer I",
  location: "Bengaluru",
  externalId: "abc123",
  profile: "vivek",
};

describe("scrapedDedupeKey", () => {
  it("ignores tracking parameters and the trailing slash", () => {
    expect(scrapedDedupeKey(job)).toBe(
      scrapedDedupeKey({ ...job, url: "https://example.com/jobs/123/" }),
    );
  });

  it("canonicalizes LinkedIn URLs across country subdomains, slugs, and position/pageNum params", () => {
    const fromGuestSearch = {
      ...job,
      url: "https://in.linkedin.com/jobs/view/sde-1-security-engineer-at-navi-4435216110?position=1&pageNum=0&refId=abc&trackingId=xyz",
    };
    const canonical = {
      ...job,
      url: "https://www.linkedin.com/jobs/view/4435216110/",
    };
    expect(scrapedDedupeKey(fromGuestSearch)).toBe(scrapedDedupeKey(canonical));
  });

  it("keeps the same posting separate for each profile", () => {
    expect(scrapedDedupeKey(job)).not.toBe(scrapedDedupeKey({ ...job, profile: "amit" }));
  });

  it("falls back to company, title and place when there is no link", () => {
    const noLink = { ...job, url: "" };
    expect(scrapedDedupeKey(noLink)).toBe(
      scrapedDedupeKey({ ...noLink, title: "  SOFTWARE   ENGINEER I " }),
    );
    expect(scrapedDedupeKey(noLink)).not.toBe(
      scrapedDedupeKey({ ...noLink, company: "Another Company" }),
    );
  });

  it("falls back to the source id when there is no link or company", () => {
    const bare = { url: "", company: "", title: "", location: "", externalId: "abc123", profile: "vivek" };
    expect(scrapedDedupeKey(bare)).toBe(scrapedDedupeKey({ ...bare }));
    expect(scrapedDedupeKey(bare)).not.toBe(scrapedDedupeKey({ ...bare, externalId: "other" }));
  });
});

describe("postedAtOf", () => {
  it("reads a plain date and an ISO timestamp at UTC midnight", () => {
    expect(postedAtOf("2026-10-27")?.toISOString()).toBe("2026-10-27T00:00:00.000Z");
    expect(postedAtOf("2026-10-27T18:30:00Z")?.toISOString()).toBe("2026-10-27T00:00:00.000Z");
  });

  it("returns null for empty or human wording", () => {
    expect(postedAtOf("")).toBeNull();
    expect(postedAtOf(null)).toBeNull();
    expect(postedAtOf("2 days ago")).toBeNull();
    expect(postedAtOf("2026-13-40")).toBeNull();
  });
});
