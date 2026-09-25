"""Small synchronous CSV-backed locator fallback for Playwright and AgentQL."""

import csv
import os
from pathlib import Path

import pytest
from playwright.sync_api import Error, Locator, Page
from agentql.ext.playwright.sync_api.playwright_smart_locator import Page as AgentQLPage



from functools import wraps

def log_to_file(func):
    @wraps(func)
    def wrapper(*args, **kwargs):
        result = func(*args, **kwargs)
        with open("AI_result.csv", mode="a", encoding="utf-8") as f:
            f.writelines(result.__str__()+"\r\n")

        return result
    return wrapper

api_key = os.getenv("AGENTQL_API_KEY")

FIELDS = ("url", "element_name", "kind", "value")


def _read(path):
    if not path.exists():
        return []

    if path.stat().st_size == 0:
        return []

    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)

        if reader.fieldnames != list(FIELDS):
            raise ValueError(
                f"CSV must have these columns: {','.join(FIELDS)}"
            )

        rows = list(reader)

    if any(
        set(row) != set(FIELDS) or None in row.values()
        for row in rows
    ):
        raise ValueError("CSV contains an incomplete or malformed row")

    return rows


def _locator(page, kind, value):
    if kind == "css":
        return page.locator(value)

    methods = {
        "text": page.get_by_text,
        "label": page.get_by_label,
        "placeholder": page.get_by_placeholder,
        "alt": page.get_by_alt_text,
        "title": page.get_by_title,
    }

    if kind not in methods:
        raise ValueError(f"Unknown locator kind: {kind}")

    return methods[kind](value, exact=True)


def get_agentql_locator(
    page: Page,
    prompt: str,
    timeout: int
) -> Locator:

    if not callable(getattr(page, "get_by_prompt", None)):
        import agentql
        page = agentql.wrap(page)

    found = log_to_file(page.get_by_prompt)(prompt)

    if found is None or not _works(found, timeout):
        raise LookupError(
            "AgentQL did not find exactly one visible element "
            f"for prompt: {prompt}"
        )

    return found

def _works(locator, timeout):
    try:
        locator.wait_for(
            state="visible",
            timeout=timeout
        )

        return locator.count() == 1

    except Error:
        return False


def _locator_attributes_outdated(found, timeout):
    new_attributes = found.evaluate(
        """
        el => Object.fromEntries([
            ["tag", el.tagName.toLowerCase()],
            ...el.getAttributeNames().map(
                name => [name, el.getAttribute(name)]
            ),
            ["text", (el.innerText || "").trim()]
        ])
        """,
        timeout=timeout
    )

    return [
        f"{key}=\"{value}\""
        for key, value in new_attributes.items()
    ]

def _locator_attributes_css(found, timeout):
    data = found.evaluate(
        """
        el => ({
            attributes: el.getAttributeNames().map(
                name => `${el.tagName.toLowerCase()}[${name}="${el.getAttribute(name)}"]`
            ),
            text: (el.innerText || "").trim()
        })
        """,
        timeout=timeout
    )

    # locators = [data["tag"]]
    #
    # for name, value in data["attributes"].items():
    #     value = value.replace("\\", "\\\\").replace('"', '\\"')
    #     locators.append(f'[{name}="{value}"]')
    #
    # if data["text"]:
    #     text = data["text"].replace("\\", "\\\\").replace('"', '\\"')
    #     locators.append(f'text="{text}"')

    return data["attributes"] #locators


def find_element(
    page: Page,
    url: str,
    url_2: str,
    csv_path: str | Path,
    element_name: str,
    prompt: str,
    *,
    timeout_ms: int = 1500,
) -> Locator:

    if timeout_ms <= 0:
        raise ValueError("timeout_ms must be positive")

    path = Path(csv_path)

    rows = _read(path)

    page.goto(url)

    def matches(row):
        return (
            row["url"] == url
            and row["element_name"] == element_name
        )

    # Try already stored locators from CSV
    for row in rows:

        if not matches(row):
            continue

        try:
            candidate = _locator(
                page,
                row["kind"],
                row["value"]
            )

        except ValueError:
            continue

        if _works(candidate, timeout_ms):
            return candidate

    # No stored locator worked.
    # Use AgentQL to find the element.

    found = get_agentql_locator(page, prompt, 30000)

    if found is None or not _works(found, timeout_ms):
        raise LookupError(
            f"Prompt did not find one visible element: {element_name}"
        )

# 1. Generate possible static selectors from AgentQL element
    locators = _locator_attributes_css(
        found,
        timeout_ms
    )

    # 2. Validate selectors on the original website
    locators = Validation_strategy_same_site(
        page=page,
        found=found,
        locators=locators,
        timeout=timeout_ms
    )

    if not locators:
        raise LookupError(
            f"No selector passed validation on original site: {element_name}"
        )

    # 3. Validate surviving selectors on another website
    locators = validation_strategy_another_site(
        page=page,
        locators=locators,
        prompt=prompt,
        website=url_2,
        timeout=timeout_ms
    )

    if not locators:
        raise LookupError(
            f"No selector passed validation on another site: {element_name}"
        )

    # 4. Remove old selectors for this URL + element
    rows = [
        row
        for row in rows
        if not matches(row)
    ]

    # 5. Add newly validated selectors in their current order
    for selector in locators:
        rows.append(
            {
                "url": url,
                "element_name": element_name,
                "kind": "css",
                "value": selector,
            }
        )

    # 6. Save selectors to CSV
    path.parent.mkdir(
        parents=True,
        exist_ok=True
    )

    with path.open(
        "w",
        newline="",
        encoding="utf-8"
    ) as stream:

        writer = csv.DictWriter(
            stream,
            fieldnames=FIELDS
        )

        writer.writeheader()
        writer.writerows(rows)

    # validation_strategy_another_site changed the current page.
    # Return to the original website before returning its locator.
    page.goto(url)

    return page.locator(locators[0])

def Validation_strategy_same_site(
    page: Page,
    found: Locator,
    locators: list[str],
    timeout: int
) -> list[str]:

    working_locators = []

    target = found.element_handle(timeout=timeout)

    for selector in locators:
        candidate = page.locator(selector)

        if candidate.count() == 0:
            continue

        for i in range(candidate.count()):
            same_element = candidate.nth(i).evaluate(
                "(el, target) => el === target",
                target
            )

            if same_element:
                working_locators.append(selector)
                break

    target.dispose()

    return working_locators

#this function get new website url if not exist, get locator form new website by AgentQL to compare,
def validation_strategy_another_site(
    page: Page,
    locators: list[str],
    prompt: str,
    website: str | None = None,
    timeout: int = 1500
) -> list[str]:

    from urllib.parse import urlparse

    if website is None:
        website = input(
            "Please enter URL of website to test: "
        ).strip()

    parsed_url = urlparse(website)

    if parsed_url.scheme not in ("http", "https") or not parsed_url.netloc:
        raise ValueError(f"Invalid URL: {website}")

    page.goto(
        website,
        wait_until="domcontentloaded"
    )

    found = get_agentql_locator(
        page=page,
        prompt=prompt,
        timeout=timeout
    )

    return Validation_strategy_same_site(
        page,
        found,
        locators,
    30000
    )


@pytest.fixture(scope="session")
def playwright_instance():
    from playwright.sync_api import sync_playwright

    playwright = sync_playwright().start()

    yield playwright

    playwright.stop()


@pytest.fixture(scope="session")
def browser(playwright_instance):
    browser = playwright_instance.chromium.launch(
        headless=False
    )

    yield browser

    browser.close()


@pytest.fixture
def page(browser):
    context = browser.new_context()

    page = context.new_page()

    yield page

    context.close()


@pytest.fixture
def job_title_locator(page):
    page.set_content(
        """
        <html>
            <body>
                <h1
                    data-scroll-id="job-title"
                    data-test="text-positionName"
                    class="offer-view_oheatec"
                    tf623_id="147"
                >
                    QA Engineer
                </h1>
            </body>
        </html>
        """
    )

    return page.locator(
        'h1[data-scroll-id="job-title"]'
        '[data-test="text-positionName"]'
    )

@pytest.fixture
def page(browser):
    context = browser.new_context()
    page = context.new_page()

    yield page

    context.close()

@pytest.fixture
def test_page(page):
    page.set_content("""
        <html>
            <body>
                <h1
                    data-scroll-id="job-title"
                    data-test="text-positionName"
                    class="offer-view_oheatec"
                    tf623_id="147"
                >
                    QA Engineer
                </h1>
            </body>
        </html>
    """)
    return page

@pytest.fixture
def job_title_locator(test_page):


    return test_page.locator(
        'h1[data-scroll-id="job-title"][data-test="text-positionName"]'
    )

def test_job_title(job_title_locator):
    result = _locator_attributes_css(job_title_locator, 320000)
    print(result)

def static_substitute_of_get_by_propmpt(self, *args, **kwargs):
    locator_argument_for_pracuj_pl_TITLE_test = 'h1[data-scroll-id="job-title"][data-test="text-positionName"]'
    return self.locator(locator_argument_for_pracuj_pl_TITLE_test)

#This function should swap AgentQL version with static call of function
@pytest.fixture
def monkeypathing_function(monkeypatch):
    monkeypatch.setattr(
        AgentQLPage,
        "get_by_prompt",
        static_substitute_of_get_by_propmpt
    )

def test_Locator_swaping(job_title_locator, test_page, monkeypathing_function):

    locators = Validation_strategy_same_site(
        page=test_page,
        found=job_title_locator,
        locators=_locator_attributes_css(job_title_locator, 320000),
        timeout=350000
    )


    working_locators = validation_strategy_another_site(
        page=test_page,
        locators=locators,
        prompt="Find on gien vebiste tilte of the work in the advertissement",
        website="https://www.pracuj.pl/praca/qa-engineer-krakow,oferta,1005048242?sug=oferta_bottom_bd_5",
        timeout=1500
    )

    assert len(working_locators) > len(locators)

