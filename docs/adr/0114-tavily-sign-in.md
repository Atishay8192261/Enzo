# ADR 0114 — Sign in with Tavily, for more web searches

- **Status:** Accepted (2026-12-23). Not tested against Tavily itself yet.
- **Spec:** §7.2.2, §8.2, §8.3, §12.4. Builds on ADR 0011 (web search), 0098 (signing in to MCP servers).

## Context

Every connector that offers a sign-in must connect in one click. Web search works with no Tavily account, but those
searches run out fast, and raising the limit meant copying a key. Tavily offers a sign-in, but only on its MCP server
(`https://mcp.tavily.com/mcp`). Its documents do not say that the token works on the plain search API.

## Decision

1. **"Continue with Tavily" / `/login tavily` signs in** with the code every MCP server uses (ADR 0098): Enzo registers
   itself, the user signs in on Tavily's page, and the tokens are kept in the vault as the Tavily account.
2. **A signed-in Enzo searches through Tavily's `tavily_search` tool.** The brain still sees one tool, `web_search`,
   with the same private-detail check before a search leaves the computer. Tavily's other tools are never offered.
3. **The answer is read in every form it may come in:** data, JSON text, or the text form of Tavily's published server.
   If it can be read in none of them, Enzo searches without the account, so a change at Tavily never breaks search.
4. **An ended sign-in says "sign in again with /login tavily"**, and a used-up plan says so. Neither is worked around.
   Tavily's own error words are not passed on, because a tool's error is not fenced as outside text.
5. **No account and a pasted key both stay** (`/login tavily key`). Connecting one way replaces the other.

## Alternatives

- **Tavily as a connector among the popular ones:** no new code, but the brain would have two search tools, and the
  second would skip what `web_search` does (citations, the private-detail check's wording, limits).
- **The sign-in's token on the search API:** simpler, but nothing says Tavily allows it.

## Consequences

- Signing out forgets the tokens here. Tavily documents no way to end the access from Enzo, so Enzo says how: the key
  `mcp_auth_default` in the Tavily account, which every app signed in to Tavily shares.
- The "finance" topic becomes "general" when signed in: Tavily's tool does not have it.
