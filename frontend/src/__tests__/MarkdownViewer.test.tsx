import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { MarkdownBody, MarkdownViewer } from "@/components/organisms/MarkdownViewer";

describe("MarkdownViewer", () => {
  it("renders markdown body without YAML frontmatter", () => {
    render(
      <MarkdownViewer
        content={
          "---\ntype: Personaje\ntitle: Anisa\n---\n# Anisa\n\nVive en el valle.\n"
        }
      />,
    );

    // Frontmatter keys must never leak into the rendered output
    expect(screen.queryByText(/type: Personaje/)).not.toBeInTheDocument();
    expect(screen.queryByText(/title: Anisa/)).not.toBeInTheDocument();
    expect(screen.queryByText(/^---$/)).not.toBeInTheDocument();

    // The body renders normally
    expect(screen.getByRole("heading", { level: 1, name: "Anisa" })).toBeInTheDocument();
    expect(screen.getByText(/Vive en el valle/)).toBeInTheDocument();
  });

  it("renders plain content without frontmatter unchanged", () => {
    render(<MarkdownViewer content={"# Título\n\nSin metadatos."} />);

    expect(screen.getByRole("heading", { level: 1, name: "Título" })).toBeInTheDocument();
    expect(screen.getByText(/Sin metadatos/)).toBeInTheDocument();
  });
});

describe("MarkdownBody linkFichaPaths", () => {
  it("turns a backticked ficha path into a link to the central editor", () => {
    render(
      <MemoryRouter>
        <MarkdownBody
          content={"Fuentes: `personajes/hesia-vitri.md`"}
          mundo="Vibrantes"
          linkFichaPaths
        />
      </MemoryRouter>,
    );

    const link = screen.getByRole("link", { name: "personajes/hesia-vitri.md" });
    expect(link).toHaveAttribute(
      "href",
      "/wiki/Vibrantes/personajes/hesia-vitri.md",
    );
  });

  it("leaves inline code as code when the flag is off", () => {
    render(
      <MemoryRouter>
        <MarkdownBody content={"Fuentes: `personajes/hesia-vitri.md`"} mundo="Vibrantes" />
      </MemoryRouter>,
    );

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
    expect(screen.getByText("personajes/hesia-vitri.md")).toBeInTheDocument();
  });

  it("never links an unsafe path", () => {
    render(
      <MemoryRouter>
        <MarkdownBody
          content={"Fuentes: `../etc/passwd.md`, `lore/../x.md`, `/abs/x.md`"}
          mundo="Vibrantes"
          linkFichaPaths
        />
      </MemoryRouter>,
    );

    expect(screen.queryByRole("link")).not.toBeInTheDocument();
  });
});
