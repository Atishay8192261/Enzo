# ADR 0045 — Images and videos, with limits and provenance

- **Status:** Accepted (2026-12-01).
- **Spec:** §7.2.2 Media ("Generate image, generate video — with limits and provenance"), §11.2
  (media stored with provenance), §1.3.5 (cost accounting: unknown is never 0), §12.3 (approval),
  §12.5 (what goes out is checked). CLAUDE.md decisions 2026-11-17 (bring your own account).
  Builds on ADR 0033 (image store), 0038 (files go with the reply), 0040 (toolboxes).

## What the providers offer (checked 2026-11-30)

- **OpenAI images** (`openai` 3.53.0 installed; developers.openai.com image-generation guide and
  pricing): `POST /v1/images/generations`. `gpt-image-2` has published per-image prices by quality
  and size (low/medium/high × 1024², 1024×1536, 1536×1024: $0.006–$0.211) and token rates (text
  in $5, image in $8, image out $30 per 1M). GPT-Image-2.6 Sunburst/Flare are newer but priced per
  token only (no per-image table), so the card could not state a cost before: `gpt-image-2` is the
  default; a user can point brains.toml at another. Refusals: 400 `moderation_blocked` with
  `moderation_details.moderation_stage` (input/output).
- **OpenAI video:** Sora 2 and the Videos API were **shut down on 2026-09-24** with no
  replacement (the guide and the model page say so). Configured as `available = false` with that
  note; never called.
- **xAI images** (docs.grok.com, the `docs.x.ai` redirect): `POST /v1/images/generations`
  (OpenAI-compatible, `aspect_ratio`, `response_format=b64_json`); `grok-imagine-image-2.0` is
  $0.04 an image; the reply carries the exact cost in `usage.cost_in_usd_ticks` (1e10 per dollar).
- **xAI video:** `POST /v1/videos/generations` → `request_id`; `GET /v1/videos/{id}` is `pending`,
  `done` (`video.url` temporary, `respect_moderation`, `usage.cost_in_usd_ticks`) or `failed`.
  `grok-imagine-video-1.5-lite` at $0.020 a second (xAI's pick for simple videos).
- Sign in with ChatGPT is not checked to cover images: a plan sign-in alone is told to add an API
  key ("not covered yet"). Kimi and Claude have no image or video generation API.

## Decision

1. **Makers in brains.toml** (`[media.models.*]`: kind, api, provider, model, base_url, key env,
   `available`, `note`, sourced `pricing`). Keys come only from the user's connected accounts.
   Calls go through the official `openai` SDK (`max_retries=0`: one request, one charge; xAI video
   through the same client's `post`/`get`); the finished video is downloaded without the key.
2. **Tools** (toolbox `media`): `generate_image` (prompt, `save_as` .png/.jpg, shape, quality,
   optional account, `real_people`, `realistic`), `generate_video` (1–15 s, .mp4),
   `media_spending`, `set_media_limit`.
3. **The cost first.** `prepare` plans the call: picks the maker (recommended first, connected
   only), states the cost from the published price, and pins the maker into the arguments. The
   card: "Make a medium-quality square image with your OpenAI account (gpt-image-2), saved as …:
   “…”. About $0.053, charged to your OpenAI account. Today so far: $0.00 of the $2.00 daily
   limit." A request that would be refused (no account, over the limit, a real person's realistic
   likeness, a bad or taken file name) is not asked about; its maker is cleared, and **the
   handler refuses any call without a pinned maker**, so nothing is ever made without that yes,
   even if things change between the check and the run.
4. **Daily limit:** $2.00 by default (`[media] daily_usd`), set by the user with `/media limit
   <dollars>|off`, `PUT /media/limit`, or by asking Enzo (`set_media_limit`: lowering runs at
   once, raising or removing asks). Today = the user's own day. Spent = real costs, else the
   card's estimate; concurrent requests reserve their estimate under a lock.
5. **Ledger** (`media_generations`, migration 0019, plus the one-row `media_limits`): prompt, the
   provider's revised prompt, maker, provider, model, chat, run, time, latency, outcome
   (made/blocked/failed), estimate, real cost (from usage tokens × published rates, or xAI's
   ticks; unknown → NULL), path, image id, seconds, error.
6. **Provenance:** the image is saved into the Enzo folder from its first write, **as the provider
   sent it** when the type matches (keeping any content credentials); it is also kept in the image
   store (source `generated`, prompt, model, chat, brain), so it can go in a Word/PDF document
   (ADR 0044) or be looked at again. A video's provenance is its ledger row. Both are delivered
   with the reply.
7. **What is never made:** a realistic picture or video of a real, identifiable person (the brain
   must name who it shows; checked in code). A drawn style is allowed and the card says who it
   shows. The provider's safety refusals are reported as such, recorded as `blocked`, never retried
   or reworded. The prompt goes through the outbound check (ADR 0029) like any text sent out.
8. **Apps:** web shows pictures and videos inline above their save button (fetched with the
   token); the terminal shows the file line (ADR 0038) and `/media` (today, limit, recent,
   which accounts can make what). Web: "Images and videos" under Accounts shows today's spend
   against the limit; lowering it is done at once, raising it or turning it off asks first.

## Not done

- Image editing (reference images), GIF/SVG output, GPT-Image-2.6 (no per-image price).
- Video with OpenAI (no API exists now). Live calls to OpenAI and xAI: unverified here (hosts
  blocked in the build sandbox); checked against a mock that speaks their documented shapes.
