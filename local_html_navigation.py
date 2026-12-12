
"""Save a native Chrome page with Ctrl+S before navigating to a local snapshot."""

from contextlib import ExitStack, contextmanager
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import time
from unittest.mock import patch
from uuid import uuid4


CHROME_EXECUTABLE = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
PAGE_LOAD_SECONDS = 20
SAVE_TIMEOUT_SECONDS = 60
SNAPSHOT_PATH = Path(__file__).resolve().parent / "test_page_snapshot.html"
SINGLE_FILE_EXECUTABLE = Path(__file__).resolve().parent / "tools" / "single-file.exe"


def _wait_for_saved_file(path, timeout=SAVE_TIMEOUT_SECONDS):
    deadline = time.monotonic() + timeout
    previous = None
    stable_since = None
    while time.monotonic() < deadline:
        if path.exists():
            stat = path.stat()
            current = (stat.st_size, stat.st_mtime_ns)
            if stat.st_size and current == previous:
                if stable_since is not None and time.monotonic() - stable_since >= 2:
                    return
            else:
                stable_since = time.monotonic()
            previous = current
        time.sleep(0.25)
    raise TimeoutError(f"Chrome did not finish saving HTML to {path}")

#function with feedback from process
def save_native_chrome_snapshot(url, snapshot_path):
    """Open ordinary Chrome, wait, and use its native Save As dialog.

    No WebDriver/CDP connection is made to Chrome. An unlocked Windows
    desktop is required; this function brings Chrome and Save As to the front.
    """
    from pywinauto import Desktop

    if not CHROME_EXECUTABLE.is_file():
        raise FileNotFoundError(f"Set CHROME_EXECUTABLE to your Chrome executable: {CHROME_EXECUTABLE}")
    snapshot_path = Path(snapshot_path).resolve()
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    # A fresh name avoids overwrite prompts and keeps a previous snapshot intact
    # on failure. Chrome's companion asset folder stays beside the final HTML.
    capture_path = snapshot_path.parent / f"chrome_capture_{uuid4().hex}.html"
    desktop = Desktop(backend="win32")
    existing = {window.handle for window in desktop.windows(class_name="Chrome_WidgetWin_1")}
    subprocess.Popen([str(CHROME_EXECUTABLE), "--new-window", url])
    deadline = time.monotonic() + 30
    window = None
    while time.monotonic() < deadline:
        candidates = [
            candidate for candidate in desktop.windows(class_name="Chrome_WidgetWin_1")
            if candidate.handle not in existing
        ]
        if len(candidates) == 1:
            window = candidates[0]
            break
        if len(candidates) > 1:
            raise RuntimeError("More than one new Chrome window appeared; cannot select the capture window.")
        time.sleep(0.25)
    if window is None:
        raise TimeoutError("The native Chrome window did not appear.")

    time.sleep(PAGE_LOAD_SECONDS)
    window.set_focus()
    window.type_keys("^s")
    dialog = desktop.window(
        class_name="#32770",
        title_re=r"(?i)^(Save As|Zapisz jako|Zapisywanie jako)$",
        process=window.process_id()
    )
    dialog.wait("visible enabled", timeout=15)
    dialog.child_window(control_id=1001, class_name="Edit").set_edit_text(str(capture_path))
    dialog.child_window(control_id=1, class_name="Button").click()
    dialog.wait_not("visible", timeout=SAVE_TIMEOUT_SECONDS)
    _wait_for_saved_file(capture_path)
    capture_path.replace(snapshot_path)
    # Leave the user's native browser window open; never terminate Chrome.

#Simpleiest function awithout feedback from process
def save_native_chrome_snapshot_2(url, snapshot_path):
    import pyautogui

    snapshot_path = Path(snapshot_path).resolve()
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    if snapshot_path.suffix.lower() not in (".html", ".htm"):
        raise ValueError("The snapshot path must end in .html or .htm")
    partial_path = snapshot_path.with_name(snapshot_path.name + ".crdownload")

    for attempt in range(4):  # Initial attempt + three retries.
        try:
            old_stamp = snapshot_path.stat().st_mtime_ns if snapshot_path.exists() else None
            subprocess.Popen([str(CHROME_EXECUTABLE), "--new-window", url])
            time.sleep(5)
            pyautogui.hotkey("ctrl", "s")
            time.sleep(5)
            pyautogui.hotkey("ctrl", "a")
            pyautogui.write(str(snapshot_path), interval=0.01)
            pyautogui.press("enter")
            deadline = time.monotonic() + SAVE_TIMEOUT_SECONDS
            if old_stamp is not None:
                time.sleep(5)
                pyautogui.press("left")
                pyautogui.press("enter")

            previous, stable_since = None, None
            while time.monotonic() < deadline:
                if snapshot_path.is_file() and not partial_path.exists():
                    stat = snapshot_path.stat()
                    current = (stat.st_size, stat.st_mtime_ns)
                    if stat.st_size > 0 and stat.st_mtime_ns != old_stamp:
                        if current != previous:
                            previous, stable_since = current, time.monotonic()
                        elif time.monotonic() - stable_since >= 5:
                            return snapshot_path
                    else:
                        previous, stable_since = None, None
                else:
                    previous, stable_since = None, None
                time.sleep(0.5)
            raise TimeoutError(f"Snapshot was not saved within {SAVE_TIMEOUT_SECONDS}s")
        except pyautogui.FailSafeException:
            raise  # Respect the user's emergency mouse-corner stop.
        except (OSError, pyautogui.PyAutoGUIException) as error:
            if attempt == 3:
                raise TimeoutError("Chrome snapshot failed after 4 attempts") from error

#It was intended to work with github project https://github.com/gildas-lormeau/single-file-cli
def save_native_chrome_snapshot_3(url, snapshot_path):
    """Save with the SingleFile CLI release executable (no desktop keystrokes)."""
    snapshot_path = Path(snapshot_path).resolve()
    if snapshot_path.suffix.lower() not in (".html", ".htm"):
        raise ValueError("The snapshot path must end in .html or .htm")
    for executable in (SINGLE_FILE_EXECUTABLE, CHROME_EXECUTABLE):
        if not executable.is_file():
            raise FileNotFoundError(f"Configure the executable path; file not found: {executable}")
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(SINGLE_FILE_EXECUTABLE), url, str(snapshot_path),
        f"--browser-executable-path={CHROME_EXECUTABLE}",
        f"--browser-wait-delay={PAGE_LOAD_SECONDS * 1000}",
        f"--browser-load-max-time={SAVE_TIMEOUT_SECONDS * 1000}",
        f"--browser-capture-max-time={SAVE_TIMEOUT_SECONDS * 1000}",
        "--browser-wait-until-fallback=false",
        "--compress-content=false",
    ]
    for attempt in range(4):
        try:
            snapshot_path.unlink(missing_ok=True)  # Never accept an old snapshot.
            subprocess.run(
                command, check=True, timeout=SAVE_TIMEOUT_SECONDS,
                capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            if not snapshot_path.is_file() or snapshot_path.stat().st_size == 0:
                raise OSError("SingleFile exited without producing a nonempty HTML file")
            return snapshot_path
        except (OSError, subprocess.SubprocessError) as error:
            snapshot_path.unlink(missing_ok=True)
            if attempt == 3:
                detail = getattr(error, "stderr", None) or str(error)
                raise RuntimeError(f"SingleFile failed after 4 attempts: {detail}") from error


@contextmanager
def local_html_navigation(page, snapshot_path=None, *, snapshot_saver=None):
    """Temporarily redirect a Playwright page to a snapshot of each requested URL.

    Native Chrome opens the caller's URL, then Playwright opens the snapshot.
    Other goto arguments are forwarded unchanged to Playwright.
    """
    with ExitStack() as stack:
        if snapshot_path is None:
            snapshot_path = Path(stack.enter_context(TemporaryDirectory())) / "snapshot.html"
        snapshot_path = Path(snapshot_path).resolve()
        snapshot_saver = snapshot_saver or save_native_chrome_snapshot_2
        original_goto = page.goto

        def goto_local_snapshot(url, *args, **kwargs):
            snapshot_saver(url, snapshot_path)
            return original_goto(snapshot_path.as_uri(), *args, **kwargs)

        with patch.object(page, "goto", goto_local_snapshot):
            yield page

def test_save_native_chrome_snapshot_2():
    save_native_chrome_snapshot_2("https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6", SNAPSHOT_PATH)

def test_save_native_chrome_snapshot():
    save_native_chrome_snapshot("https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6", SNAPSHOT_PATH)

def test_save_native_chrome_snapshot_3():
    save_native_chrome_snapshot_3("https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6", SNAPSHOT_PATH)
