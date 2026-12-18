import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ProjectsPage } from "./Places.tsx";

afterEach(cleanup);

const noop = () => {};
const actions = {} as Parameters<typeof ProjectsPage>[0]["actions"];

function page(
  chats: Parameters<typeof ProjectsPage>[0]["chats"],
  reach: Parameters<typeof ProjectsPage>[0]["reach"] = "ok",
) {
  return render(
    <ProjectsPage
      chats={chats}
      here=""
      temporary={false}
      busy={false}
      more={false}
      capped={false}
      onMore={noop}
      onOpen={noop}
      onNew={noop}
      onTemporary={noop}
      actions={actions}
      search={async () => ({ results: [], by_meaning: false })}
      reach={reach}
    />,
  );
}

describe("Projects", () => {
  it("shows only the explainer and + before the first project, with no search box", () => {
    page([]);
    expect(screen.getByText(/are a space for longer work/)).toBeTruthy();
    expect(screen.getByRole("button", { name: "New chat" })).toBeTruthy();
    expect(screen.queryByRole("searchbox", { name: "Search chats" })).toBeNull();
  });

  it("doesn't say there are no projects before Enzo answers", () => {
    page([], "connecting");
    expect(screen.getByRole("status").textContent).toBe("Loading…");
    expect(screen.queryByText(/are a space for longer work/)).toBeNull();
    cleanup();
    page([], "offline");
    expect(screen.getByRole("alert").textContent).toMatch(/Can't reach Enzo right now/);
    expect(screen.queryByText(/are a space for longer work/)).toBeNull();
  });
});
