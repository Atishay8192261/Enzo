import { cleanup, fireEvent, render, screen, within } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { clientProblem, GoogleSetup, QUICK_SETUP, SCOPES } from "./GoogleSetup.tsx";

const ID = "123-abc.apps.googleusercontent.com";
const SECRET = "GOCSPX-abcdefghijklmnopqrstuv";

describe("clientProblem", () => {
  it("takes a client ID and secret in either box", () => {
    expect(clientProblem(ID, SECRET)).toBeNull();
    expect(clientProblem(SECRET, ID)).toBeNull();
    expect(clientProblem(` "${ID}" `, ` ${SECRET}\n`)).toBeNull();
  });

  it("says plainly what is wrong, without repeating the secret", () => {
    const cases: [string, string, RegExp][] = [
      ["", "", /Paste the client ID/],
      ["", SECRET, /client ID doesn't look right/],
      [ID, "", /Add the client secret/],
      [ID, ID, /Both boxes hold a client ID/],
      [ID, "GOCSPX-x", /client secret doesn't look right/],
      [`b@d${".apps.googleusercontent.com"}`, SECRET, /client ID doesn't look right/],
    ];
    for (const [id, secret, says] of cases) {
      const problem = clientProblem(id, secret) ?? "";
      expect(problem).toMatch(says);
      expect(problem).not.toContain(SECRET);
    }
  });
});

describe("GoogleSetup", () => {
  afterEach(cleanup);
  const connect = () =>
    within(screen.getByRole("form", { name: "Your Google client" })).getByRole("button", {
      name: "Connect",
    });

  it("links Google's quick setup, says no redirect URL is needed, and copies the scopes", async () => {
    const writeText = vi.fn(async () => {});
    Object.defineProperty(navigator, "clipboard", { value: { writeText }, configurable: true });
    render(<GoogleSetup disabled={false} onSubmit={vi.fn(async () => {})} />);
    expect(screen.getByRole("link", { name: "Open Google's quick setup" })).toHaveProperty(
      "href",
      QUICK_SETUP,
    );
    expect(screen.getAllByText(/No redirect URL is needed/).length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("button", { name: "Copy the scopes" }));
    expect(writeText).toHaveBeenCalledWith(SCOPES.join(","));
    expect(await screen.findByText("Copied")).toBeTruthy();
  });

  it("sends the ID and secret on one line and clears both boxes", () => {
    const onSubmit = vi.fn(async () => {});
    render(<GoogleSetup disabled={false} onSubmit={onSubmit} />);
    const id = screen.getByLabelText("Client ID") as HTMLInputElement;
    const secret = screen.getByLabelText("Client secret") as HTMLInputElement;
    expect(secret.type).toBe("password");
    fireEvent.change(id, { target: { value: ID } });
    fireEvent.change(secret, { target: { value: SECRET } });
    fireEvent.click(connect());
    expect(onSubmit).toHaveBeenCalledWith(`${ID} ${SECRET}`);
    expect(id.value).toBe("");
    expect(secret.value).toBe("");
  });

  it("stops a wrong value before it is sent and keeps what was typed", () => {
    const onSubmit = vi.fn(async () => {});
    render(<GoogleSetup disabled={false} onSubmit={onSubmit} />);
    fireEvent.change(screen.getByLabelText("Client ID"), { target: { value: "my-project" } });
    fireEvent.change(screen.getByLabelText("Client secret"), { target: { value: SECRET } });
    fireEvent.click(connect());
    expect(onSubmit).not.toHaveBeenCalled();
    const alert = screen.getByRole("alert").textContent ?? "";
    expect(alert).toContain("client ID doesn't look right");
    expect(alert).not.toContain(SECRET);
  });
});
