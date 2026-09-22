from unittest.mock import Mock, call

import agentql
import pytest
from playwright.sync_api import sync_playwright

import local_html_navigation as navigation


@pytest.fixture
def snapshot_page():
    with sync_playwright() as pw:
        with pw.chromium.launch() as browser:
            yield agentql.wrap(browser.new_page())


def test_repeated_navigation_captures_each_url(snapshot_page, tmp_path, monkeypatch):
    path = tmp_path / "snapshot.html"
    capture = Mock(side_effect=lambda url, destination: destination.write_text(f'<h1>{url}</h1>', encoding='utf-8'))
    monkeypatch.setattr(navigation, 'save_native_chrome_snapshot_2', capture)
    original_goto = snapshot_page.goto
    with navigation.local_html_navigation(snapshot_page, path):
        for url in ('https://first.test', 'https://second.test'):
            snapshot_page.goto(url, wait_until='domcontentloaded')
            assert snapshot_page.url == path.as_uri()
            assert snapshot_page.locator('h1').inner_text() == url
    assert capture.call_count == 2
    assert capture.call_args_list == [call('https://first.test', path), call('https://second.test', path)]
    assert snapshot_page.goto == original_goto


def test_capture_failure_does_not_navigate(tmp_path, monkeypatch):
    path = tmp_path / 'snapshot.html'
    path.write_text('previous snapshot', encoding='utf-8')
    monkeypatch.setattr(navigation, 'save_native_chrome_snapshot_2', Mock(side_effect=TimeoutError('Save failed')))
    page = Mock()
    original_goto = page.goto
    with pytest.raises(TimeoutError, match='Save failed'):
        with navigation.local_html_navigation(page, path):
            page.goto('https://ignored.test')
    original_goto.assert_not_called()
    assert page.goto == original_goto
    assert path.read_text(encoding='utf-8') == 'previous snapshot'


def test_goto_options_and_response_are_preserved(tmp_path, monkeypatch):
    monkeypatch.setattr(navigation, 'save_native_chrome_snapshot_2', Mock())
    page = Mock()
    original_goto = page.goto
    path = tmp_path / 'snapshot.html'
    with navigation.local_html_navigation(page, path):
        response = page.goto('https://ignored.test', timeout=1234, wait_until='load', referer='https://referrer.test')
    original_goto.assert_called_once_with(path.as_uri(), timeout=1234, wait_until='load', referer='https://referrer.test')
    assert response is original_goto.return_value


def test_missing_save_times_out(tmp_path):
    with pytest.raises(TimeoutError, match='did not finish saving'):
        navigation._wait_for_saved_file(tmp_path / 'missing.html', timeout=0)

@pytest.fixture
def fake_clock(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr(navigation.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(navigation.time, 'sleep', lambda seconds: clock.__setitem__(0, clock[0] + seconds))
    return clock


def test_unconfirmed_unchanged_file_stalls_after_five_seconds(tmp_path, monkeypatch, fake_clock):
    path = tmp_path / 'snapshot.html'
    path.write_text('partial', encoding='utf-8')
    monkeypatch.setattr(navigation, '_snapshot_download_row', lambda *args: None)
    with pytest.raises(TimeoutError, match='stalled for 5s'):
        navigation._wait_for_chrome_save(Mock(), path, 0)
    assert fake_clock[0] == 5


def test_confirmed_save_succeeds_without_stall_delay(tmp_path, monkeypatch, fake_clock):
    path = tmp_path / 'snapshot.html'
    path.write_text('complete', encoding='utf-8')
    link = Mock()
    link.window_text.return_value = path.name
    link.is_enabled.return_value = True
    row = Mock()
    row.descendants.return_value = [link]
    monkeypatch.setattr(navigation, '_snapshot_download_row', lambda *args: row)
    navigation._wait_for_chrome_save(Mock(), path, 0)
    assert fake_clock[0] == 0


def test_growing_save_still_times_out_after_sixty_seconds(tmp_path, monkeypatch, fake_clock):
    path = tmp_path / 'snapshot.html'
    def progress(*args):
        path.write_text('x' * (int(fake_clock[0] * 4) + 1), encoding='utf-8')
        return None
    monkeypatch.setattr(navigation, '_snapshot_download_row', progress)
    with pytest.raises(TimeoutError, match='exceeded 60s'):
        navigation._wait_for_chrome_save(Mock(), path, 0)
    assert fake_clock[0] == 60


@pytest.mark.parametrize('succeeds', [False, True])
def test_native_save_retries_same_path(tmp_path, monkeypatch, fake_clock, succeeds):
    import pywinauto
    desktop = Mock()
    native = Mock(handle=123)
    desktop.windows.side_effect = [[], [native]]
    monkeypatch.setattr(pywinauto, 'Desktop', Mock(return_value=desktop))
    monkeypatch.setattr(navigation.subprocess, 'Popen', Mock())
    chrome = tmp_path / 'chrome.exe'
    chrome.touch()
    monkeypatch.setattr(navigation, 'CHROME_EXECUTABLE', chrome)
    cleanup = Mock()
    monkeypatch.setattr(navigation, '_clean_snapshot_download', cleanup)
    outcomes = [TimeoutError('stalled')] * 3 + ([None] if succeeds else [TimeoutError('stalled')])
    wait = Mock(side_effect=outcomes)
    monkeypatch.setattr(navigation, '_wait_for_chrome_save', wait)
    path = tmp_path / 'snapshot.html'
    if succeeds:
        assert navigation.save_native_chrome_snapshot_2('https://example.test', path) == path
    else:
        with pytest.raises(TimeoutError, match='after 4 attempts'):
            navigation.save_native_chrome_snapshot_2('https://example.test', path)
    assert wait.call_count == 4
    assert all(args.args[1] == path for args in wait.call_args_list)
    assert cleanup.call_count == (7 if succeeds else 8)
