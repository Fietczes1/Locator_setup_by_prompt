# Simple self-healing locators

Synchronous prototype: read CSV → try locators in order → use AgentQL
`get_by_prompt()` if all fail → inspect DOM → save standard locators → return.

## Setup

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
$env:AGENTQL_API_KEY = "your-api-key"
```

AgentQL provides `get_by_prompt()`; it is not a native Playwright method.
An API key and network access are needed only for the prompt fallback.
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

## CSV format

```csv
url,element_name,kind,value
https://example.com,more_info,css,#more-info
https://example.com,more_info,text,Learn more
```

Supported kinds: `css`, `text`, `label`, `placeholder`, `alt`, `title`.
Text-based kinds use exact matching. The CSV may be missing or empty on the
first run; after successful healing the library creates it with the header and
generated locator rows. If the prompt finds no reusable DOM attributes, it
returns the element with a warning and leaves the CSV unchanged.
Rows are tried in file order, scoped by exact URL and element name. Malformed
CSV raises an error; invalid selectors and unsupported kinds are skipped.

Each call reads CSV and navigates to the URL. A stored locator works when it
matches exactly one visible element (default wait: 1500 ms per locator;
override with `timeout_ms`). This cannot detect a locator that matches the
wrong visible element and does not guarantee click/fill actionability.

Healing uses test IDs, IDs, names, ARIA labels, associated labels, placeholders,
alt text, titles and short visible text. Only candidates matching the same unique
DOM element are saved. Existing rows for that URL/name are replaced; other rows
are preserved. If no reusable candidate exists, the found locator is returned
with a warning and CSV stays unchanged. Failed prompt lookup leaves CSV untouched.

This prototype supports page-level locators, one process writing CSV, and no
iframe-specific recovery or positional selector generation.

## Tests

Run the job-title scenario with `python -m pytest main.py::test_typical_scenario -s`.
It substitutes the static job-title selector for AgentQL prompts and enables
`local_html_navigation.py`. Configure these module-level constants there:

- `CHROME_EXECUTABLE`: the path to your installed native Chrome executable.
- `PAGE_LOAD_SECONDS`: used by the original helper; `_2` retains its 5-second opening delay.
- `SNAPSHOT_PATH`: the fixed local HTML file in the project root.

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

The original Playwright `goto` then opens the fixed snapshot, forwarding all
other navigation arguments unchanged. Each incoming URL is used for capture,
so validation against a second URL saves that second website.
The helper restores `goto` when its context exits. Wrap the test page with
`agentql.wrap(page)` before applying it. Run only one capture at a time.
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

# Alternatively, use an already wrapped AgentQL page:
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
