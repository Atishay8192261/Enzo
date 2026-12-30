# ADR 0007 — Memory rides in the new user message, after the history

- **Status:** Accepted (decided by Atishay Jain, 2026-11-17)
- **Supersedes:** ADR 0004 decision 5 and its trade-off note

## Context

Spec §3 step 3 lists the prompt layers as system, developer, retrieved memory, history, user
message. Retrieved memory changes almost every message. Providers cache prompts by prefix, so
memory placed before the history invalidated the cached history on every turn. Example: a
50-message chat of ~40K tokens on Claude Sonnet 5.5 re-paid ~$0.08 per message instead of ~$0.005.

Newer models also check that the conversation was not edited before their reasoning blocks
(Claude's preserved thinking, OpenAI's prefix rule), so any fix must keep the history append-only.

## Decision

Retrieved memory is an extra text part of the new user message (after the user's words and the
delivery context). It is persisted with that message, so the stored conversation is exactly what
was sent: every turn's prompt extends the previous one, byte for byte.

## Consequences

- Prompt caches cover the whole history; replies are cheaper and start faster.
- Works on every provider: no special mid-conversation system messages.
- Old memory snippets stay in old turns (as they were at the time); the newest sits next to the
  newest message. Clients show only the user's words (`toItems` already hides extra parts).
- A deliberate, recorded departure from the order spec §3 lists. The information sent is the same.

## Forgetting a memory (security review, 2026-12-23)

"Old memory snippets stay in old turns" held for forgotten memories too: a deleted memory's words
stayed in every chat it was recalled into, and the model read them again on that chat's next
turn. Now forgetting a memory (and every version before it) takes its lines out of those saved
messages in the same transaction (`enzo.store.recalled.take_out_recalled`). This is the one path
for `/forget`, the web's Delete, the brain's `forget` and a line removed from Memory.md by hand.

- Only parts after the user's own words that start with the memory heading change; what the user
  typed is never touched, even when it says the same words.
- Editing an old message breaks append-only for that chat once: its next turn misses the prompt
  cache. Enzo's replies after the edited message lose their saved provider-native parts (Claude's
  thinking, OpenAI's reasoning items), since a provider may refuse or drop thinking that follows
  an edited history; their words and tool calls stay, and both adapters build the history from
  those.
- The other choice, not saving recall with the message, would change every turn's history (a
  cache miss and the same thinking problem on every turn) and leave old chats as they were.
- The memory tools' results (`remember`, `search_memory`, `forget`), `remember`'s arguments, the
  step ledger's label and the approval card lose the words too: they become `[forgotten]`, and
  every call keeps its result. `forget`'s own result never says the words.
- A step that kept a memory and lost its answer (Enzo was cut off, or it was too slow, ADR 0116)
  has a result that names no memory. Such a failed step is matched by its own words, so they go
  from its arguments, label and card too, and from Enzo's note that it was cut off. For a person,
  the step has to be about them and hold a deleted detail: a name alone can be someone else's.
- A turn that runs while a memory is deleted saves after the delete: after each save, Enzo checks
  under the memory lock (held only for that check, never during a model call) whether that save
  names a memory that is gone, and takes it out. Two deletes at once take turns (an advisory
  lock) and lock rows in id order.
- A reply that was only thinking gets "(This reply had no words.)", since an empty reply is
  refused.
- Enzo's own words stay: its replies, its summaries of long chats and chat search can still say
  what a deleted memory said. The delete question and the privacy notes say so.
- Measured: one forget over 50,000 saved messages takes 1.1 s (2.9 s when the memory was
  recalled into every chat).
- The same holds for people (ADR 0036): forgetting a person takes their record out of saved
  messages, with the ties other people's records showed to them; forgetting one fact takes its
  line (only the mark Enzo writes after it counts, so a fact whose words hold "(#12; …" is not
  fact 12). The people tools' results, `note_person`'s arguments, the step label and the card
  lose the words too, and a person or fact forgotten during a turn leaves that turn's save, the
  same way as memories. Goals and tracked items can only be closed, not deleted, so their lines
  stay. An other
  name forgotten on its own stays in old messages' "(also …)" for now. Excerpts of a chat
  deleted forever, recalled into another chat, belong with Delete forever (ADR 0018).
