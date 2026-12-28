import { cacheLife } from "next/cache";
import { beforeEach, describe, expect, it, vi } from "vitest";

import { api } from "@/lib/api";
import { cachedMacro } from "@/lib/cached";
import type { MacroCard } from "@/types/api";

vi.mock("next/cache", () => ({ cacheLife: vi.fn() }));

const card = (overrides: Partial<MacroCard>): MacroCard => ({
  id: "DGS10", title: "10-year", group: "Interest rates", unit: "%", transform: "level", source_title: null,
  frequency: null, latest: null, previous: null, change: null, observations: [], as_of: null, stale: false,
  error: null, ...overrides,
});

describe("cachedMacro", () => {
  beforeEach(() => vi.mocked(cacheLife).mockClear());

  it.each([
    ["hours", card({})],
    ["seconds", card({ error: "This series couldn't be loaded right now." })],
    ["seconds", card({ stale: true })],
  ])("caches for %s", async (life, second) => {
    vi.spyOn(api, "macro").mockResolvedValue({ cards: [card({}), second], configured: true });
    await cachedMacro();
    expect(cacheLife).toHaveBeenCalledExactlyOnceWith(life);
  });
});
