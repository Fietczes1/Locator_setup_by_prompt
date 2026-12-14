# Simple self-healing locators

This synchronous Playwright prototype returns one locator. On a cache miss
it records every generated CSS candidate, including rejected ones, in CSV.
See the [lookup flowchart](PROJECT_FLOWCHART.md) and
[snapshot flowchart](LOCAL_HTML_NAVIGATION_FLOWCHART.md).

## Setup

Use Python 3.10 or newer. From a checkout, in an active virtual environment:

```powershell
python -m pip install .
python -m playwright install chromium
python -I examples/offline.py
```

The example prints Save after recovering a selector on local HTML and reusing
it from CSV. No API key is required. Install optional features as needed:

- `python -m pip install ".[agentql]"` for default recovery. Configure
  `AGENTQL_API_KEY` and network access.
- `python -m pip install ".[snapshot]"` for Windows desktop capture.
- `python -m pip install -e ".[test]"` for local tests.

## Usage

```python
from pathlib import Path
from tempfile import TemporaryDirectory

from playwright.sync_api import sync_playwright
from self_healing import find_element


def main():
    with TemporaryDirectory() as folder, sync_playwright() as pw:
        with pw.chromium.launch() as browser:
            page = browser.new_context().new_page()
            page.set_content('<button data-testid="save">Save</button>')
            csv_path = Path(folder) / "locators.csv"
            args = (page, "https://example.test/edit", None, csv_path, "save", "Save")
            find_element(*args, navigate=False, resolver=lambda p, _: p.get_by_role("button"))
            # The second lookup must work without the resolver or AgentQL.
            saved = find_element(*args, navigate=False)
            assert saved.inner_text() == "Save"
            print(saved.inner_text())


if __name__ == "__main__":
    main()
```

The installed CLI prints the matched element HTML and closes the browser.
Run `locator-heal URL [VERIFICATION_URL] CSV_PATH ELEMENT_NAME "prompt"`.
Omit the verification argument for source-only recovery. The optional flags
`--cache-key NAME` and `--force-refresh` match the Python options below.
The source checkout also supports `python main.py` with the same arguments.

Pass `None` as the verification URL to validate recovered selectors only on
the source page. Pass `navigate=False` to search an already-open page while
using the supplied source URL as the CSV key. When verification is enabled,
use a page created with `browser.new_context().new_page()` to share browser
context state with the temporary verification page. A page created directly
with `browser.new_page()` uses a separate context for verification.

To supply your own recovery logic, pass `resolver=resolve`, where
`resolve(page, prompt)` returns a Playwright locator or `None`. The same
resolver runs on the source and verification pages. With the default
resolver, AgentQL is loaded only when a stored locator cannot be reused.

## CSV format

```csv
url,verification_url,element_name,kind,value,validity,added_at
https://example.com/a,https://example.com/b,title,css,h1.title,VALID,2026-12-11T12:00:00+00:00
https://example.com/a,https://example.com/b,title,css,h1#job123,INVALID,2026-12-11T12:00:00+00:00
```

Recovery saves every generated attribute selector in DOM attribute order.
A selector must uniquely match the intended element on the source and,
when supplied, the verification page. VALID means both checks passed.
SINGLE_PAGE means only the source was requested and it passed.
INVALID rows remain available for inspection and are skipped during lookup.
Legacy four-column rows (url, element_name, kind, value) remain usable for
source-only calls. The next write migrates them with UNKNOWN and blank dates.

## How the selector cache works

The cache stores selector strings. Each lookup builds fresh Playwright
locators on the supplied page. Choose a backend with the `csv_path` argument:

| Value | Lifetime |
|---|---|
| A path | The CSV persists across runs. Each lookup reads the file. |
| A shared `MemoryCache()` from `self_healing` | Reuse the instance until `clear()` or process exit. |
| `None` | Always resolve and validate. No selectors are stored. |

By default, the key is `(url, verification_url, element_name)`. Both URLs
are compared exactly, including query strings. The prompt and resolver are
outside the key. Use a distinct field name if the intended target changes.

Pass `cache_key="example.test/job-detail"` to share a template across source
URLs. This replaces only the source part of the key. Include the site and
template in your key to prevent unrelated pages sharing selectors. Verification
URL and field must still match. Keyed rows store the actual source URL from
recovery and append an optional eighth CSV column, `cache_key`. Older four-
and seven-column files remain readable. Blank keys retain exact URL matching.

Use `force_refresh=True` to skip reuse and run recovery again. Pass a predicate
such as `cache_validator=lambda loc: loc.get_attribute("role") == "heading"`
to reject an otherwise unique visible cached match. A false result tries the
next candidate. Exceptions propagate. This predicate runs on cache hits only.
With `navigate=False`, the caller must ensure the open page matches `url`.

| Call using the same source and field | Eligible rows |
|---|---|
| Verification URL B | VALID for that exact pair A/B |
| Verification URL C | VALID for A/C, even if A/B already exists |
| No verification URL | SINGLE_PAGE or UNKNOWN with an empty verification URL |

### Cache hit

Rows are tried in file order. Each eligible selector must match exactly one
element and be visible on the source page (default timeout 1500 ms per attempt).
The first passing locator accepted by the optional validator is returned immediately. The resolver and secondary
page are skipped and the row is unchanged. VALID describes the last recovery.
It cannot guarantee that a unique visible match still represents the intended
field. There is no automatic expiration or periodic revalidation.

### Cache miss and refresh

If no eligible row works, the resolver identifies the target. For example,
when a saved ID stops matching but a later class selector still works, that
is a hit. Recovery starts only when all eligible candidates fail.

Recovery checks generated CSS selectors against the resolved DOM node.
Only source matches proceed to optional verification against a separately
resolved target. A successful write replaces the entire group for this key,
including any old manual entries. Other groups survive. Retained CSS values
keep their original UTC `added_at` when known. This is an insertion timestamp,
not the time of the last successful lookup. The file holds the current set
of candidates, not a history of removed selectors.

The API returns one Playwright locator so callers can immediately use
`locator.click()` or `locator.fill(...)`. The CSV contains all generated
candidates, including rejected ones. If all fail, the library records them
as INVALID and returns the resolved source locator with a warning. Without
attributes it returns that locator with a warning and skips the write.
A failed target lookup raises an error without replacing the group.

### Storage and failure handling

Supported kinds include css, text, label, placeholder, alt and title.
Malformed CSV raises an error. Missing and empty files are supported.

On recovery, the library stages a complete update next to the CSV, for example
`locators.csv.pending`. A separate process replaces the CSV and reports the
result before `find_element()` returns. The library reuses the process and
closes it when the calling Python program exits. If replacement fails, the
call raises `OSError` and the pending update stays on disk. The next call for
the same CSV retries the replacement before reading the cache or navigating.

Writers using this version coordinate via a sibling `.lock` file with a
15-second acquisition timeout. Before replacing a group, each writer rereads
the file under the lock to preserve unrelated updates. For simultaneous
recoveries of the same key the last write wins. Use a local filesystem.
Iframe-specific recovery and positional selector generation are unsupported.

## Tests

Run `python -m pytest -q tests` for local regression tests. The suite
requires Chromium and the AgentQL package. No live AgentQL requests or
desktop captures are needed by default. In a checkout with the local Hitachi
suite, set `RUN_HITACHI_LIVE=1`, `AGENTQL_API_KEY`, `HITACHI_JOB_URL` and
`HITACHI_JOB_TITLE` to opt into the live title and employer checks. Optionally
set `HITACHI_VERIFY_URL` to a second posting. This uses the external service.

## Optional Windows desktop scenario

See `examples/job_scenarios.py` for optional live examples. Check the URLs
before use. Configure `CHROME_EXECUTABLE` in `local_html_navigation.py`.
Native capture helpers share a file lock in the user temporary directory.
Coordinate other programs that use the keyboard and mouse separately.

Every `page.goto(url, **kwargs)` launches an ordinary Chrome window at
the supplied `url`, waits 5 seconds, presses Ctrl+S, and fills Chrome's Save As
dialog. Chrome is not connected to Playwright or CDP. Its usual profile is
selected by Chrome. The window remains open after capture. This Windows-only
flow requires an unlocked desktop and takes keyboard focus; avoid typing
while it saves. Install the updated requirements for `pyautogui`.

The active `save_native_chrome_snapshot_2` keeps the same filename and uses
one simple loop: one initial attempt plus three retries on save/automation
errors, then `TimeoutError`. Each save gets up to 60 seconds after submitting
Save As. Success means a nonempty `.html`/`.htm` file changed since the attempt
started, no matching `.crdownload` file, and unchanged size/mtime for 5 seconds.
This is a filesystem heuristic, not confirmation from Chrome: complete-page
assets can still be downloading. There is no Downloads UI inspection or
cancellation/cleanup automation. A retry repeats the existing Chrome launch
and Ctrl+S steps. PyAutoGUI's emergency fail-safe stops immediately.

The original Playwright `goto` then opens the snapshot and forwards the
remaining navigation arguments. The source and verification pages have
separate temporary paths for each run. The helper restores `goto` when its
context exits. Run only one native Chrome capture at a time.
The test page is still controlled by Playwright; native Chrome handles capture.
The ordinary command-line run continues to navigate directly to live URLs.

`python -m unittest discover -s tests -v`

Tests use a real Chromium browser with local HTML and stub only the prompt
service, so they need no API key or external website.

## SingleFile CLI alternative

`save_native_chrome_snapshot_3(url, snapshot_path)` is the additional SingleFile
version. Download and extract the Windows executable from the
[official releases](https://github.com/gildas-lormeau/single-file-cli/releases),
place it at `tools/single-file.exe`, or set `SINGLE_FILE_EXECUTABLE` to its actual
location. `CHROME_EXECUTABLE` points to the installed Chrome binary.

```python
from local_html_navigation import (
    SNAPSHOT_PATH,
    local_html_navigation,
    save_native_chrome_snapshot_3,
)

save_native_chrome_snapshot_3("https://example.com", SNAPSHOT_PATH)

# Alternatively, use the capture method with a Playwright page:
with local_html_navigation(page, snapshot_saver=save_native_chrome_snapshot_3):
    page.goto("https://example.com")
```

The CLI runs its own headless Chrome session and captures the page into one
HTML file. It does not use the everyday Chrome session or emulate Ctrl+S.
Each attempt has a 60-second total process timeout, including the configured
20-second pre-capture delay. A zero exit code plus a nonempty output file counts
as success. Errors retry three times (four attempts total). The same output
path is cleared before each attempt and after failures, so old or partial HTML
cannot count as success. The previous snapshot is therefore not preserved.
The existing wrapper still uses version `_2` unless `snapshot_saver` is supplied.
Tests mock the CLI; an actual SingleFile capture requires the downloaded binary.
