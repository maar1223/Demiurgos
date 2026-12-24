import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import type { Mock } from "vitest";
import { EntitySearchPanel } from "@/components/organisms/EntitySearchPanel";
import { useEntitySearch } from "@/hooks/useEntitySearch";
import { tEs } from "@/__tests__/i18nTestUtils";
import type { SearchResult } from "@/api/types";

vi.mock("@/hooks/useEntitySearch", () => ({ useEntitySearch: vi.fn() }));

const KAEL: SearchResult = {
  name: "Kael Thornwood",
  path: "personajes/kael.md",
  type: "personaje",
  title: "Kael Thornwood",
  description: "",
  tags: [],
  link_count: 0,
  score: 1,
};

function mockSearch(results: SearchResult[] = [KAEL]) {
  (useEntitySearch as Mock).mockReturnValue({
    results,
    isLoading: false,
    error: null,
    mutate: vi.fn(),
  });
}

describe("EntitySearchPanel", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    mockSearch();
  });

  it("explains the real insert flow", () => {
    render(<EntitySearchPanel mundo="Vibrantes" />);
    expect(screen.getByText(tEs("entitySearch.flowHint"))).toBeInTheDocument();
  });

  it("inserts the clicked result when insertion is enabled", async () => {
    const user = userEvent.setup();
    const onInsert = vi.fn();
    render(<EntitySearchPanel mundo="Vibrantes" onInsert={onInsert} />);

    await user.type(
      screen.getByRole("textbox", { name: tEs("entitySearch.searchAria") }),
      "Kael",
    );
    await user.click(screen.getByRole("option", { name: /Kael Thornwood/ }));

    expect(onInsert).toHaveBeenCalledWith(KAEL);
  });

  it("does not insert in read mode and keeps the query for edit mode", async () => {
    const user = userEvent.setup();
    const onInsert = vi.fn();
    const { rerender } = render(
      <EntitySearchPanel
        mundo="Vibrantes"
        onInsert={onInsert}
        insertEnabled={false}
      />,
    );

    expect(
      screen.getByText(tEs("entitySearch.readOnlyHint")),
    ).toBeInTheDocument();
    const input = screen.getByRole("textbox", {
      name: tEs("entitySearch.searchAria"),
    });
    await user.type(input, "Kael");

    const option = screen.getByRole("option", { name: /Kael Thornwood/ });
    expect(option).toBeDisabled();
    await user.click(option);
    expect(onInsert).not.toHaveBeenCalled();

    // Entering edit mode keeps the typed query and enables insertion.
    rerender(
      <EntitySearchPanel
        mundo="Vibrantes"
        onInsert={onInsert}
        insertEnabled
      />,
    );
    expect(input).toHaveValue("Kael");
    await user.click(screen.getByRole("option", { name: /Kael Thornwood/ }));
    expect(onInsert).toHaveBeenCalledWith(KAEL);
  });
});
