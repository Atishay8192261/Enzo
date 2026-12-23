import type { UpdateStatus } from "@enzo/sdk";
import { GatewayError } from "@enzo/sdk";
import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { type Handoff, takeHandoff, UpdateCard, type UpdateClient, useUpdate } from "./Update.tsx";

afterEach(cleanup);
beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
});

const OUT: UpdateStatus = {
  current: "0.2.3",
  latest: "0.3.0",
  available: true,
  can_update: true,
  how: null,
  notes: "https://github.com/Atishay8192261/Enzo/releases/tag/v0.3.0",
};

function fake(found: UpdateStatus, more: Partial<UpdateClient> = {}): UpdateClient {
  return {
    update: vi.fn(async () => found),
    applyUpdate: vi.fn(async (version: string) => ({ version, restarting: true })),
    health: vi.fn(async () => ({ status: "ok" as const, version: "0.2.3", env: "production" })),
    ...more,
  };
}

/** The card as Settings draws it: the app's one update state, shown. */
function UpdateBanner({
  client,
  reload,
  leaving,
}: {
  client: UpdateClient;
  reload?: () => void;
  leaving?: () => Handoff;
}) {
  const update = useUpdate(client, { ...(reload && { reload }), ...(leaving && { leaving }) });
  return <UpdateCard update={update} />;
}

describe("the update card", () => {
  it("offers a newer Enzo, installs the version shown, then reloads once it is running", async () => {
    let version = "0.2.3";
    const client = fake(OUT, {
      health: vi.fn(async () => ({ status: "ok" as const, version, env: "production" })),
    });
    const reload = vi.fn();
    render(<UpdateBanner client={client} reload={reload} />);
    expect(await screen.findByText("Enzo 0.3.0 is out")).toBeTruthy();
    expect(screen.getByText(/you have 0\.2\.3/)).toBeTruthy();
    const notes = screen.getByRole("link", { name: "What's new" });
    expect(notes.getAttribute("href")).toBe(OUT.notes);
    expect(notes.getAttribute("target")).toBe("_blank");
    fireEvent.click(screen.getByRole("button", { name: "Update now" }));
    expect(client.applyUpdate).toHaveBeenCalledWith("0.3.0");
    expect(await screen.findByText("Enzo 0.3.0 is installed. Restarting…")).toBeTruthy();
    await waitFor(() => expect(client.health).toHaveBeenCalled(), { timeout: 3000 });
    expect(reload).not.toHaveBeenCalled(); // still the old gateway
    version = "0.3.0";
    await waitFor(() => expect(reload).toHaveBeenCalledOnce(), { timeout: 3000 });
  });

  it("keeps this tab's chat and unsent words for the page after the reload", async () => {
    let version = "0.2.3";
    const client = fake(OUT, {
      health: vi.fn(async () => ({ status: "ok" as const, version, env: "production" })),
    });
    let kept: unknown = "not read";
    const reload = vi.fn(() => {
      kept = sessionStorage.getItem("enzo.update.handoff");
    });
    let words = "half";
    render(
      <UpdateBanner
        client={client}
        reload={reload}
        leaving={() => ({ chat: "c1", text: words })}
      />,
    );
    fireEvent.click(await screen.findByRole("button", { name: "Update now" }));
    await screen.findByText("Enzo 0.3.0 is installed. Restarting…");
    words = "half a thought"; // typed while it restarts
    version = "0.3.0";
    await waitFor(() => expect(reload).toHaveBeenCalledOnce(), { timeout: 3000 });
    expect(JSON.parse(kept as string)).toEqual({ chat: "c1", text: "half a thought" });
    expect(takeHandoff()).toEqual({ chat: "c1", text: "half a thought" });
    expect(takeHandoff()).toBeNull();
    sessionStorage.setItem("enzo.update.handoff", "{not json");
    expect(takeHandoff()).toBeNull();
  });

  it("says nothing when this is the newest Enzo, or when the gateway can't tell", async () => {
    const same = fake({ ...OUT, latest: "0.2.3", available: false });
    const { container } = render(<UpdateBanner client={same} />);
    await waitFor(() => expect(same.update).toHaveBeenCalled());
    expect(container.innerHTML).toBe("");
    cleanup();
    const offline = fake(OUT, { update: vi.fn(async () => Promise.reject(new Error("offline"))) });
    const again = render(<UpdateBanner client={offline} />);
    await waitFor(() => expect(offline.update).toHaveBeenCalled());
    expect(again.container.innerHTML).toBe("");
  });

  it("Later hides this release, and a newer one shows again", async () => {
    render(<UpdateBanner client={fake(OUT)} />);
    fireEvent.click(await screen.findByRole("button", { name: "Later" }));
    expect(screen.queryByText("Enzo 0.3.0 is out")).toBeNull();
    cleanup();
    const reopened = fake(OUT);
    render(<UpdateBanner client={reopened} />);
    await waitFor(() => expect(reopened.update).toHaveBeenCalled());
    expect(screen.queryByText("Enzo 0.3.0 is out")).toBeNull();
    cleanup();
    render(<UpdateBanner client={fake({ ...OUT, latest: "0.3.1" })} />);
    expect(await screen.findByText("Enzo 0.3.1 is out")).toBeTruthy();
  });

  it("Later hides the card after a failed install too", async () => {
    const applyUpdate = vi.fn().mockRejectedValue(new Error("no network"));
    render(<UpdateBanner client={fake(OUT, { applyUpdate })} />);
    fireEvent.click(await screen.findByRole("button", { name: "Update now" }));
    await screen.findByRole("button", { name: "Try again" });
    fireEvent.click(screen.getByRole("button", { name: "Later" }));
    expect(screen.queryByText("Enzo 0.3.0 is out")).toBeNull();
  });

  it("where it can't install, it says how instead of offering a button", async () => {
    const how =
      "This is your always-on Enzo: on your computer, run `enzo update`, then `enzo deploy update`.";
    const client = fake({ ...OUT, can_update: false, how });
    render(<UpdateBanner client={client} />);
    expect(await screen.findByText(how)).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Update now" })).toBeNull();
    expect(screen.getByRole("button", { name: "Later" })).toBeTruthy();
  });

  it("a refused or failed install says why and offers to try again", async () => {
    const applyUpdate = vi
      .fn()
      .mockRejectedValueOnce(
        new GatewayError(
          "/update failed: HTTP 409: Enzo is busy with something: update once it is done",
        ),
      )
      .mockResolvedValueOnce({ version: "0.3.0", restarting: true });
    const client = fake(OUT, { applyUpdate });
    render(<UpdateBanner client={client} reload={vi.fn()} />);
    fireEvent.click(await screen.findByRole("button", { name: "Update now" }));
    expect((await screen.findByRole("alert")).textContent).toBe(
      "Enzo is busy with something: update once it is done",
    );
    fireEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Enzo 0.3.0 is installed. Restarting…")).toBeTruthy();
    expect(applyUpdate).toHaveBeenCalledTimes(2);
  });
});
