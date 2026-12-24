import { describe, expect, it } from "vitest";
import type { GraphEntity } from "@/api/types";
import {
  deriveEntityRelations,
  findCurrentEntity,
} from "@/lib/entityRelations";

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

describe("entity relation derivation", () => {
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
  const delta = entity({
    name: "Delta",
    type: "sistema",
    path: "lore/delta-stem.md",
  });
  const alfa = entity({
    id: "A::Alfa",
    name: "Alfa",
    type: "lugar",
    path: "lore/alfa.md",
    relaciones: ["B::Beta", "[[gamma-stem|Gamma Visible]]"],
    content: "Ver [[delta-stem|Delta]] y [[beta|Beta]].",
  });

  it("unions frontmatter relaciones and body wikilinks, deduped by destination", () => {
    const current = findCurrentEntity([alfa, beta, gamma, delta], {
      path: "lore/alfa.md",
    });
    const relations = deriveEntityRelations([alfa, beta, gamma, delta], current);

    expect(relations.map((r) => r.name)).toEqual([
      "Beta",
      "Gamma Visible",
      "Delta",
    ]);
    expect(relations.every((r) => r.resolved)).toBe(true);
    expect(relations[0]).toMatchObject({
      path: "lore/beta.md",
      type: "personaje",
    });
    expect(relations[1]).toMatchObject({
      path: "lore/gamma-stem.md",
      type: "lugar",
    });
    expect(relations[2]).toMatchObject({
      path: "lore/delta-stem.md",
      type: "sistema",
    });
  });

  it("shows an imported ficha whose relations live only in frontmatter", () => {
    const imported = entity({
      name: "Importada",
      path: "lore/importada.md",
      relaciones: ['"[[beta|Beta]]"'],
      content: "Sin wikilinks en el cuerpo.",
    });
    const current = findCurrentEntity([imported, beta], {
      path: "lore/importada.md",
    });
    const relations = deriveEntityRelations([imported, beta], current);

    expect(relations).toEqual([
      {
        key: "beta",
        name: "Beta",
        type: "personaje",
        path: "lore/beta.md",
        resolved: true,
      },
    ]);
  });

  it("skips self-links", () => {
    const self = entity({
      name: "Alfa",
      path: "lore/alfa.md",
      relaciones: ["[[alfa|Alfa]]"],
      content: "[[alfa|Alfa]] y [[beta|Beta]]",
    });
    const current = findCurrentEntity([self, beta], { path: "lore/alfa.md" });
    const relations = deriveEntityRelations([self, beta], current);

    expect(relations.map((r) => r.name)).toEqual(["Beta"]);
  });

  it("keeps unresolved relations muted with the alias label as display", () => {
    const orphan = entity({
      name: "Huerfana",
      path: "lore/huerfana.md",
      relaciones: ["[[fantasma|El Fantasma]]"],
    });
    const current = findCurrentEntity([orphan], { path: "lore/huerfana.md" });
    const relations = deriveEntityRelations([orphan], current);

    expect(relations).toEqual([
      {
        key: "fantasma",
        name: "El Fantasma",
        type: null,
        path: null,
        resolved: false,
      },
    ]);
  });

  it("resolves a bare relation id that contains a pipe", () => {
    const species = entity({
      id: "Áyagars | Reptiles Vibrantes",
      name: "Áyagars | Reptiles Vibrantes",
      type: "especie",
      path: "lore/ayagars-reptiles-vibrantes/ayagars-reptiles-vibrantes.md",
    });
    const child = entity({
      id: "Áyagars | Reptiles Vibrantes::Áyagar del 5to Stal – Aislador",
      name: "Áyagar del 5to Stal – Aislador",
      path: "lore/ayagars-reptiles-vibrantes/ayagar-del-5to-stal-aislador.md",
      relaciones: ["Áyagars | Reptiles Vibrantes"],
    });
    const current = findCurrentEntity([species, child], {
      path: child.path,
    });
    const relations = deriveEntityRelations([species, child], current);

    expect(relations).toEqual([
      {
        key: "Áyagars | Reptiles Vibrantes",
        name: "Áyagars | Reptiles Vibrantes",
        type: "especie",
        path: "lore/ayagars-reptiles-vibrantes/ayagars-reptiles-vibrantes.md",
        resolved: true,
      },
    ]);
  });

  it("finds the current entity by name when no path is supplied", () => {
    const found = findCurrentEntity([alfa, beta], { name: "b" });
    expect(found).toBeUndefined();
    expect(findCurrentEntity([alfa, beta], { name: "Beta" })?.path).toBe(
      "lore/beta.md",
    );
    expect(
      findCurrentEntity([alfa, beta], { name: "lore/beta.md" })?.path,
    ).toBe("lore/beta.md");
  });
});
