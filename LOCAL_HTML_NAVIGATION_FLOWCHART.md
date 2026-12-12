# Local HTML navigation library flowchart

This library is implemented in [local_html_navigation.py](local_html_navigation.py).
It accepts a page and a capture function; it does not manage locator discovery,
CSV storage, or prompt selection. See [PROJECT_FLOWCHART.md](PROJECT_FLOWCHART.md)
for its use by the locator application.

## Public navigation interface

Blue nodes mark where snapshot paths are supplied. The source and verification
pages use separate navigation contexts and snapshot paths.

```mermaid
flowchart TD
    ENTER["Enter local_html_navigation with page, optional snapshot_path and optional snapshot_saver"] --> RESOLVE["Resolve the supplied path or allocate a temporary path; default to saver _2"]
    RESOLVE --> REMEMBER["Remember original page.goto"]
    REMEMBER --> PATCH["Temporarily replace goto on this page"]
    PATCH --> CALL["Caller invokes page.goto with URL and options"]
    CALL --> CAPTURE[["snapshot_saver receives the requested URL and chosen snapshot path"]]
    CAPTURE -->|Success| ORIGINAL["Call original goto with snapshot file URI and unchanged remaining arguments"]
    ORIGINAL --> RESPONSE["Return original goto response to caller"]
    RESPONSE --> AGAIN{"Another navigation within the context?"}
    AGAIN -->|Yes| CALL
    AGAIN -->|No| RESTORE["Exit context and restore original page.goto"]
    CAPTURE -->|Error| FAIL["Propagate error; do not navigate to the snapshot"]
    ORIGINAL -->|Error| FAIL
    FAIL -->|Context exits| RESTORE
    classDef navigationReview fill:#e0f2fe,stroke:#0369a1,stroke-width:2px,color:#0c4a6e;
    class ENTER,RESOLVE,CAPTURE navigationReview;
```

The context accepts a plain Playwright page. The browser lifecycle belongs
to the caller.

## Default capture: `save_native_chrome_snapshot_2`

```mermaid
flowchart TD
    INPUT["Receive URL and snapshot path"] --> PREPARE["Resolve path, create parent directory and require .html or .htm extension"]
    PREPARE --> ATTEMPT["Begin attempt: one initial attempt plus three retries"]
    ATTEMPT --> STAMP["Remember existing file modification time"]
    STAMP --> CHROME["Launch native Chrome with URL; wait 5 seconds"]
    CHROME --> DIALOG["Press Ctrl+S; wait 5 seconds"]
    DIALOG --> NAME["Select filename field, type full snapshot path and press Enter"]
    NAME --> DEADLINE["Start 60-second deadline; confirm overwrite if a prior snapshot exists"]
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

The saver enters the resolved snapshot path in Save As. The file stability
check monitors the HTML itself. Retries repeat the capture without cancelling
previous downloads or cleaning their asset folders.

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
| `SNAPSHOT_PATH` | Example output file for explicit captures |
| `SAVE_TIMEOUT_SECONDS` | 60-second save/process limit in the retrying savers |
| `PAGE_LOAD_SECONDS` | 20-second delay used by the original saver and SingleFile; `_2` uses its own 5-second waits |
| `SINGLE_FILE_EXECUTABLE` | SingleFile release executable, defaulting to `tools/single-file.exe` |
