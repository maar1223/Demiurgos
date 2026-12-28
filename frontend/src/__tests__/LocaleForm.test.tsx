import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { LocaleProvider } from "@/i18n/LocaleProvider";
import { LocaleForm } from "@/components/organisms/LocaleForm";
import { getLocale } from "@/api/config";
import { submitStep0 } from "@/api/onboarding";
import { tEs } from "@/__tests__/i18nTestUtils";
import type { LocaleSettings } from "@/api/types";
import type { Mock } from "vitest";

vi.mock("@/api/config", () => ({ getLocale: vi.fn() }));
vi.mock("@/api/onboarding", () => ({ submitStep0: vi.fn() }));

const ES_LOCALE: LocaleSettings = {
  ui: "es",
  conversation: "es",
  content: "es",
  region: null,
  region_explicit: false,
  iana_timezone: "UTC",
};

const SAVED_STATUS = {
  completed: false,
  current_step: "account",
  completed_steps: ["step0"],
  pending_steps: ["account"],
  remote_pending: [],
  blocking_pending: ["account"],
};

function renderForm() {
  return render(
    <LocaleProvider>
      <LocaleForm />
    </LocaleProvider>,
  );
}

describe("LocaleForm (AD-7 inherit semantics, UI-REQ-3)", () => {
  beforeEach(() => {
    (getLocale as Mock).mockReset();
    (getLocale as Mock).mockResolvedValue(ES_LOCALE);
    (submitStep0 as Mock).mockReset();
    (submitStep0 as Mock).mockResolvedValue(SAVED_STATUS);
  });

  it("offers the inherit option first on the conversation and content selects", async () => {
    renderForm();

    const conversation = await screen.findByLabelText(tEs("locale.conversation"));
    const options = within(conversation).getAllByRole("option");
    expect(options[0]).toHaveValue("");
    expect(options[0]).toHaveTextContent(tEs("locale.inherit"));

    const content = screen.getByLabelText(tEs("locale.content"));
    const contentOptions = within(content).getAllByRole("option");
    expect(contentOptions[0]).toHaveValue("");
    expect(contentOptions[0]).toHaveTextContent(tEs("locale.inherit"));
  });

  it("defaults domains to inherit and persists explicit=false with the ui value", async () => {
    const user = userEvent.setup();
    renderForm();

    const conversation = await screen.findByLabelText(tEs("locale.conversation"));
    expect(conversation).toHaveValue("");
    expect(screen.getByLabelText(tEs("locale.content"))).toHaveValue("");

    await user.click(screen.getByRole("button", { name: tEs("common.save") }));

    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith({
        ui: "es",
        conversation: "es",
        content: "es",
        conversation_explicit: false,
        content_explicit: false,
        region: null,
        region_explicit: false,
        iana_timezone: "UTC",
      }),
    );
  });

  it("persists an explicit domain override when a language is selected", async () => {
    const user = userEvent.setup();
    renderForm();

    const conversation = await screen.findByLabelText(tEs("locale.conversation"));
    await user.selectOptions(conversation, "en");

    await user.click(screen.getByRole("button", { name: tEs("common.save") }));

    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith(
        expect.objectContaining({
          conversation: "en",
          conversation_explicit: true,
          content: "es",
          content_explicit: false,
        }),
      ),
    );
  });

  it("refreshes the backend-authoritative locale after a successful save", async () => {
    const user = userEvent.setup();
    renderForm();

    await screen.findByLabelText(tEs("locale.conversation"));
    await user.click(screen.getByRole("button", { name: tEs("common.save") }));

    // Provider refine + form prefill + refreshLocale after save.
    await waitFor(() => expect(getLocale).toHaveBeenCalledTimes(3));
  });


  it("offers the region as a select and persists the chosen code", async () => {
    const user = userEvent.setup();
    renderForm();

    const regionSelect = await screen.findByLabelText(tEs("locale.region"));
    expect(regionSelect).toHaveRole("combobox");
    expect(regionSelect).toHaveValue("");
    const options = within(regionSelect).getAllByRole("option");
    expect(options[0]).toHaveValue("");
    expect(options[0]).toHaveTextContent(tEs("locale.regionNone"));
    expect(options.some((option) => (option as HTMLOptionElement).value === "AR")).toBe(true);

    await user.selectOptions(regionSelect, "AR");
    await user.click(screen.getByLabelText(tEs("locale.regionExplicit")));
    await user.click(screen.getByRole("button", { name: tEs("common.save") }));

    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith(
        expect.objectContaining({ region: "AR", region_explicit: true }),
      ),
    );
  });

  it("routes every label through the catalogue (UI-REQ-2)", async () => {
    renderForm();

    expect(await screen.findByLabelText(tEs("locale.ui"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.conversation"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.content"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.region"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.regionExplicit"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.timezone"))).toBeInTheDocument();
    expect(screen.getByText(tEs("locale.form.intro"))).toBeInTheDocument();
  });

  it("grid variant uses short labels, hides the override checkbox and treats a chosen region as explicit", async () => {
    const user = userEvent.setup();
    render(
      <LocaleProvider>
        <LocaleForm variant="grid" submitLabel={tEs("common.continue")} />
      </LocaleProvider>,
    );

    expect(await screen.findByLabelText(tEs("locale.ui"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.regionShort"))).toBeInTheDocument();
    expect(screen.getByLabelText(tEs("locale.timezoneShort"))).toBeInTheDocument();
    expect(screen.getByText(tEs("locale.gridHelp"))).toBeInTheDocument();
    expect(screen.queryByLabelText(tEs("locale.regionExplicit"))).toBeNull();
    expect(screen.queryByText(tEs("locale.form.intro"))).toBeNull();

    await user.selectOptions(screen.getByLabelText(tEs("locale.regionShort")), "AR");
    await user.click(
      screen.getByRole("button", { name: tEs("common.continue") }),
    );
    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith(
        expect.objectContaining({ region: "AR", region_explicit: true }),
      ),
    );
  });

  it("suggests the matching time zone when a region is picked, and lets the user override it", async () => {
    const user = userEvent.setup();
    render(
      <LocaleProvider>
        <LocaleForm variant="grid" submitLabel={tEs("common.continue")} />
      </LocaleProvider>,
    );

    const region = await screen.findByLabelText(tEs("locale.regionShort"));
    const timezone = screen.getByLabelText(tEs("locale.timezoneShort"));
    expect(timezone).toHaveValue("UTC");

    await user.selectOptions(region, "VE");
    expect(timezone).toHaveValue("America/Caracas");

    await user.selectOptions(region, "AR");
    expect(timezone).toHaveValue("America/Argentina/Buenos_Aires");

    // The suggestion is visible and overridable; the manual override wins.
    await user.selectOptions(timezone, "Europe/Madrid");
    await user.click(
      screen.getByRole("button", { name: tEs("common.continue") }),
    );
    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith(
        expect.objectContaining({
          region: "AR",
          iana_timezone: "Europe/Madrid",
        }),
      ),
    );
  });

  it("keeps the time zone untouched when the region is cleared", async () => {
    const user = userEvent.setup();
    render(
      <LocaleProvider>
        <LocaleForm variant="grid" submitLabel={tEs("common.continue")} />
      </LocaleProvider>,
    );

    const region = await screen.findByLabelText(tEs("locale.regionShort"));
    const timezone = screen.getByLabelText(tEs("locale.timezoneShort"));
    await user.selectOptions(region, "CO");
    expect(timezone).toHaveValue("America/Bogota");
    await user.selectOptions(region, "");
    expect(timezone).toHaveValue("America/Bogota");
  });

  it("grid variant sends region null and explicit false when no region is chosen", async () => {
    const user = userEvent.setup();
    render(
      <LocaleProvider>
        <LocaleForm variant="grid" submitLabel={tEs("common.continue")} />
      </LocaleProvider>,
    );

    await screen.findByLabelText(tEs("locale.regionShort"));
    await user.click(
      screen.getByRole("button", { name: tEs("common.continue") }),
    );
    await waitFor(() =>
      expect(submitStep0).toHaveBeenCalledWith(
        expect.objectContaining({ region: null, region_explicit: false }),
      ),
    );
  });
});