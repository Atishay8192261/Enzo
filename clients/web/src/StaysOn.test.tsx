import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, expect, it, vi } from "vitest";
import { StaysOn } from "./StaysOn.tsx";

afterEach(cleanup);

it("is one switch that says what off means", async () => {
  const client = {
    staysOn: vi.fn(async () => true),
    setStaysOn: vi.fn(async (on: boolean) => on),
  };
  render(<StaysOn client={client} />);
  const box = await screen.findByRole("checkbox", { name: "Keep Enzo on in the background" });
  expect(box).toHaveProperty("checked", true);
  fireEvent.click(box);
  await screen.findByText("Enzo runs only while it is open. Reminders wait until then.");
  expect(client.setStaysOn).toHaveBeenCalledWith(false);
});

it("stays on, and says why, when it could not be switched", async () => {
  const client = {
    staysOn: vi.fn(async () => true),
    setStaysOn: vi.fn().mockRejectedValue(new Error("no answer")),
  };
  render(<StaysOn client={client} />);
  fireEvent.click(await screen.findByRole("checkbox"));
  expect((await screen.findByRole("alert")).textContent).toContain("no answer");
  expect(screen.getByRole("checkbox")).toHaveProperty("checked", true);
});

it("shows nothing where there is nothing to switch", async () => {
  const client = { staysOn: vi.fn(async () => null), setStaysOn: vi.fn() };
  const { container } = render(<StaysOn client={client} />);
  await vi.waitFor(() => expect(client.staysOn).toHaveBeenCalled());
  expect(container.innerHTML).toBe("");
});
