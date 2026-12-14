# Fix stuck downloads with Claude — Design

Date: 2026-12-14 · Status: approved by Rich (approach 3, suggest-and-confirm)

## Intent
Up Next now shows **Stuck** when Sonarr/Radarr won't finish a download (live:
"Manual Import required", "No files found are eligible for import", sample-only
releases). Rich wants Claude to work out the fix, show it, and apply it only after
he (or his wife, same admin account) clicks **Apply**.

## Goals
- A **Fix** action on a *Stuck* movie/show (Up Next and item page).
- Claude investigates Sonarr/Radarr freely (read-only), then proposes concrete steps
  with a plain-English explanation.
- Nothing changes in Sonarr/Radarr until **Apply**; Apply runs exactly the shown steps.

## Non-goals / anti-goals
- No automatic changes, ever. No fixing items that weren't started from MediaShelf
  (the Fix action lives on MediaShelf's Stuck label only).
- Claude may **not** delete series/movies, delete files from the library, or change
  Sonarr/Radarr settings — not even with a click. It says so instead.
- Doesn't touch For You (AI_PROVIDER stays `ollama`); uses `ANTHROPIC_API_KEY` only.

## Approaches (Rich picked 3)
1. Claude chooses from a fixed menu of fixes. Safest, least flexible.
2. Rules decide, Claude only explains. Free, misses odd cases.
3. **Claude drives Sonarr/Radarr's APIs itself (chosen)** — reconciled with
   confirm-first: reads run live, writes are *proposed* and only run on Apply,
   and a hard allowlist bounds what can ever be proposed.

## How it works
- **Agent loop** (Anthropic tool use, `settings.CLAUDE_MODEL`, existing Anthropic
  client): context = the item, its stuck queue records and status messages.
  Tools:
  - `arr_get(service, path, params)` — GET only, path must start `/api/v3/`,
    response truncated to a size cap. Runs immediately.
  - `propose_step(service, method, path, params, body, summary)` — validated against
    the allowlist and appended to the plan; **not executed**.
  - Claude ends with an explanation (and may propose zero steps = "needs you").
  - Caps: ~15 tool turns, time limit, both report a clear message.
- **Write allowlist** (everything else rejected back to Claude as a tool error):
  - `POST /api/v3/command` with `name` in: ManualImport (importMode move/copy/auto),
    DownloadedEpisodesScan / DownloadedMoviesScan, EpisodeSearch, SeasonSearch,
    SeriesSearch, MoviesSearch, RefreshSeries, RefreshMovie.
  - `DELETE /api/v3/queue/{id}` (params `removeFromClient`, `blocklist`,
    `skipRedownload`, `changeCategory`) — removes the *download*, never library files.
  - `POST /api/v3/release` (grab a specific release from a search).
  - Explicitly never: any `/series`, `/movie`, `/episodefile`, `/moviefile` DELETE or
    PUT, `/config`, `/settings`, `deleteFiles` anywhere.
- **Jobs:** investigation runs in the background (it can take a minute), following
  `turntable_jobs.py`: start → poll. The proposal is stored server-side; Apply takes
  only the job id, so the browser can't alter the steps. Jobs live in memory with a TTL.
- **Apply:** runs steps in order, stops at the first failure, reports each result;
  then the item's status refreshes.
- **UI:** clicking *Stuck* opens a dialog: "Claude is looking into it…" → explanation,
  numbered steps in plain words, [Apply] [Cancel]; afterwards per-step results.
  Design-system dialog; no emoji.
- **Access:** admin only, same as downloads. Feature hidden unless Seerr/arr config
  and `ANTHROPIC_API_KEY` are set.
- **Cost:** usually a few cents per investigation; a long one (15 turns of large reads) can reach roughly $0.50–$2. Logged with token counts and shown in the dialog.

## Left to the builder
Exact prompt, size caps, endpoint shapes, test coverage, dialog layout.

## Addendum: Claude Code behind the button (approved by Rich, 2026-12-14)

Rich fixes things with Claude Code today, so the Fix button runs Claude Code on his
subscription instead of the API.

- **Host helper** (outside Docker, runs as Rich, systemd user service): accepts
  `POST /run` only from MediaShelf's Docker network with a shared secret
  (`FIX_RUNNER_SECRET`), runs `claude -p` in an empty temp dir with no built-in tools,
  none of Rich's settings/plugins/MCP servers/hooks, no session persistence, JSON
  output; returns the final note. It holds the Claude login; it never sees arr keys.
- **Tools stay in MediaShelf**: an MCP endpoint inside the API serves `arr_get` and
  `propose_step` to that one run, authorised by a per-job token. All policy/guard rules
  are unchanged; steps are still stored server-side and only run on Apply.
- **Switch:** `FIX_PROVIDER=claude_code|api` (default `claude_code`), `FIX_RUNNER_URL`,
  `FIX_RUNNER_SECRET`. The API path stays.
- **Errors:** runner unreachable → "The Claude Code helper isn't running on the server";
  not logged in → "Sign in to Claude Code on the server"; usage limit → say so.
- **Cost:** none per fix; counts against Rich's subscription usage. No dollar line.
- First step: a spike proving `claude -p` with `--tools ""`, `--strict-mcp-config`,
  ignored setting sources, and an HTTP MCP server behaves as described.
