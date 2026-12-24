import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { MarkdownBody } from "@/components/organisms/MarkdownViewer";

vi.mock("@/api/graph", () => ({
  searchEntities: vi.fn(async (_mundo: string, query: string) =>
    query === "El Muelle Alto"
      ? [{ name: "El Muelle Alto", path: "lore/ciudad/el-muelle-alto.md" }]
      : [],
  ),
}));

describe("wikilinks in MarkdownBody", () => {
  it("navigates to the target entity page instead of reloading", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter
        initialEntries={["/wiki/Marescalia/lore/ciudad/la-plaza.md"]}
      >
        <Routes>
          <Route
            path="/wiki/:mundo/lore/*"
            element={
              <MarkdownBody
                content={"Ver [[El Muelle Alto]]."}
                mundo="Marescalia"
              />
            }
          />
          <Route
            path="/wiki/:mundo/entity/*"
            element={<div data-testid="entity-route" />}
          />
        </Routes>
      </MemoryRouter>,
    );

    const link = await screen.findByRole("link", {
      name: "El Muelle Alto",
    });
    expect(link).toHaveAttribute(
      "href",
      "/wiki/Marescalia/entity/El%20Muelle%20Alto",
    );

    await user.click(link);

    expect(screen.getByTestId("entity-route")).toBeInTheDocument();
  });

  it("keeps sanitizing unsafe protocols in normal markdown links", () => {
    render(
      <MemoryRouter>
        <MarkdownBody
          content={"[peligroso](javascript:alert(1))"}
          mundo="Marescalia"
        />
      </MemoryRouter>,
    );

    const link = screen.getByText("peligroso").closest("a");
    expect(link?.getAttribute("href") ?? "").not.toContain("javascript");
  });
});
