import type { Persona, PersonaPreset } from "@enzo/sdk";

/** The presets the gateway offers (ADR 0081), for fakes. */
export const PERSONA_PRESETS: PersonaPreset[] = [
  {
    id: "friend",
    label: "Friend",
    blurb: "Warm and direct, a little funny, honest when you're wrong.",
  },
  { id: "aide", label: "Aide", blurb: "Calm and polished, like a chief of staff." },
  {
    id: "playful",
    label: "Playful",
    blurb: "More wit and personality; the answer still comes first.",
  },
  { id: "plain", label: "Plain", blurb: "No character: only Enzo's answering rules." },
  { id: "own", label: "Your own", blurb: "Your own words, in persona.md." },
];

/** A persona as the gateway shows it. */
export function personaOf(name = "Enzo", preset = "friend", text = ""): Persona {
  return {
    name,
    preset,
    problem: null,
    presets: PERSONA_PRESETS,
    words: {
      text,
      seen: text ? "w1" : null,
      problem: null,
      location: "~/.config/enzo/persona.md",
      limit: 2000,
    },
    name_limit: 24,
  };
}
