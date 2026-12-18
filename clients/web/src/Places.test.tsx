import { cleanup, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it } from "vitest";
import { ProjectsPage } from "./Places.tsx";

afterEach(cleanup);

const noop = () => {};
const actions = {} as Parameters<typeof ProjectsPage>[0]["actions"];

function page(chats: Parameters<typeof ProjectsPage>[0]["chats"]) {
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
});
