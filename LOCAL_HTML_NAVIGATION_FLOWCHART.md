# Local HTML navigation library flowchart

This library is implemented in [local_html_navigation.py](local_html_navigation.py).
It accepts a page and a capture function; it does not manage locator discovery,
CSV storage, or prompt selection. See [PROJECT_FLOWCHART.md](PROJECT_FLOWCHART.md)
for its use by the locator application.

## Public navigation interface

```mermaid
flowchart TD
    ENTER["Enter local_html_navigation with page, snapshot_path and optional snapshot_saver"] --> RESOLVE["Resolve snapshot path; use saver _2 unless another saver is supplied"]
    RESOLVE --> REMEMBER["Remember original page.goto"]
    REMEMBER --> PATCH["Temporarily replace goto on this page"]
    PATCH --> CALL["Caller invokes page.goto with URL and options"]
    CALL --> CAPTURE[["snapshot_saver receives the requested URL and fixed snapshot path"]]
    CAPTURE -->|Success| ORIGINAL["Call original goto with snapshot file URI and unchanged remaining arguments"]
    ORIGINAL --> RESPONSE["Return original goto response to caller"]
    RESPONSE --> AGAIN{"Another navigation within the context?"}
    AGAIN -->|Yes| CALL
    AGAIN -->|No| RESTORE["Exit context and restore original page.goto"]
    CAPTURE -->|Error| FAIL["Propagate error; do not navigate to the snapshot"]
    ORIGINAL -->|Error| FAIL
    FAIL -->|Context exits| RESTORE
```

For AgentQL integration, wrap the page with `agentql.wrap(page)` **before**
entering this context. The browser lifecycle belongs to the caller.

## Default capture: `save_native_chrome_snapshot_2`

```mermaid
flowchart TD
    INPUT["Receive URL and snapshot path"] --> PREPARE["Resolve path, create parent directory and require .html or .htm extension"]
    PREPARE --> ATTEMPT["Begin attempt: one initial attempt plus three retries"]
    ATTEMPT --> STAMP["Remember existing file modification time"]
    STAMP --> CHROME["Launch native Chrome with URL; wait 5 seconds"]
    CHROME --> DIALOG["Press Ctrl+S; wait 5 seconds"]
    DIALOG --> NAME["Select filename field, type snapshot basename and press Enter"]
    NAME --> DEADLINE["Start 60-second deadline; wait 5 seconds and confirm overwrite"]
    DEADLINE --> CHECK{"HTML exists, is nonempty, has changed since attempt began, and matching .crdownload is absent?"}
    CHECK -->|Yes| STABLE{"Size and modification time unchanged for 5 seconds?"}
    STABLE -->|Yes| SUCCESS["Return snapshot path"]
    STABLE -->|No| TIME{"Deadline reached?"}
    CHECK -->|No: reset stability timer| TIME
    TIME -->|No| POLL["Wait 0.5 seconds"]
    POLL --> CHECK
    TIME -->|Yes| ERROR["TimeoutError"]
    ATTEMPT -. "OSError or PyAutoGUI error during attempt" .-> ERROR
    ERROR --> RETRY{"Attempts remain?"}
    RETRY -->|Yes| ATTEMPT
    RETRY -->|No| FINAL["Raise TimeoutError after four attempts"]
    ATTEMPT -. "PyAutoGUI emergency fail-safe" .-> STOP["Raise immediately without retry"]
```

The current code types only the **basename** into Save As, while checking the
resolved full path afterward. Chrome's Save As directory must therefore already
match `snapshot_path.parent`. File checks are a heuristic: they do not confirm
that every companion asset has finished downloading. Retries repeat the capture
without cancelling previous downloads or cleaning their asset folders.

## Alternative capture: `save_native_chrome_snapshot_3`

```mermaid
flowchart TD
    INPUT["Receive URL and snapshot path"] --> VALIDATE["Require HTML extension and existing SingleFile and Chrome executables"]
    VALIDATE --> COMMAND["Build CLI command with URL, full output path, Chrome path and capture options"]
    COMMAND --> ATTEMPT["Begin attempt: one initial attempt plus three retries"]
    ATTEMPT --> CLEAR["Remove existing snapshot"]
    CLEAR --> RUN["Run SingleFile CLI; process timeout is 60 seconds"]
    RUN -->|Exit code zero| FILE{"Output exists and is nonempty?"}
    FILE -->|Yes| RETURN["Return snapshot path"]
    FILE -->|No| ERROR["Capture error"]
    RUN -->|Timeout or nonzero exit| ERROR
    CLEAR -->|File error| ERROR
    ERROR --> CLEAN["Remove partial output"]
    CLEAN --> RETRY{"Attempts remain?"}
    RETRY -->|Yes| ATTEMPT
    RETRY -->|No| RAISE["Raise RuntimeError with failure details"]
```

SingleFile runs its own automated, headless Chrome session and produces one
HTML file. It uses a 20-second pre-capture delay; the total process timeout
includes that delay. Invalid configuration fails before retries. A cleanup
error can also propagate immediately.

Select it explicitly:

```python
with local_html_navigation(page, snapshot_saver=save_native_chrome_snapshot_3):
    page.goto(url)
```

## Original capture implementation

`save_native_chrome_snapshot` remains available as an explicitly selectable
saver. It launches native Chrome, identifies its new window using pywinauto,
waits `PAGE_LOAD_SECONDS`, uses Ctrl+S and the native Save As dialog to save a
unique `chrome_capture_*.html` file, waits for 2 seconds of file stability,
then replaces the fixed snapshot with that file. It has no retry loop and
leaves the Chrome window open. It is not the default saver.

## Configuration

| Constant | Purpose |
| --- | --- |
| `CHROME_EXECUTABLE` | Installed Chrome executable used by all three savers |
| `SNAPSHOT_PATH` | Default fixed HTML file in the project root |
| `SAVE_TIMEOUT_SECONDS` | 60-second save/process limit in the retrying savers |
| `PAGE_LOAD_SECONDS` | 20-second delay used by the original saver and SingleFile; `_2` uses its own 5-second waits |
| `SINGLE_FILE_EXECUTABLE` | SingleFile release executable, defaulting to `tools/single-file.exe` |
