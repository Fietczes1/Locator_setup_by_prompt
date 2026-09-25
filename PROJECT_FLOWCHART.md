# Locator project flowchart

This document describes the current code in [main.py](main.py) and
[self_healing.py](self_healing.py). Snapshot navigation is treated as a separate
library; its internals are documented in [LOCAL_HTML_NAVIGATION_FLOWCHART.md](LOCAL_HTML_NAVIGATION_FLOWCHART.md).

## Application and test entry points

```mermaid
flowchart TD
    CLI["Run main.py with URL, URL_2, CSV path, element name and prompt"] --> MAIN["main: parse arguments and launch Playwright browser"]
    TEST["test_typical_scenario"] --> ARGS["fake_sys_args supplies test arguments"]
    ARGS --> PATCH["Temporarily replace AgentQL get_by_prompt with the static job-title selector"]
    PATCH --> CONFIG["Call main with local_html=True, Chrome channel and check_job_title callback"]
    CONFIG --> MAIN
    MAIN --> LOCAL{"Local HTML enabled?"}
    LOCAL -->|No| PAGE["Create ordinary Playwright page"]
    LOCAL -->|Yes| WRAP["Create page and wrap it with AgentQL"]
    WRAP --> LIB[["Enter local_html_navigation library context"]]
    PAGE --> FIND[["find_element: reuse or regenerate locators"]]
    LIB --> FIND
    FIND --> CHECK{"Locator callback supplied?"}
    CHECK -->|Yes| CALLBACK["Run callback while browser is open; test prints locator attributes"]
    CHECK -->|No| PRINT["Print located element outerHTML"]
    CALLBACK --> PRINT
    PRINT --> EXIT["Exit navigation context if active; close browser and Playwright"]
    FIND -->|Exception| ERROR["Propagate error; exit contexts and close browser"]
```

The static selector used by the test is
`h1[data-scroll-id="job-title"][data-test="text-positionName"]`.
Pytest restores the patched method after the test. The ordinary CLI run uses
live navigation and the real AgentQL fallback.

## Locator lookup and regeneration

```mermaid
flowchart TD
    START["find_element inputs: page, url, url_2, csv_path, element_name, prompt"] --> VALID{"Positive timeout and valid CSV?"}
    VALID -->|No| VALUE["Raise ValueError"]
    VALID -->|Yes| READ["Read CSV rows; missing or empty file means no rows"]
    READ --> GOTO["page.goto(url)"]
    GOTO --> NEXT{"Another CSV row matching URL and element name?"}
    NEXT -->|Yes| BUILD["Build locator from row kind and value"]
    BUILD -->|Unsupported kind| NEXT
    BUILD --> WORKS{"Visible within timeout and exactly one match?"}
    WORKS -->|No| NEXT
    WORKS -->|Yes| RETURN["Return stored locator; leave CSV unchanged"]
    NEXT -->|No| PROMPT["Wrap page with AgentQL if needed; get_by_prompt(prompt)"]
    PROMPT --> FOUND{"Exactly one visible element found?"}
    FOUND -->|No| LOOKUP["Raise LookupError"]
    FOUND -->|Yes| GENERATE["Generate separate selectors from tag, attributes and text"]
    GENERATE --> SAME["Validate on original page: retain selectors matching the target DOM element"]
    SAME --> ANY{"Any selectors survive?"}
    ANY -->|No| LOOKUP
    ANY -->|Yes| URLCHECK{"url_2 is an HTTP or HTTPS URL?"}
    URLCHECK -->|No| VALUE
    URLCHECK -->|Yes| SECOND["page.goto(url_2), waiting for DOMContentLoaded"]
    SECOND --> SECOND_PROMPT["Get target on second page through get_agentql_locator"]
    SECOND_PROMPT --> SECOND_FOUND{"Exactly one visible target?"}
    SECOND_FOUND -->|No| LOOKUP
    SECOND_FOUND -->|Yes| SECOND_VALIDATE["Keep selectors matching the target DOM element on the second page"]
    SECOND_VALIDATE --> SURVIVE{"Any selectors survive?"}
    SURVIVE -->|No| LOOKUP
    SURVIVE -->|Yes| REPLACE["Replace rows for original URL and element; preserve other rows"]
    REPLACE --> SAVE["Write surviving selectors to CSV with kind=css"]
    SAVE --> BACK["page.goto(url) to return to the original page"]
    BACK --> RESULT["Return page.locator for the first surviving selector"]
```

Every `page.goto` uses the page's current navigation implementation. If the
snapshot library is enabled, it handles capture and local-file navigation;
the locator algorithm does not need to know how the snapshot is produced.

Current implementation details:

- CSV columns are `url`, `element_name`, `kind`, and `value`.
- Stored and prompt locators must have exactly one visible match. Generated
  selectors pass validation when **any** matched element is the target;
  they are not required to be unique by that validation function.
- Text candidates use Playwright's `text="..."` syntax even though saved rows
  label all generated candidates as `css`.
- Navigation, browser, and file errors can propagate from their respective steps.
- The CSV is written before navigating back, so an error on the final navigation
  can occur after the CSV has already changed.
