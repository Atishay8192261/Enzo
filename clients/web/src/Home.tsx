/**
 * The brief under its headline: the gateway's text starts with the headline (the chat shows it
 * whole). A part left out for want of a sign-in names a terminal command, which means nothing in a
 * browser: here it is the part's name, and the account to connect, once, for a button to offer.
 */
export function briefBody(brief: { headline: string; text: string }): {
  text: string;
  connect: ("google" | "github")[];
} {
  const body = brief.text.startsWith(brief.headline)
    ? brief.text.slice(brief.headline.length).trimStart()
    : brief.text;
  const connect = new Set<"google" | "github">();
  // Only the gateway's own hint lines (enzo.hooks.sources): an email subject or a reminder that
  // happens to say "/login google" is the user's text and stays as it is.
  const text = body.replace(
    /^- ([^:\n]+): [^:\n]+ is not connected \(or this access was not granted\): \/login (google|github)$/gm,
    (_m, part: string, service: "google" | "github") => {
      connect.add(service);
      return `- ${part}`;
    },
  );
  return { text, connect: [...connect] };
}
