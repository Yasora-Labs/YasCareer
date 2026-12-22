# Browser Engine Benchmark — Direct HTTP vs. Obscura vs. Chromium Headless Shell

- **Date:** 2026-12-22
- **Environment:** macOS Apple Silicon (`arm64`), Python 3.13 (`.venv`)
- **Obscura Binary:** `/Users/USER/.local/bin/obscura` (`obscura 0.2.8`)
- **Playwright / Chromium Reference:** `/opt/homebrew/bin/playwright` (`1.66.0`), `chromium_headless_shell-1259` (`chrome-headless-shell-mac-arm64`)
- **Guardrails:** Tested strictly against a local `127.0.0.1` synthetic HTML fixture with 5 JS-rendered `<li class="job-card">` items and a permissive `robots.txt` (`Allow: /`). No stealth flags, no anti-bot evasion, no external sites.

## 1. Benchmark Methodology

Each engine fetched `http://127.0.0.1:<port>/jobs` 3 consecutive times from a local `ThreadingHTTPServer`:

1. **Direct HTTP (`httpx.Client`)** — plain HTTP GET without JavaScript execution.
2. **Obscura CLI (`obscura 0.2.8`)** — invoked per-request in an isolated headless process:
   ```sh
   obscura fetch --allow-private-network --obey-robots --dump html --quiet --timeout 15 <url>
   ```
   *(Note: `--allow-private-network` is required only for `127.0.0.1` local test fixtures because Obscura blocks loopback/RFC1918 by default for SSRF protection; production public fetches omit it and keep `--obey-robots` enabled.)*
3. **Chromium Headless Shell (`chrome-headless-shell`)** — invoked per-request:
   ```sh
   chrome-headless-shell --headless --disable-gpu --dump-dom <url>
   ```

Wall-clock latency and peak resident set size (`os.wait4` `ru_maxrss`) were recorded for each run.

## 2. Measured Results

| Engine | Run 1 (ms) | Run 2 (ms) | Run 3 (ms) | Median (ms) | Peak RSS (MB) | JS Jobs Extracted | Clean Exit |
| --- | ---: | ---: | ---: | ---: | ---: | :---: | :---: |
| **Direct HTTP (`httpx`)** | 14.06 | 1.03 | 0.87 | **1.03** | in-process | 0 / 5 | N/A |
| **Obscura (`0.2.8`)** | 28.10 | 27.58 | 31.79 | **28.10** | **26.98** | **5 / 5** | `[0, 0, 0]` |
| **Chromium Headless Shell** | 418.07 | 189.92 | 197.72 | **197.72** | **82.98** | **5 / 5** | `[0, 0, 0]` |

## 3. Observations & Limitations

- **Direct HTTP (`HttpAdapter`)** is ~27× faster (`1.03 ms` vs `28.10 ms`) and has zero subprocess overhead, making it the clear default for JSON APIs (Arbeitnow, Remotive, Greenhouse) and static HTML. However, it cannot extract DOM nodes populated by client-side JavaScript (`0 / 5`).
- **Obscura (`ObscuraAdapter`)** rendered all `5 / 5` JS-populated job cards (`1437` bytes DOM vs `993` bytes raw HTML) in **28.10 ms median** with **26.98 MB peak RSS** (~7× faster and ~3× lower peak RSS than `chrome-headless-shell`), exited cleanly (`0`) with zero focus stealing, and natively enforces SSRF protection and `--obey-robots`.
- **Limitations of Obscura:**
  - Not bundled in PyPI wheels; requires the native `obscura` binary on `PATH` or `YASCAREER_OBSCURA_BIN`.
  - `obscura fetch` spawns a fresh V8 isolate per invocation (great for isolation/cleanup; for high-volume multi-page crawls `obscura serve` CDP pooling could amortize startup, though single-shot `28 ms` is already fast enough for bounded local-first job fetches).
  - Obscura's `--stealth` flag exists in the CLI but **must remain disabled** in YasCareer to comply with our authorized-sources-only policy.
  - Some complex SPAs relying on non-standard browser APIs may still differ from full Chromium; `PlaywrightAdapter` remains an optional compatibility hook without adding heavy runtime dependencies to `pyproject.toml`.

## 4. Architecture Decision

- Default `browser_engine` setting: **`auto`** (or **`http`** for JSON/API feeds).
- In `auto` mode: use `HttpAdapter` for API/JSON feeds and static fetches, and use `ObscuraAdapter` when browser-mode rendering is requested and `obscura` is available (falling back cleanly to `HttpAdapter` or raising a clear, actionable error if `obscura` is explicitly selected but missing).
