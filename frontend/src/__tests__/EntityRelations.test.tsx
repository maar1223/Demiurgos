import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import type { Mock } from "vitest";
import type { GraphEntity } from "@/api/types";
import { EntityRelations } from "@/components/organisms/EntityRelations";
import { useGraphEntities } from "@/hooks/useGraphEntities";
import { tEs } from "@/__tests__/i18nTestUtils";

vi.mock("@/hooks/useGraphEntities", () => ({ useGraphEntities: vi.fn() }));

function entity(overrides: Partial<GraphEntity> & { path: string; name: string }): GraphEntity {
  return {
    id: "",
    type: "ficha",
    status: "stable",
    content: "",
    forward_links: [],
    backlinks: [],
    relaciones: [],
    ...overrides,
  };
}

const alfa = entity({
  id: "A::Alfa",
  name: "Alfa",
  type: "lugar",
  path: "lore/alfa.md",
  relaciones: ["[[beta|Beta]]", "B::Beta"],
  content: "[[gamma-stem|Gamma Visible]]",
});
const beta = entity({
  id: "B::Beta",
  name: "Beta",
  type: "personaje",
  path: "lore/beta.md",
});
const gamma = entity({
  name: "Gamma Visible",
  type: "lugar",
  path: "lore/gamma-stem.md",
});

function mockGraph(
  value: Partial<ReturnType<typeof useGraphEntities>>,
) {
  (useGraphEntities as Mock).mockReturnValue({
    entities: [],
    links: [],
    isLoading: false,
    error: null,
    mutate: vi.fn(),
    ...value,
  });
}

function renderBlock(props: Partial<Parameters<typeof EntityRelations>[0]> = {}) {
  return render(
    <MemoryRouter>
      <EntityRelations mundo="Marescalia" entityPath="lore/alfa.md" {...props} />
    </MemoryRouter>,
  );
}

describe("EntityRelations", () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it("lists deduped relations as links to the destination ficha", () => {
    mockGraph({ entities: [alfa, beta, gamma] });
    renderBlock();

    expect(
      screen.getByText(tEs("relations.title")),
    ).toBeInTheDocument();
    const betaLink = screen.getByRole("link", { name: /Beta/ });
    expect(betaLink).toHaveAttribute(
      "href",
      "/wiki/Marescalia/lore/beta.md",
    );
    const gammaLink = screen.getByRole("link", { name: /Gamma Visible/ });
    expect(gammaLink).toHaveAttribute(
      "href",
      "/wiki/Marescalia/lore/gamma-stem.md",
    );
    expect(screen.getAllByRole("link")).toHaveLength(2);
  });

  it("renders the empty state when the current ficha has no relations", () => {
    mockGraph({
      entities: [entity({ name: "Sola", path: "lore/sola.md" })],
    });
    renderBlock({ entityPath: "lore/sola.md" });

    expect(screen.getByText(tEs("relations.empty"))).toBeInTheDocument();
  });

  it("renders a loading spinner while the graph is loading", () => {
    mockGraph({ isLoading: true });
    const { container } = renderBlock();

    expect(container.querySelector(".animate-spin")).not.toBeNull();
  });

  it("shows the error banner and retries", async () => {
    const mutate = vi.fn();
    mockGraph({ error: new Error("boom"), mutate });
    const user = userEvent.setup();
    renderBlock();

    expect(screen.getByRole("alert")).toHaveTextContent("boom");
    await user.click(screen.getByRole("button", { name: /reintentar/i }));
    expect(mutate).toHaveBeenCalled();
  });

  it("keeps unresolved relations as muted non-clickable text", () => {
    mockGraph({
      entities: [
        entity({
          name: "Rara",
          path: "lore/rara.md",
          relaciones: ["[[fantasma|El Fantasma]]"],
        }),
      ],
    });
    renderBlock({ entityPath: "lore/rara.md" });

    expect(screen.getByText("El Fantasma")).toBeInTheDocument();
    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByTitle(tEs("relations.unresolved"))).toBeInTheDocument();
  });

  it("finds the current entity by name (entity view)", () => {
    mockGraph({ entities: [alfa, beta, gamma] });
    renderBlock({ entityPath: undefined, entityName: "Alfa" });

    expect(screen.getByRole("link", { name: /Beta/ })).toBeInTheDocument();
  });

  it("renders back/forward ficha navigation buttons in the relations header", () => {
    mockGraph({ entities: [alfa, beta, gamma] });
    renderBlock();

    const back = screen.getByRole("button", { name: tEs("relations.back") });
    const forward = screen.getByRole("button", {
      name: tEs("relations.forward"),
    });
    expect(back).toBeDisabled();
    expect(forward).toBeDisabled();
    expect(back).toHaveTextContent(tEs("relations.backShort"));
    expect(forward).toHaveTextContent(tEs("relations.forwardShort"));
  });
});
