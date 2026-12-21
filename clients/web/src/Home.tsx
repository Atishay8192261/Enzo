/** The brief under its headline: the gateway's text starts with the headline (the chat shows it
 * whole), and its hints name terminal commands, which mean nothing in a browser. */
export function briefBody(brief: { headline: string; text: string }): string {
  const body = brief.text.startsWith(brief.headline)
    ? brief.text.slice(brief.headline.length).trimStart()
    : brief.text;
  // Only the gateway's own hint lines (enzo.hooks.sources): an email subject or a reminder that
  // happens to say "/login google" is the user's text and stays as it is.
  return body
    .replace(
      // "- Calendar: Google Calendar is not connected (…): /login google" says the service twice
      // and the hedge once more than a card needs: "- Calendar: connect Google in Settings".
      /^- ([^:\n]+): [^:\n]+ is not connected \(or this access was not granted\): \/login (google|github)$/gm,
      (_m, part: string, service: string) => `- ${part}: ${connectIn(service)}`,
    )
    .replace(
      /(is not connected \(or this access was not granted\)): \/login (google|github)\b/g,
      (_m, said: string, service: string) => `${said}: ${connectIn(service)}`,
    );
}

const connectIn = (service: string) =>
  `connect ${service === "google" ? "Google" : "GitHub"} in Settings`;
