"""Save a native Chrome page with Ctrl+S before navigating to a local snapshot."""

from contextlib import contextmanager
import os
from pathlib import Path
import subprocess
import time
from unittest.mock import patch
from uuid import uuid4


CHROME_EXECUTABLE = Path(os.environ.get("PROGRAMFILES", "C:/Program Files")) / "Google/Chrome/Application/chrome.exe"
PAGE_LOAD_SECONDS = 20
SAVE_TIMEOUT_SECONDS = 60
SNAPSHOT_PATH = Path(__file__).resolve().parent / "test_page_snapshot.html"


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

def save_native_chrome_snapshot_2(url, snapshot_path):
    import subprocess
    import time
    import pyautogui
    from pathlib import Path

    snapshot_path = Path(snapshot_path).resolve()
    snapshot_path.parent.mkdir(parents=True, exist_ok=True)

    # Open Chrome
    subprocess.Popen([str(CHROME_EXECUTABLE), "--new-window", url])
    time.sleep(5)

    # Open Save As
    pyautogui.hotkey("ctrl", "s")
    time.sleep(5)


    # Enter the destination path
    pyautogui.hotkey("ctrl", "a")
    pyautogui.write(str(snapshot_path), interval=0.1)
    pyautogui.press("enter")
    time.sleep(5)
    pyautogui.press("left")
    pyautogui.press("enter")

    # Wait for the file
    time.sleep(10)


    if not snapshot_path.is_file():
        raise FileNotFoundError(f"File does not exist: {snapshot_path}")

    if time.time() - snapshot_path.stat().st_mtime > 60:
        raise TimeoutError(f"File was not modified within the last minute: {snapshot_path}")

    return snapshot_path


@contextmanager
def local_html_navigation(page, snapshot_path=SNAPSHOT_PATH):
    """Patch an already wrapped AgentQL page; capture each requested URL.

    Native Chrome opens the caller's URL, then Playwright opens the snapshot.
    Other goto arguments are forwarded unchanged to Playwright.
    """
    snapshot_path = Path(snapshot_path).resolve()
    original_goto = page.goto

    def goto_local_snapshot(url, *args, **kwargs):
        save_native_chrome_snapshot_2(url, snapshot_path)
        return original_goto(snapshot_path.as_uri(), *args, **kwargs)

    with patch.object(page, "goto", goto_local_snapshot):
        yield page

def test_save_native_chrome_snapshot_2():
    save_native_chrome_snapshot_2("https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6", SNAPSHOT_PATH)

def test_save_native_chrome_snapshot():
    save_native_chrome_snapshot("https://www.pracuj.pl/praca/senior-qa-manual-tester-wroclaw,oferta,1005047745?sug=oferta_bottom_bd_6", SNAPSHOT_PATH)

