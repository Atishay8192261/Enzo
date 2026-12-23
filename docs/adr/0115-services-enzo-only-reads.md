# ADR 0115 — Services Enzo only reads: Stripe and Hugging Face

- **Status:** Accepted (2026-12-23), from a security review. Todoist's and
  Stripe's buttons show since the check script passed for them (one run, 2026-12-22). Hugging Face's stays hidden.
- **Spec:** §8.2, §12.3, §12.5. Builds on ADR 0062 (user connectors) and 0098 (signing in to MCP servers).

## Context

Todoist, Stripe and Hugging Face let an app register itself, so they can be one-click like Notion and Linear. Two of them
offer more than Enzo should hold after one click. Stripe has one tool for every change, refunds included, and tools that
send money. Hugging Face runs Jobs and Sandboxes that are billed by the minute, writes repositories, and runs Spaces, which
are other people's code. A card before each change is not enough here: one wrong yes moves or costs money.

## Decision

1. **An allow list, in the gateway** (`connectors/limits.py`), for each service. Only its reading tools are on it. Anything
   else is blocked, including a tool the service adds later.
2. **Blocked means it can't be called**, not only that it isn't listed. The connector checks the list right before it sends
   any call, so a call by name is refused with nothing sent. A yes on a card doesn't change that. This now holds for every
   connector with an allow list: Google, GitHub, Maps and Tavily too.
3. **The list goes by the server's address**, not by the button, the connector's name, or how the user connected. A pasted
   key gets the same list as a sign-in, and so does a connector saved before this. (In the security review's test, one yes
   let `send_money` run with a pasted key.)
4. **A program on the user's own computer gets no list.** A command such as `mcp-remote` or Stripe's local package has no
   address Enzo can check. Every change it makes still asks on a card (ADR 0062), and the guide says so.
5. **Todoist is a normal connector.** Anything its server doesn't mark as only reading asks on a card.
6. **A stopped sign-in shows "Sign in again"** in the web app, one click. Stripe ends every sign-in after 14 days.

## Alternatives

- **A block list of the dangerous tools:** a new one would be open until someone noticed.
- **Trusting the server's read-only marks:** they are the server's word, and some reading tools may lack them.

## Consequences

- When a service renames a reading tool, Enzo loses it until the list is updated. That is the safe side.
- Someone who used Stripe's writing tools here with a pasted key loses them.
- Hugging Face's list holds only names from its documents and source. Its button stays hidden until one real sign-in has
  recorded its tools and their read-only marks. `hf_fs`, its main tool, is left out until then.
- Not tested: the real services, and which of these tools they mark as only reading. One that isn't marked asks on a card.
