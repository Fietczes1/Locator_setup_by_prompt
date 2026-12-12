"""Small synchronous CSV-backed locator fallback for Playwright and AgentQL."""

import atexit
import csv
from datetime import datetime, timezone
import json
import os
import subprocess
import sys
import warnings
from collections.abc import Callable
from contextlib import nullcontext
from pathlib import Path
from tempfile import NamedTemporaryFile
from threading import Lock
from urllib.parse import urlparse
from urllib.request import url2pathname

import pytest
from playwright.sync_api import Error, Locator, Page

def validate_website_url(website: str) -> str:
    from pathlib import Path
    from urllib.parse import urlparse
    from urllib.request import url2pathname

    local_path = Path(website).expanduser()

    if local_path.is_file() and local_path.suffix.lower() in (".html", ".htm"):
        website = local_path.resolve().as_uri()

    parsed_url = urlparse(website)

    if parsed_url.scheme in ("http", "https"):
        if not parsed_url.netloc:
            raise ValueError(f"Invalid URL: {website}")

    elif parsed_url.scheme == "file":
        if parsed_url.netloc not in ("", "localhost"):
            raise ValueError(f"Only local files are allowed: {website}")

        file_path = Path(url2pathname(parsed_url.path))

        if not file_path.is_file() or file_path.suffix.lower() not in (".html", ".htm"):
            raise ValueError(f"Invalid HTML file: {website}")

    else:
        raise ValueError(f"Invalid URL or HTML file: {website}")

    return website

def go_up_until_tag(locator, not_allowed_tags=(    "span",
    "strong",
    "b",
    "em",
    "small",
    "label",
    "i",
    "svg",
    "path",
    "img")):
    current = locator

    for _ in range(10):
        tag = current.evaluate("el => el.tagName.toLowerCase()")

        if tag not in not_allowed_tags:
            return current

        current = current.locator("..")

    return locator

LocatorResolver = Callable[[Page, str], Locator | None]

LEGACY_FIELDS = ("url", "element_name", "kind", "value")
FIELDS = ("url", "verification_url", "element_name", "kind", "value", "validity", "added_at")
_save_worker = None
_save_worker_lock = Lock()


def _read(path):
    if not path.exists():
        return []

    if path.stat().st_size == 0:
        return []

    with path.open(newline="", encoding="utf-8-sig") as stream:
        reader = csv.DictReader(stream)

        fields = tuple(reader.fieldnames or ())
        if fields not in (LEGACY_FIELDS, FIELDS):
            raise ValueError(
                f"CSV must have these columns: {','.join(FIELDS)}"
            )

        rows = list(reader)

    if any(
        set(row) != set(fields) or None in row.values()
        for row in rows
    ):
        raise ValueError("CSV contains an incomplete or malformed row")

    if fields == LEGACY_FIELDS:
        for row in rows:
            row.update(verification_url="", validity="UNKNOWN", added_at="")
    return rows


def _stage_csv(pending_path, rows):
    pending_path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = None
    try:
        with NamedTemporaryFile(
            mode="w",
            newline="",
            encoding="utf-8",
            dir=pending_path.parent,
            prefix=f"{pending_path.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            writer = csv.DictWriter(stream, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows(rows)
            stream.flush()
            os.fsync(stream.fileno())
        # Publish only a complete CSV and preserve an existing pending update.
        if os.name == "nt":
            temporary_path.rename(pending_path)
        else:
            os.link(temporary_path, pending_path)
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)


def _close_save_worker():
    global _save_worker
    if _save_worker is not None:
        _save_worker.stdin.close()
        _save_worker.wait()
        _save_worker.stdout.close()
        _save_worker = None


atexit.register(_close_save_worker)


def _save_pending_csv(pending_path, path):
    global _save_worker
    with _save_worker_lock:
        try:
            if _save_worker is None or _save_worker.poll() is not None:
                _close_save_worker()
                _save_worker = subprocess.Popen(
                    [sys.executable, str(Path(__file__).with_name("csv_save_worker.py"))],
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    encoding="ascii",
                )
            request = json.dumps([str(pending_path), str(path)])
            _save_worker.stdin.write(f"{request}\n")
            _save_worker.stdin.flush()
            response = _save_worker.stdout.readline()
        except OSError as error:
            raise OSError(f"Could not save {path} from {pending_path}") from error

    if not response:
        raise OSError(f"CSV save worker exited while saving {path} from {pending_path}")
    failure = json.loads(response)
    if failure is not None:
        message = f"Could not save from {pending_path}: {failure['message']}"
        raise OSError(failure["errno"], message, str(path))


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

def get_common_ancestor_locator(
    found: Locator,
    timeout: int = 1500
) -> Locator | None:
    """
    Returns:
    - Original Locator if exactly one valid element is found.
    - Lowest common ancestor if multiple elements share the same DOM depth.
    - None if validation fails or no acceptable ancestor exists.

    Excludes <body> and <html> as common ancestors.
    """

    if found is None:
        return None

    count = found.count()

    if count == 0:
        return None

    if count == 1:
        return found if _works(found, timeout) else None

    levels_up = found.evaluate_all(
        """
        elements => {

            function getDepth(el) {
                let depth = 0;

                while (el) {
                    depth++;
                    el = el.parentElement;
                }

                return depth;
            }

            // Verify that all elements are at the same DOM depth
            const firstDepth = getDepth(elements[0]);

            const sameLevel = elements.every(
                el => getDepth(el) === firstDepth
            );

            if (!sameLevel) {
                return -1;
            }

            // Start from the parent of the first element
            let ancestor = elements[0].parentElement;
            let levels = 1;

            // Search upward for the lowest common ancestor
            while (
                ancestor &&
                ancestor !== document.body &&
                ancestor !== document.documentElement
            ) {

                const containsAll = elements.every(
                    el => ancestor.contains(el)
                );

                if (containsAll) {
                    return levels;
                }

                ancestor = ancestor.parentElement;
                levels++;
            }

            return -1;
        }
        """
    )

    if levels_up < 0:
        return None

    # Move from the first matched element to the common ancestor
    ancestor_locator = found.first

    for _ in range(levels_up):
        ancestor_locator = ancestor_locator.locator("xpath=..")

    # # Validate uniqueness and visibility
    # if not _works(ancestor_locator, timeout):
    #     return None

    return ancestor_locator

def get_agentql_locator(
    page: Page,
    prompt: str,
    timeout: int = 30000,
) -> Locator:
    """Resolve a prompt with the optional AgentQL integration."""

    if not callable(getattr(page, "get_by_prompt", None)):
        try:
            import agentql
        except ModuleNotFoundError as error:
            if error.name != "agentql":
                raise
            raise RuntimeError(
                "Locator recovery requires AgentQL or a custom resolver. "
                "Install agentql or pass resolver=."
            ) from error
        page = agentql.wrap(page)

    found = page.get_by_prompt(prompt)

    if found is not None and found.count() > 1:
        found = get_common_ancestor_locator(found)
    if found is not None:
        original = found
        found = go_up_until_tag(found)
        with open("AI_result.csv", mode="a", encoding="utf-8") as stream:
            stream.write(f"{original}\n{found}\n")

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


def _new_verification_page(page: Page) -> Page:
    context = page.context
    try:
        return context.new_page()
    except Error as error:
        # Pages made with Browser.new_page() own a single-page context.
        if error.message != "Please use browser.new_context()" or context.browser is None:
            raise
        return context.browser.new_page()


def find_element(
    page: Page,
    url: str,
    url_2: str | None,
    csv_path: str | Path,
    element_name: str,
    prompt: str,
    *,
    timeout_ms: int = 1500,
    navigate: bool = True,
    verification_navigation=nullcontext,
    resolver: LocatorResolver | None = None,
) -> Locator:
    """Find a locator on page, using resolver(page, prompt) on cache misses.

    Pass None for url_2 to skip cross-page verification. Without a custom
    resolver, recovery loads AgentQL when needed.
    """

    if timeout_ms <= 0:
        raise ValueError("timeout_ms must be positive")

    path = Path(csv_path).absolute()
    pending_path = path.with_name(f"{path.name}.pending")
    if pending_path.exists():
        _save_pending_csv(pending_path, path)

    rows = _read(path)

    if navigate:
        page.goto(url)

    verification_url = url_2 or ""
    success = "VALID" if verification_url else "SINGLE_PAGE"

    def matches(row):
        return (
            row["url"] == url
            and row["element_name"] == element_name
            and row["verification_url"] == verification_url
        )

    # Try already stored locators from CSV
    for row in rows:

        if not matches(row):
            continue
        if row["validity"] != success and not (
            not verification_url and row["validity"] == "UNKNOWN"
        ):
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

    found = get_agentql_locator(page, prompt) if resolver is None else resolver(page, prompt)

    if found is None or not _works(found, timeout_ms):
        raise LookupError(
            f"Prompt did not find one visible element: {element_name}"
        )

    # 1. Generate possible static selectors from AgentQL element
    generated = _locator_attributes_css(
        found,
        timeout_ms
    )

    if not generated:
        warnings.warn(f"No reusable selector found for {element_name}", stacklevel=2)
        return found

    # Keep rejected candidates for the CSV, but never return them.
    locators = Validation_strategy_same_site(
        page=page,
        found=found,
        locators=generated,
        timeout=timeout_ms
    )

    if locators and verification_url:
        verification_page = _new_verification_page(page)
        try:
            with verification_navigation(verification_page):
                locators = validation_strategy_another_site(
                    page=verification_page,
                    locators=locators,
                    prompt=prompt,
                    website=url_2,
                    timeout=timeout_ms,
                    resolver=resolver,
                )
        finally:
            verification_page.close()

    # Refresh only this page pair and field. Preserve first insertion times.
    previous = {
        row["value"]: row["added_at"] for row in rows
        if matches(row) and row["kind"] == "css"
    }
    rows = [row for row in rows if not matches(row)]
    now = datetime.now(timezone.utc).isoformat()
    accepted = set(locators)
    for selector in generated:
        rows.append({
            "url": url,
            "verification_url": verification_url,
            "element_name": element_name,
            "kind": "css",
            "value": selector,
            "validity": success if selector in accepted else "INVALID",
            "added_at": previous.get(selector) or now,
        })

    _stage_csv(pending_path, rows)
    _save_pending_csv(pending_path, path)

    if not locators:
        warnings.warn(f"No reusable selector found for {element_name}", stacklevel=2)
        return found
    return page.locator(locators[0])

def Validation_strategy_same_site(
    page: Page,
    found: Locator,
    locators: list[str],
    timeout: int
) -> list[str]:

    working_locators = []

    target = found.element_handle(timeout=timeout)

    try:
        for selector in locators:
            candidate = page.locator(selector)
            try:
                if candidate.count() == 1 and candidate.evaluate(
                    "(el, target) => el === target", target, timeout=timeout
                ):
                    working_locators.append(selector)
            except Error:
                continue
    finally:
        target.dispose()

    return working_locators

#this function get new website url if not exist, get locator form new website by AgentQL to compare,
def validation_strategy_another_site(
    page: Page,
    locators: list[str],
    prompt: str,
    website: str | None = None,
    timeout: int = 1500,
    *,
    resolver: LocatorResolver | None = None,
) -> list[str]:

    website = validate_website_url(website)

    page.goto(
        website,
        wait_until="domcontentloaded"
    )

    found = (
        get_agentql_locator(page, prompt, timeout)
        if resolver is None else resolver(page, prompt)
    )
    if found is None or not _works(found, timeout):
        raise LookupError(f"Verification prompt did not find one visible element: {prompt}")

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
    from agentql.ext.playwright.sync_api import Page as AgentQLPage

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

@pytest.fixture
def test_validation_strategy_another_site(
    monkeypatch,page
):
    def test_id_generator():
        while True:
            yield "1"
            yield "2"

    ids = test_id_generator()

    def fake_locator_get_by_prompt(self, *args, **kwargs):
        return self.get_by_test_id(next(ids))

    if not callable(getattr(page, "get_by_prompt", None)):
        import agentql

    wrapped_page = agentql.wrap(page)

    monkeypatch.setattr(
        type(wrapped_page),
        "get_by_prompt",
        fake_locator_get_by_prompt
    )

    return wrapped_page

@pytest.mark.parametrize(
    "url_1, url_2",[
        (
        r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test.html",
        r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test2.html"
    ),
        (
        r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test2.html",
        r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test.html"
    )]
)

#This test shoud prove that even when AI engine will miss then algorith will found proper box to hget text to analyzis
def test_test_validation_strategy_another_site(test_validation_strategy_another_site,url_1, url_2):
    result = find_element(
            test_validation_strategy_another_site,
            url_1,
            url_2,
            "test_CSV_url_comparision.csv",
            "Example_locator",
            "Prompt_placeholder",
           timeout_ms = 30000
    )
    assert result.count() > 0

@pytest.mark.parametrize(
    "url_1, url_2", [
        (
                r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test.html",
                r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test2.html"
        ),
        (
                r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test2.html",
                r"C:\Users\Gaming PC\PycharmProjects\Locators_attribute_getter\tests\playwright_locator_test.html"
        )]
)

def test_get_common_ancestor_locator(page, url_1, url_2):

    from itertools import combinations

    page.goto(url_1)
    result_1 = get_common_ancestor_locator(page.get_by_test_id("1"))
    result_2 = get_common_ancestor_locator(page.get_by_test_id("2"))


    assert result_1.evaluate(
        "(el, target) => el === target",
         result_2.element_handle()
    )

    page.goto(url_2)

    result_3 = get_common_ancestor_locator(page.get_by_test_id("1"))
    result_4 = get_common_ancestor_locator(page.get_by_test_id("2"))

    assert result_3.evaluate(
        "(el, target) => el === target",
         result_4.element_handle()
    )


