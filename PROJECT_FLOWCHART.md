# Locator project flowchart

This document describes the current code in [main.py](main.py) and
[self_healing.py](self_healing.py). Snapshot navigation is treated as a separate
library; its internals are documented in [LOCAL_HTML_NAVIGATION_FLOWCHART.md](LOCAL_HTML_NAVIGATION_FLOWCHART.md).

Red blocks mark added or changed behavior relative to the previous commit. All other blocks use the standard Mermaid colors.

## Application and test entry points

```mermaid
flowchart TD
    SCRIPT["Run main.py: configure base URL, verification URL and CSV path"] --> LOOP["Loop over job metadata, tech stack, salary, timing and description"]
    LOOP --> CONFIG_SCRIPT["Call main with field name and prompt, local_html=True, Chrome channel and check_job_title callback"]
    CONFIG_SCRIPT --> MAIN["main: parse five positional arguments and launch visible Playwright browser"]
    CALL["Call main directly with arguments or five existing sys.argv values"] --> MAIN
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
    classDef changed fill:#ffe6e6,stroke:#d32f2f,stroke-width:2px,color:#a00000;
    class SCRIPT,LOOP,ARGS changed;
```

`main` uses existing `sys.argv` when its length is six; otherwise it appends
the five supplied values before parsing. It does not reset `sys.argv` between
calls, so later iterations of the script's loop reuse the first parsed values.
Each call launches and closes its own browser. The script entry point enables
snapshot navigation and uses the real AgentQL prompt method.

The static selector used by the test is
`h1[data-scroll-id="job-title"][data-test="text-positionName"]`.
Pytest restores the patched method after the test. Calling `main` with its
default `local_html=False` uses live navigation and an ordinary Playwright page.
The fallback automatically wraps ordinary Playwright pages with AgentQL when
`get_by_prompt` is unavailable.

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
    NEXT -->|No| PROMPT[["get_agentql_locator: get prompt result; resolve multiple matches to a common ancestor; validate visibility/uniqueness"]]
    PROMPT --> FOUND{"Result also passes find_element visibility/uniqueness check within timeout_ms?"}
    FOUND -->|No| LOOKUP["Raise LookupError"]
    FOUND -->|Yes| GENERATE["Generate one tag-qualified CSS selector per DOM attribute"]
    GENERATE --> SAME["Validation_strategy_same_site: retain selectors matching the target DOM element; mismatch branch constructs diagnostic wrapper"]
    SAME --> ANY{"Any selectors survive?"}
    ANY -->|No| LOOKUP
    ANY -->|Yes| URLCHECK{"validate_website_url: HTTP/HTTPS with host or existing local HTML path/file URI?"}
    URLCHECK -->|No| VALUE
    URLCHECK -->|Yes| SECOND["page.goto(url_2), waiting for DOMContentLoaded"]
    SECOND --> SECOND_PROMPT["Get target on second page through get_agentql_locator"]
    SECOND_PROMPT --> SECOND_FOUND{"Exactly one visible target within timeout_ms?"}
    SECOND_FOUND -->|No| LOOKUP
    SECOND_FOUND -->|Yes| SECOND_VALIDATE["Keep selectors matching the target DOM element on the second page; target handle timeout 30000 ms"]
    SECOND_VALIDATE --> SURVIVE{"Any selectors survive?"}
    SURVIVE -->|No| LOOKUP
    SURVIVE -->|Yes| REPLACE["Replace rows for original URL and element; preserve other rows"]
    REPLACE --> SAVE["Write surviving selectors to CSV with kind=css"]
    SAVE --> BACK["page.goto(url) to return to the original page"]
    BACK --> RESULT["Return page.locator for the first surviving selector"]
    classDef changed fill:#ffe6e6,stroke:#d32f2f,stroke-width:2px,color:#a00000;
    class PROMPT,SAME,URLCHECK,SECOND_PROMPT changed;
```

Every `page.goto` uses the page's current navigation implementation. If the
snapshot library is enabled, it handles capture and local-file navigation;
the locator algorithm does not need to know how the snapshot is produced.

## Prompt logging and parent traversal

Importing `self_healing.py` replaces `AgentQLPage.get_by_prompt` with the
`log_to_file` wrapper. This applies to real prompt lookups on both pages.
The static substitute installed by `test_typical_scenario` bypasses the wrapper.

```mermaid
flowchart TD
    PROMPT["Call decorated get_by_prompt"] --> ORIGINAL["Invoke original AgentQL method"]
    ORIGINAL --> LOG["Append locator string to AI_result.csv"]
    LOG --> TRAVERSE["go_up_until_tag: inspect current element tag, up to 10 iterations"]
    TRAVERSE --> TAG{"Tag is span, strong, b, em, small, label, i, svg, path or img?"}
    TAG -->|No| KEEP["Use current locator"]
    TAG -->|Yes| PARENT["Move to parent with locator('..')"]
    PARENT --> LIMIT{"Iteration limit reached?"}
    LIMIT -->|No| TRAVERSE
    LIMIT -->|Yes| RESET["Use original locator"]
    KEEP --> LOG_PARENT["Append resulting locator string to AI_result.csv"]
    RESET --> LOG_PARENT
    LOG_PARENT --> RETURN["Return resulting locator for visibility and uniqueness checks"]
    classDef changed fill:#ffe6e6,stroke:#d32f2f,stroke-width:2px,color:#a00000;
    class PROMPT,LOG,TRAVERSE,TAG,KEEP,PARENT,LIMIT,RESET,LOG_PARENT,RETURN changed;
```

The log file is opened in append mode with UTF-8 encoding in the current working
directory. Despite its `.csv` extension, entries are plain locator strings.
Errors in prompt lookup, logging or parent traversal propagate.

## Implementation details

- CSV columns are `url`, `element_name`, `kind`, and `value`.
- Stored and prompt locators must have exactly one visible match. Generated
  selectors pass validation when **any** matched element is the target;
  they are not required to be unique by that validation function.
- Generated candidates have the form `tag[attribute="value"]`, one per attribute.
  Attribute values are interpolated without escaping. Text is inspected but
  not included in the returned candidates; saved candidates have kind `css`.
- Same-element validation checks DOM identity among all matches, without a
  visibility or uniqueness requirement. The returned first selector is not
  revalidated after navigating back to the original URL.
- Navigation, browser, and file errors can propagate from their respective steps.
- The CSV is written before navigating back, so an error on the final navigation
  can occur after the CSV has already changed.

## Common ancestor recovery (new)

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

New tests exercise common ancestor recovery and cross-page lookup in both
fixture directions using `tests/playwright_locator_test.html` and
`tests/playwright_locator_test2.html`.
