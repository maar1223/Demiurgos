import { beforeEach, describe, expect, it, vi } from "vitest";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import ProfilePage from "@/pages/ProfilePage";
import { getAuthStatus, getVaultConfig } from "@/api/wiki";
import { getReadiness } from "@/api/onboarding";
import {
  getAccountAvatar,
  removeAccountAvatar,
  setAccountAvatar,
} from "@/api/avatar";
import { AvatarImageError, prepareAvatarDataUrl } from "@/lib/avatarImage";
import type { Mock } from "vitest";

vi.mock("@/hooks/useWorlds", () => ({
  useWorlds: () => ({ worlds: [] }),
}));

vi.mock("@/api/onboarding", () => ({
  getReadiness: vi.fn(),
}));

vi.mock("@/api/wiki", () => ({
  getAuthStatus: vi.fn(),
  changeUsername: vi.fn(),
  changePassword: vi.fn(),
  removePassword: vi.fn(),
  rotateWords: vi.fn(),
  getVaultConfig: vi.fn(),
  enableVault: vi.fn(),
  disableVault: vi.fn(),
  setReauthInterval: vi.fn(),
}));

vi.mock("@/api/avatar", () => ({
  getAccountAvatar: vi.fn(),
  setAccountAvatar: vi.fn(),
  removeAccountAvatar: vi.fn(),
}));

vi.mock("@/lib/avatarImage", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@/lib/avatarImage")>();
  return { ...actual, prepareAvatarDataUrl: vi.fn() };
});

vi.mock("@/api/backup", () => ({
  getBackupStatus: vi.fn().mockResolvedValue({
    state: "pending",
    destination: null,
    mode: null,
    blocked: false,
    warning: null,
    last_write: null,
    copy: null,
  }),
}));

vi.mock("@/api/assistantSettings", () => ({
  getAssistantSettings: vi.fn().mockResolvedValue({
    provider: "opencode-go",
    base_url: "",
    model: "",
    model_metadata: { id: "", label: "", capability: "unknown", pricing: null },
    key_configured: false,
    models: [],
    active_profile: "",
    revision: 0,
    runtime_state: "saved-not-active",
  }),
}));

vi.mock("@/hooks/useLocalDevAuth", () => ({
  useLocalDevAuth: () => ({
    status: {
      mode: "local-dev",
      enabled: false,
      authenticated: false,
      label: null,
    },
    isLoading: false,
    error: null,
    start: vi.fn(),
    logout: vi.fn(),
  }),
}));

vi.mock("@/hooks/useAuthSession", () => ({
  useAuthSession: () => ({
    status: {
      mode: "credentials",
      enabled: true,
      authenticated: true,
      label: "el-autor",
      provider: "credentials",
    },
    isLoading: false,
    error: null,
  }),
}));

const credentialsStatus = {
  mode: "credentials",
  enabled: true,
  authenticated: true,
  label: "el-autor",
  provider: "credentials",
  last_auth_at: "2026-08-15T12:00:00+00:00",
  days_until_reauth: 4,
};

const vaultOnConfig = {
  enabled: true,
  account_exists: true,
  username: "el-autor",
  has_password: true,
  reauth_interval_d: 14,
  env_override: false,
};

function renderProfile() {
  return render(
    <MemoryRouter>
      <ProfilePage />
    </MemoryRouter>,
  );
}

async function cuentaPanel() {
  return within(await screen.findByRole("tabpanel"));
}

describe("Cuenta avatar (account-avatar)", () => {
  beforeEach(() => {
    vi.clearAllMocks();
    (getAuthStatus as Mock).mockResolvedValue(credentialsStatus);
    (getVaultConfig as Mock).mockResolvedValue(vaultOnConfig);
    (getReadiness as Mock).mockResolvedValue({
      local_editor: { probe: "local_editor", ok: true, detail: "ok" },
      cards: {},
      legacy: [],
    });
    (getAccountAvatar as Mock).mockResolvedValue({ avatar: null });
    (prepareAvatarDataUrl as Mock).mockResolvedValue(
      "data:image/webp;base64,UPLOAD",
    );
    (setAccountAvatar as Mock).mockResolvedValue({
      avatar: "data:image/webp;base64,STORED",
    });
    (removeAccountAvatar as Mock).mockResolvedValue({ avatar: null });
  });

  it("offers the optional avatar row without an avatar set", async () => {
    renderProfile();
    const panel = await cuentaPanel();

    expect(panel.getByText("Avatar", { selector: "p" })).toBeInTheDocument();
    expect(
      panel.getByRole("button", { name: "Elegir imagen" }),
    ).toBeInTheDocument();
    await waitFor(() => expect(getAccountAvatar).toHaveBeenCalled());
    expect(
      panel.queryByRole("button", { name: "Quitar" }),
    ).not.toBeInTheDocument();
    expect(panel.queryByTestId("cuenta-avatar-image")).not.toBeInTheDocument();
  });

  it("shows the stored avatar as a circular image with the remove action", async () => {
    (getAccountAvatar as Mock).mockResolvedValue({
      avatar: "data:image/webp;base64,SEED",
    });
    renderProfile();
    const panel = await cuentaPanel();

    const image = await panel.findByTestId("cuenta-avatar-image");
    expect(image).toHaveAttribute("src", "data:image/webp;base64,SEED");
    expect(image).toHaveClass("rounded-full");
    expect(panel.getByRole("button", { name: "Quitar" })).toBeInTheDocument();
  });

  it("uploads the prepared image and repaints the preview", async () => {
    const user = userEvent.setup();
    renderProfile();
    const panel = await cuentaPanel();

    const input = panel.getByLabelText("Elegir imagen");
    const file = new File(["x"], "selfie.png", { type: "image/png" });
    await user.upload(input, file);

    await waitFor(() =>
      expect(prepareAvatarDataUrl).toHaveBeenCalledWith(file),
    );
    await waitFor(() =>
      expect(setAccountAvatar).toHaveBeenCalledWith(
        "data:image/webp;base64,UPLOAD",
      ),
    );
    const image = await panel.findByTestId("cuenta-avatar-image");
    expect(image).toHaveAttribute("src", "data:image/webp;base64,STORED");
    expect(panel.getByRole("button", { name: "Quitar" })).toBeInTheDocument();
  });

  it("shows a localized error for an unusable image without calling the API", async () => {
    (prepareAvatarDataUrl as Mock).mockRejectedValue(
      new AvatarImageError("invalid"),
    );
    const user = userEvent.setup();
    renderProfile();
    const panel = await cuentaPanel();

    const input = panel.getByLabelText("Elegir imagen");
    const file = new File(["x"], "rota.png", { type: "image/png" });
    await user.upload(input, file);

    expect(await panel.findByRole("alert")).toHaveTextContent(
      "El archivo no es una imagen válida.",
    );
    expect(setAccountAvatar).not.toHaveBeenCalled();
  });

  it("removes the avatar and restores the generic icon", async () => {
    (getAccountAvatar as Mock).mockResolvedValue({
      avatar: "data:image/webp;base64,SEED",
    });
    const user = userEvent.setup();
    renderProfile();
    const panel = await cuentaPanel();
    await panel.findByTestId("cuenta-avatar-image");

    await user.click(panel.getByRole("button", { name: "Quitar" }));

    await waitFor(() => expect(removeAccountAvatar).toHaveBeenCalled());
    await waitFor(() =>
      expect(panel.queryByTestId("cuenta-avatar-image")).not.toBeInTheDocument(),
    );
    expect(
      panel.queryByRole("button", { name: "Quitar" }),
    ).not.toBeInTheDocument();
  });
});
