"""Small synchronous CSV-backed locator fallback for Playwright and AgentQL."""

import atexit
import csv
from datetime import datetime, timezone
import logging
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

from filelock import FileLock
from playwright.sync_api import Error, Locator, Page

def validate_website_url(website: str) -> str:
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
        if fields not in (LEGACY_FIELDS, FIELDS, FIELDS + ("cache_key",)):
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
            fields = FIELDS + ("cache_key",) if any("cache_key" in row for row in rows) else FIELDS
            writer = csv.DictWriter(stream, fieldnames=fields)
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
        found = go_up_until_tag(found)
        logging.getLogger(__name__).debug("Resolved target via AgentQL")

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


def _locator_attributes_css(found, timeout):
    """Quote CSS strings without changing ordinary, previously cached values."""
    return found.evaluate(
        r"""
        el => {
            const quote = value => value.replace(/["\\\x00-\x1f\x7f]/g,
                c => "\\" + c.codePointAt(0).toString(16) + " ");
            const tag = CSS.escape(el.localName);
            return el.getAttributeNames().map(name =>
                tag + '[' + CSS.escape(name) + '="' + quote(el.getAttribute(name)) + '"]'
            );
        }
        """,
        timeout=timeout,
    )


class MemoryCache:
    """Pass the same instance across calls to reuse selectors without disk I/O."""

    def __init__(self):
        self._rows = []
        self._lock = Lock()

    def clear(self):
        with self._lock:
            self._rows.clear()


class _CsvCache:
    def __init__(self, path):
        self.path = Path(path).absolute()
        self.pending = self.path.with_name(self.path.name + ".pending")
        self.lock = FileLock(str(self.path) + ".lock", timeout=15)

    def read(self):
        if self.pending.exists():
            _save_pending_csv(self.pending, self.path)
        return _read(self.path)

    def save(self, rows):
        _stage_csv(self.pending, rows)
        _save_pending_csv(self.pending, self.path)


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
    csv_path: str | Path | MemoryCache | None,
    element_name: str,
    prompt: str,
    *,
    timeout_ms: int = 1500,
    navigate: bool = True,
    cache_key: str | None = None,
    force_refresh: bool = False,
    cache_validator: Callable[[Locator], bool] | None = None,
    verification_navigation=nullcontext,
    resolver: LocatorResolver | None = None,
) -> Locator:
    """Find a locator on page, using resolver(page, prompt) on cache misses.

    Pass None for url_2 to skip cross-page verification. Without a custom
    resolver, recovery loads AgentQL when needed. Pass a MemoryCache instance
    or None instead of a CSV path for in-memory or disabled persistence.
    cache_key replaces the source URL for matching only. force_refresh skips
    cache hits. cache_validator can reject a visible but incorrect cached match.
    """

    if timeout_ms <= 0:
        raise ValueError("timeout_ms must be positive")

    if cache_key is not None and (not isinstance(cache_key, str) or not cache_key.strip()):
        raise ValueError("cache_key must be a non-empty string")

    memory = csv_path if isinstance(csv_path, MemoryCache) else None
    disk = _CsvCache(csv_path) if csv_path is not None and memory is None else None
    if disk:
        # Atomic replacement permits read-only lookups without creating a lock file.
        if disk.pending.exists():
            with disk.lock:
                rows = disk.read()
        else:
            rows = _read(disk.path)
    elif memory:
        with memory._lock:
            rows = memory._rows.copy()
    else:
        rows = []

    if navigate:
        page.goto(url)

    verification_url = url_2 or ""
    success = "VALID" if verification_url else "SINGLE_PAGE"

    def matches(row):
        return (
            row.get("cache_key", "") == (cache_key or "")
            and (cache_key is not None or row["url"] == url)
            and row["element_name"] == element_name
            and row["verification_url"] == verification_url
        )

    # Try already stored locators from CSV
    for row in ([] if force_refresh else rows):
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

        if _works(candidate, timeout_ms) and (
            cache_validator is None or cache_validator(candidate)
        ):
            return candidate

    # No stored locator worked.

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

    def refresh(rows):
        # Refresh only this page pair and field. Preserve first insertion times.
        previous = {
            row["value"]: row["added_at"] for row in rows
            if matches(row) and row["kind"] == "css"
        }
        updated = [row for row in rows if not matches(row)]
        now = datetime.now(timezone.utc).isoformat()
        accepted = set(locators)
        for selector in generated:
            updated.append({
                **({"cache_key": cache_key} if cache_key else {}),
                "url": url,
                "verification_url": verification_url,
                "element_name": element_name,
                "kind": "css",
                "value": selector,
                "validity": success if selector in accepted else "INVALID",
                "added_at": previous.get(selector) or now,
            })

        return updated

    # Re-read inside the write lock so other fields saved during recovery survive.
    if disk:
        disk.path.parent.mkdir(parents=True, exist_ok=True)
        with disk.lock:
            disk.save(refresh(disk.read()))
    elif memory:
        with memory._lock:
            memory._rows = refresh(memory._rows)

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
        timeout
    )
