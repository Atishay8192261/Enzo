import { fireEvent, screen, within } from "@testing-library/react";

/** A place (Feed, Library, Accounts…) or chat action: in the rail on a wide window, or in the
 * drawer the ☰ button opens on a narrow one. */
export async function place(name: string | RegExp): Promise<HTMLElement> {
  const shown = screen.queryByRole("button", { name });
  if (shown) return shown;
  fireEvent.click(await screen.findByRole("button", { name: "Chats" }));
  const drawer = await screen.findByRole("navigation", { name: "Chats and places" });
  return within(drawer).findByRole("button", { name });
}
