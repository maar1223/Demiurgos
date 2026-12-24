import { describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import { MarkdownBody } from "@/components/organisms/MarkdownViewer";

vi.mock("@/api/graph", () => ({
  searchEntities: vi.fn(async (_mundo: string, query: string) =>
    query === "El Muelle Alto" || query === "el-muelle-alto"
      ? [{ name: "El Muelle Alto", path: "lore/ciudad/el-muelle-alto.md" }]
      : [],
  ),
}));

function EditorProbe() {
  const { section, "*": splat } = useParams();
  return <div data-testid="editor-route">{`${section}/${splat}`}</div>;
}

describe("wikilinks in MarkdownBody", () => {
  it("navigates to the target ficha in the central editor instead of reloading", async () => {
    const user = userEvent.setup();
    render(
      <MemoryRouter
        initialEntries={["/wiki/Marescalia/lore/ciudad/la-plaza.md"]}
      >
        <Routes>
          <Route
            path="/wiki/:mundo/lore/ciudad/la-plaza.md"
            element={
              <MarkdownBody
                content={"Ver [[El Muelle Alto]]."}
                mundo="Marescalia"
              />
            }
          />
          <Route path="/wiki/:mundo/:section/*" element={<EditorProbe />} />
        </Routes>
      </MemoryRouter>,
    );

    const link = await screen.findByRole("link", {
      name: "El Muelle Alto",
    });
    expect(link).toHaveAttribute(
      "href",
      "/wiki/Marescalia/lore/ciudad/el-muelle-alto.md",
    );

    await user.click(link);

    expect(screen.getByTestId("editor-route")).toHaveTextContent(
      "lore/ciudad/el-muelle-alto.md",
    );
  });

  it("renders an alias wikilink by label and resolves it by target", async () => {
    render(
      <MemoryRouter
        initialEntries={["/wiki/Marescalia/lore/ciudad/la-plaza.md"]}
      >
        <Routes>
          <Route
            path="/wiki/:mundo/lore/*"
            element={
              <MarkdownBody
                content={"Ver [[el-muelle-alto|El Muelle Alto]]."}
                mundo="Marescalia"
              />
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    const link = await screen.findByRole("link", {
      name: "El Muelle Alto",
    });
    expect(link).toHaveAttribute(
      "href",
      "/wiki/Marescalia/lore/ciudad/el-muelle-alto.md",
    );
    expect(screen.queryByText(/el-muelle-alto/)).not.toBeInTheDocument();
  });

  it("shows a dead alias wikilink with the label struck through and Crear", async () => {
    render(
      <MemoryRouter
        initialEntries={["/wiki/Marescalia/lore/ciudad/la-plaza.md"]}
      >
        <Routes>
          <Route
            path="/wiki/:mundo/lore/*"
            element={
              <MarkdownBody
                content={"Ver [[fantasma|El Fantasma]]."}
                mundo="Marescalia"
              />
            }
          />
        </Routes>
      </MemoryRouter>,
    );

    const label = await screen.findByText("El Fantasma", {
      selector: "span.line-through",
    });
    expect(label).toBeInTheDocument();
    const create = screen.getByRole("link", { name: /crear/i });
    expect(create).toHaveAttribute(
      "href",
      "/wiki/Marescalia/entity/fantasma",
    );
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
