# Locator project flowchart

This document describes the current code in [main.py](main.py) and
[self_healing.py](self_healing.py). Snapshot navigation is treated as a separate
library; its internals are documented in [LOCAL_HTML_NAVIGATION_FLOWCHART.md](LOCAL_HTML_NAVIGATION_FLOWCHART.md).

## Entry points

The CLI parses four or five positional arguments and optional flags and calls `main()`. Python callers can supply
their own Playwright page to `find_element()`. With `navigate=False`, the source
page stays open at its current location. Snapshot mode uses separate temporary
files for the source and verification pages.

## Lookup and recovery

```mermaid
flowchart TD
    Start["Read CSV or memory cache, retry pending writes if present"] --> Nav{"Navigate?"}
    Nav -->|Yes| Load["Open source URL"]
    Nav -->|No| Cache
    Load --> Cache["Match source URL or key, verification URL, field and validity"]
    Cache --> Hit{"Reuse enabled and unique visible match accepted by validator?"}
    Hit -->|Yes| Return["Return one locator"]
    Hit -->|No| Resolve["Resolve target with custom resolver or AgentQL"]
    Resolve --> Generate{"Any attribute selectors?"}
    Generate -->|No| Fallback["Warn and return resolved target"]
    Generate -->|Yes| Check["Check uniqueness and DOM identity on source"]
    Check --> Verify{"Verification URL and surviving candidates?"}
    Verify -->|Yes| Second["Repeat checks against target on separate page, then close it"]
    Verify -->|No| Save
    Second --> Save{"Storage mode?"}
    Save -->|CSV| Worker["Lock, merge latest rows, stage and replace CSV"]
    Save -->|Memory| RAM["Refresh group in memory"]
    RAM --> Accepted
    Save -->|Disabled| Accepted
    Worker --> Accepted{"Any accepted selector?"}
    Accepted -->|Yes| Return
    Accepted -->|No| Fallback
```

A failed target lookup raises an error before staging an update. A failed
replacement leaves the pending file for retry. See the [CSV format](README.md#csv-format)
for validity rules and migration from four columns.

## Common ancestor recovery

```mermaid
flowchart TD
    START["get_common_ancestor_locator(found)"] --> COUNT{"How many matches?"}
    COUNT -->|Zero or None| NONE["Return None"]
    COUNT -->|One| SINGLE["Return locator only if visible and unique"]
    COUNT -->|Multiple| DEPTH{"All matches have the same DOM depth?"}
    DEPTH -->|No| NONE
    DEPTH -->|Yes| ASCEND["Find lowest shared ancestor, excluding body and html"]
    ASCEND --> EXISTS{"Acceptable ancestor exists?"}
    EXISTS -->|No| NONE
    EXISTS -->|Yes| RESULT["Return first match moved upward to shared ancestor"]
    classDef changed fill:#ffe6e6,stroke:#d32f2f,stroke-width:2px,color:#a00000;
    class START,COUNT,NONE,SINGLE,DEPTH,ASCEND,EXISTS,RESULT changed;
```

Tests exercise common ancestor recovery and cross-page lookup in both
fixture directions using `tests/playwright_locator_test.html` and
`tests/playwright_locator_test2.html`.
