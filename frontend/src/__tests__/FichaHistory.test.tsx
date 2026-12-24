import { beforeEach, describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { Link, MemoryRouter, Route, Routes, useParams } from "react-router-dom";
import {
  resetFichaHistory,
  useFichaHistory,
  useTrackFichaHistory,
} from "@/hooks/useFichaHistory";
import { tEs } from "@/__tests__/i18nTestUtils";

function Tracker() {
  useTrackFichaHistory();
  return null;
}

function FichaNav() {
  const { canBack, canForward, goBack, goForward } = useFichaHistory();
  return (
    <>
      <button
        type="button"
        onClick={goBack}
        disabled={!canBack}
        aria-label={tEs("relations.back")}
      >
        back
      </button>
      <button
        type="button"
        onClick={goForward}
        disabled={!canForward}
        aria-label={tEs("relations.forward")}
      >
        forward
      </button>
    </>
  );
}

function FichaRoute() {
  const { file } = useParams();
  return (
    <div>
      <span data-testid="file">{file}</span>
      <Link to="/wiki/Marescalia/lore/b.md">go-b</Link>
      <Link to="/wiki/Marescalia/lore/c.md">go-c</Link>
    </div>
  );
}

function renderHarness() {
  return render(
    <MemoryRouter initialEntries={["/wiki/Marescalia/lore/a.md"]}>
      <Tracker />
      <FichaNav />
      <Routes>
        <Route path="/wiki/:mundo/lore/:file" element={<FichaRoute />} />
      </Routes>
    </MemoryRouter>,
  );
}

describe("ficha history navigation", () => {
  beforeEach(() => {
    resetFichaHistory();
  });

  it("navigates back and forward through visited fichas", async () => {
    const user = userEvent.setup();
    renderHarness();

    const back = screen.getByRole("button", { name: tEs("relations.back") });
    const forward = screen.getByRole("button", {
      name: tEs("relations.forward"),
    });

    expect(screen.getByTestId("file")).toHaveTextContent("a.md");
    expect(back).toBeDisabled();
    expect(forward).toBeDisabled();

    await user.click(screen.getByRole("link", { name: "go-b" }));
    expect(screen.getByTestId("file")).toHaveTextContent("b.md");
    expect(back).toBeEnabled();
    expect(forward).toBeDisabled();

    await user.click(back);
    expect(screen.getByTestId("file")).toHaveTextContent("a.md");
    expect(back).toBeDisabled();
    expect(forward).toBeEnabled();

    await user.click(forward);
    expect(screen.getByTestId("file")).toHaveTextContent("b.md");
    expect(back).toBeEnabled();
    expect(forward).toBeDisabled();
  });

  it("drops the forward branch after navigating to a new ficha", async () => {
    const user = userEvent.setup();
    renderHarness();

    await user.click(screen.getByRole("link", { name: "go-b" }));
    await user.click(
      screen.getByRole("button", { name: tEs("relations.back") }),
    );
    expect(
      screen.getByRole("button", { name: tEs("relations.forward") }),
    ).toBeEnabled();

    await user.click(screen.getByRole("link", { name: "go-c" }));
    expect(screen.getByTestId("file")).toHaveTextContent("c.md");
    expect(
      screen.getByRole("button", { name: tEs("relations.forward") }),
    ).toBeDisabled();
  });
});
