# Simple self-healing locators

This synchronous Playwright prototype returns one locator. On a cache miss
it records every generated CSS candidate, including rejected ones, in CSV.
See the [lookup flowchart](PROJECT_FLOWCHART.md) and
[snapshot flowchart](LOCAL_HTML_NAVIGATION_FLOWCHART.md).

## Setup

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt pytest
.\.venv\Scripts\python.exe -m playwright install chromium
$env:AGENTQL_API_KEY = "your-api-key"
```

Install pytest and Playwright with Chromium for cache lookups or a custom
resolver. For the default prompt fallback, also install AgentQL and configure
its API key and network access. The full requirements file includes the
optional integrations used by the examples.
See https://docs.agentql.com/python-sdk/installation.

## Usage

```python
from playwright.sync_api import sync_playwright
from self_healing import find_element

with sync_playwright() as pw:
    with pw.chromium.launch() as browser:
        page = browser.new_context().new_page()
        locator = find_element(
            page, "https://example.com", None, "locators.csv",
            "more_info", "The link to learn more about example domains",
        )
        locator.click()
```

Or run `python main.py URL VERIFICATION_URL CSV_PATH ELEMENT_NAME "description of the element"`.
The CLI prints the element's HTML and closes the browser.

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

The cache key combines both exact URLs (blank verification URL if omitted)
and element_name. Recovery replaces that group's candidates, preserving UTC
added_at for retained CSS selectors. Cache hits check uniqueness and visibility
on the source only. The first working locator is returned. If no candidate
passes, the original resolved locator is returned with a warning. No attributes
or a failed prompt leave the CSV unchanged.

Supported kinds include css, text, label, placeholder, alt and title.
Malformed CSV raises an error. Missing and empty files are supported.

On recovery, the library stages a complete update next to the CSV, for example
`locators.csv.pending`. A separate process replaces the CSV and reports the
result before `find_element()` returns. The library reuses the process and
closes it when the calling Python program exits. If replacement fails, the
call raises `OSError` and the pending update stays on disk. The next call for
the same CSV retries the replacement before reading the cache or navigating.

This prototype supports page-level locators, one calling process updating a
given CSV, and no iframe-specific recovery or positional selector generation.

## Tests

Run `python -m pytest -q tests` for local regression tests. The
[Hitachi fixtures](tests/fixtures/hitachi/README.md) cover page pairs,
rejected selectors, legacy CSV migration and retries after a failed save.
No live AgentQL requests or desktop captures are needed for this suite.

## Optional Windows desktop scenario

Run the job-title scenario with `python -m pytest main.py::test_typical_scenario -s`.
It substitutes the static job-title selector for AgentQL prompts and enables
`local_html_navigation.py`. Configure these module-level constants there:

- `CHROME_EXECUTABLE`: the path to your installed native Chrome executable.
- `PAGE_LOAD_SECONDS`: used by the original helper; `_2` retains its 5-second opening delay.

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
