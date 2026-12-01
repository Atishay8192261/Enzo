import type { GatewayClient, TelegramStatus } from "@enzo/sdk";

/** What the Telegram screens need from the gateway (ADR 0046). */
export type TelegramClient = Pick<
  GatewayClient,
  "telegram" | "pairTelegram" | "unpairTelegram" | "telegramDeliver"
>;

/** The pairing code the bot shows: six digits. */
export const PAIR_CODE = /^\d{6}$/;

/** Where Telegram stands, in plain lines, with the next step when there is one. */
export function describeTelegram(s: TelegramStatus): string {
  if (!s.connected) {
    return [
      "Telegram: not set up.",
      "1. In Telegram, message @BotFather, send /newbot and copy the token it gives you.",
      "2. Here: /login telegram, then paste the token at the hidden prompt.",
    ].join("\n");
  }
  const bot = s.bot ?? "your bot";
  if (s.problem) return `Telegram (${bot}): ${s.problem}`;
  if (s.state === "connecting") return `Telegram (${bot}): connecting…`;
  if (!s.paired) {
    const asked = s.waiting.length > 0 ? `\nAsked for a code: ${s.waiting.join(", ")}.` : "";
    return (
      `Telegram (${bot}): connected, not paired yet.\n` +
      `Open ${bot} in Telegram and send /start. It shows a code: type /telegram pair <code> here.` +
      asked
    );
  }
  const deliver = s.deliver
    ? "Reminders and reports go there too (/telegram deliver off to stop)."
    : "Reminders and reports stay here (/telegram deliver on to send them there too).";
  return `Telegram (${bot}): paired with ${s.owner ?? "your account"}. Only that account can talk to Enzo.\n${deliver}`;
}

/** The user's time zone, for replies to Telegram messages (Telegram does not say it). */
export function localZone(): string | undefined {
  try {
    return Intl.DateTimeFormat().resolvedOptions().timeZone;
  } catch {
    return undefined;
  }
}
