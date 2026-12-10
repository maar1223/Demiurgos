import { describe, expect, it, vi, afterEach } from "vitest";
import { act, render, screen } from "@testing-library/react";

import { useBackendHealth } from "@/hooks/useBackendHealth";
import { BackendOfflineOverlay } from "@/components/organisms/BackendOfflineOverlay";
import { LocaleProvider } from "@/i18n/LocaleProvider";

/**
 * The reported failure: the machine suspends, the API dies, the tab keeps
 * showing cached data and looks healthy. These tests pin the monitor that
 * turns that silence into a blocking, honest state.
 */

function stubFetch(sequence: Array<"ok" | "fail">) {
  let index = 0;
  return vi.fn(async () => {
    const step = sequence[Math.min(index, sequence.length - 1)];
    index += 1;
    if (step === "fail") throw new Error("network");
    return { ok: true } as Response;
  });
}

function HookProbe({ onState }: { onState: (online: boolean) => void }) {
  const { online } = useBackendHealth();
  onState(online);
  return null;
}

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("useBackendHealth", () => {
  it("stays online through one failed probe", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stubFetch(["fail", "ok"]));
    const seen: boolean[] = [];
    render(<HookProbe onState={(online) => seen.push(online)} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(11_000);
    });
    expect(seen.every(Boolean)).toBe(true);
  });

  it("goes offline after two consecutive failures", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stubFetch(["fail", "fail", "fail"]));
    const seen: boolean[] = [];
    render(<HookProbe onState={(online) => seen.push(online)} />);

    await act(async () => {
      await vi.advanceTimersByTimeAsync(16_000);
    });
    expect(seen[seen.length - 1]).toBe(false);
  });
});

describe("BackendOfflineOverlay", () => {
  it("blocks the screen when the backend stops answering", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stubFetch(["fail", "fail", "fail"]));
    render(
      <LocaleProvider>
        <BackendOfflineOverlay />
      </LocaleProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(16_000);
    });

    expect(screen.getByRole("alertdialog")).toBeInTheDocument();
    expect(
      screen.getByText(/servidor no responde|server is not responding/i),
    ).toBeInTheDocument();
  });

  it("renders nothing while the backend answers", async () => {
    vi.useFakeTimers();
    vi.stubGlobal("fetch", stubFetch(["ok"]));
    render(
      <LocaleProvider>
        <BackendOfflineOverlay />
      </LocaleProvider>,
    );

    await act(async () => {
      await vi.advanceTimersByTimeAsync(11_000);
    });
    expect(screen.queryByRole("alertdialog")).not.toBeInTheDocument();
  });
});
