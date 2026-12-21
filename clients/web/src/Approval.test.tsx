import type { PendingApproval } from "@enzo/chat";
import { cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { ApprovalCard, editedAsk, emailDraft, siteName } from "./Approval.tsx";

afterEach(cleanup);

const email = (tool: string, args: Record<string, unknown>): PendingApproval => ({
  id: "a1",
  tool,
  arguments: args,
  summary: "Gmail: send an email to sam@example.com (“Friday”)",
  detail: "Sends now from your Gmail. An email cannot be taken back.\nTo: sam@example.com",
  privacy: [],
  session: null,
  alwaysAsks: "sends something",
});

const send = email("gmail_send_message", {
  to: ["sam@example.com"],
  subject: "Friday",
  body: "See you at 3.\u200b",
});

describe("an email waiting for a yes", () => {
  it("reads only email tools with a body", () => {
    expect(emailDraft(send)?.kind).toBe("send");
    expect(emailDraft(email("gmail_reply", { messageId: "m", body: "Yes" }))).toMatchObject({
      kind: "reply",
      subject: null,
    });
    expect(emailDraft(email("gmail_forward", { forwardText: "fyi" }))).toBeNull();
    expect(emailDraft(email("shell", { body: "x" }))).toBeNull();
  });

  it("shows the email exactly, hidden characters marked, with Send, Edit and Don't send", () => {
    const onDecide = vi.fn();
    render(<ApprovalCard approval={send} onDecide={onDecide} onEdit={() => {}} />);
    expect(screen.getByRole("heading").textContent).toBe("Send this email?");
    const mail = screen.getByRole("article", { name: "The email" });
    expect(mail.textContent).toContain("sam@example.com");
    expect(mail.textContent).toContain("Friday");
    expect(mail.textContent).toContain("See you at 3.");
    expect(mail.textContent).not.toContain("\u200b");
    expect(
      screen.getByText("Sends now from your Gmail. An email cannot be taken back."),
    ).toBeTruthy();
    expect(screen.queryByRole("button", { name: "Allow for this session" })).toBeNull();
    fireEvent.click(screen.getByRole("button", { name: "Send" }));
    expect(onDecide).toHaveBeenLastCalledWith(true);
    fireEvent.click(screen.getByRole("button", { name: "Don't send" }));
    expect(onDecide).toHaveBeenLastCalledWith(false);
  });

  it("an edit asks Enzo for a new card in the user's words and never approves this one", () => {
    const onDecide = vi.fn();
    const onEdit = vi.fn();
    render(<ApprovalCard approval={send} onDecide={onDecide} onEdit={onEdit} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.change(screen.getByLabelText("Cc"), { target: { value: "jo@example.com; " } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "See you at 4." } });
    fireEvent.click(screen.getByRole("button", { name: "Ask Enzo to change it" }));
    expect(onEdit).toHaveBeenCalledWith(
      "Don't send that email. Send this one instead:\nTo: sam@example.com\nCc: jo@example.com\nSubject: Friday\n\nSee you at 4.",
    );
    expect(onDecide).not.toHaveBeenCalled();
  });

  it("Cancel leaves the card as it was", () => {
    render(<ApprovalCard approval={send} onDecide={() => {}} onEdit={() => {}} />);
    fireEvent.click(screen.getByRole("button", { name: "Edit" }));
    fireEvent.click(screen.getByRole("button", { name: "Cancel" }));
    expect(screen.getByRole("button", { name: "Send" })).toBeTruthy();
  });

  it("a reply keeps its thread's subject and a draft says save", () => {
    const reply = emailDraft(email("gmail_reply", { messageId: "m", to: ["a@b.c"], body: "Yes" }));
    expect(reply && editedAsk(reply)).toBe(
      "Don't send that reply. Reply with this instead:\nTo: a@b.c\n\nYes",
    );
    render(
      <ApprovalCard
        approval={email("gmail_create_draft", { to: ["a@b.c"], subject: "", body: "x" })}
        onDecide={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Save draft" })).toBeTruthy();
    expect(screen.getByText("(no subject)")).toBeTruthy();
    // No edit handler: no Edit button.
    expect(screen.queryByRole("button", { name: "Edit" })).toBeNull();
  });

  it("any other action keeps the plain card", () => {
    render(
      <ApprovalCard
        approval={{ ...send, tool: "shell", arguments: { command: "ls" }, session: "ls" }}
        onDecide={() => {}}
      />,
    );
    expect(screen.getByRole("button", { name: "Allow" })).toBeTruthy();
  });
});

describe("a one-time sign-in card (reference-app gap 2)", () => {
  const card: PendingApproval = {
    id: "a7",
    tool: "browser_ask_sign_in",
    arguments: { site: "https://www.example.com", seen: "e4" },
    summary: "Sign in to example.com",
    detail: null,
    privacy: [],
    session: null,
    alwaysAsks: "signs in",
    login: { site: "https://www.example.com", usernameHint: "atie@example.com" },
  };

  it("names the site, fills in the username hint and waits for a password", () => {
    render(<ApprovalCard approval={card} onDecide={() => {}} />);
    expect(screen.getByRole("heading").textContent).toBe("Sign in to example.com");
    expect((screen.getByLabelText("Username or email") as HTMLInputElement).value).toBe(
      "atie@example.com",
    );
    const password = screen.getByLabelText("Password") as HTMLInputElement;
    expect(password.type).toBe("password");
    expect((screen.getByRole("button", { name: "Sign in" }) as HTMLButtonElement).disabled).toBe(
      true,
    );
    // No "for this session": each sign-in asks.
    expect(screen.queryByRole("button", { name: "Allow for this session" })).toBeNull();
  });

  it("sends what was typed with the yes, then clears the password", () => {
    const onDecide = vi.fn();
    render(<ApprovalCard approval={card} onDecide={onDecide} />);
    const password = screen.getByLabelText("Password") as HTMLInputElement;
    fireEvent.change(password, { target: { value: "hunter2" } });
    fireEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(onDecide).toHaveBeenCalledWith(true, false, {
      username: "atie@example.com",
      password: "hunter2",
    });
    expect(password.value).toBe("");
  });

  it("Deny says no without sending anything typed", () => {
    const onDecide = vi.fn();
    render(<ApprovalCard approval={card} onDecide={onDecide} />);
    fireEvent.change(screen.getByLabelText("Password"), { target: { value: "hunter2" } });
    fireEvent.click(screen.getByRole("button", { name: "Deny" }));
    expect(onDecide).toHaveBeenCalledWith(false);
  });

  it("reads the site as people do", () => {
    expect(siteName("https://www.example.com")).toBe("example.com");
    expect(siteName("https://app.example.com:8443")).toBe("app.example.com:8443");
    expect(siteName(null)).toBe("this site");
  });
});
