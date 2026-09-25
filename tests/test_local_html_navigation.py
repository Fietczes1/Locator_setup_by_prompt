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


@pytest.mark.parametrize('failures', [0, 3, 4])
def test_simple_retry(tmp_path, monkeypatch, fake_clock, failures):
    import sys
    gui = Mock()
    gui.PyAutoGUIException = type('PyAutoGUIException', (Exception,), {})
    gui.FailSafeException = type('FailSafeException', (Exception,), {})
    monkeypatch.setitem(sys.modules, 'pyautogui', gui)
    path = tmp_path / 'snapshot.html'
    calls = []
    def launch(*args):
        calls.append(args)
        if len(calls) <= failures:
            raise OSError('Chrome failed to launch')
    monkeypatch.setattr(navigation.subprocess, 'Popen', launch)
    gui.write.side_effect = lambda *args, **kwargs: path.write_text('saved HTML', encoding='utf-8')
    if failures == 4:
        with pytest.raises(TimeoutError, match='after 4 attempts'):
            navigation.save_native_chrome_snapshot_2('https://example.test', path)
    else:
        assert navigation.save_native_chrome_snapshot_2('https://example.test', path) == path
    assert len(calls) == min(failures + 1, 4)


@pytest.mark.parametrize('partial', [False, True])
def test_stale_or_partial_file_is_not_success(tmp_path, monkeypatch, fake_clock, partial):
    import sys
    gui = Mock()
    gui.PyAutoGUIException = type('PyAutoGUIException', (Exception,), {})
    gui.FailSafeException = type('FailSafeException', (Exception,), {})
    monkeypatch.setitem(sys.modules, 'pyautogui', gui)
    launch = Mock()
    monkeypatch.setattr(navigation.subprocess, 'Popen', launch)
    path = tmp_path / 'snapshot.html'
    path.write_text('old snapshot', encoding='utf-8')
    if partial:
        path.with_name(path.name + '.crdownload').write_text('unfinished', encoding='utf-8')
        gui.write.side_effect = lambda *args, **kwargs: path.write_text('new HTML', encoding='utf-8')
    with pytest.raises(TimeoutError, match='after 4 attempts'):
        navigation.save_native_chrome_snapshot_2('https://example.test', path)
    assert launch.call_count == 4
    assert fake_clock[0] == 4 * (10 + navigation.SAVE_TIMEOUT_SECONDS)

@pytest.mark.parametrize('failures', [0, 3, 4])
def test_singlefile_retries_and_validates_output(tmp_path, monkeypatch, failures):
    cli = tmp_path / 'single-file.exe'
    chrome = tmp_path / 'chrome.exe'
    cli.touch()
    chrome.touch()
    monkeypatch.setattr(navigation, 'SINGLE_FILE_EXECUTABLE', cli)
    monkeypatch.setattr(navigation, 'CHROME_EXECUTABLE', chrome)
    path = tmp_path / 'snapshot.html'
    path.write_text('old snapshot', encoding='utf-8')
    attempts = []
    def run(command, **kwargs):
        assert not path.exists()
        assert command[:3] == [str(cli), 'https://example.test', str(path)]
        assert kwargs['timeout'] == 60
        assert kwargs['check'] is True
        attempts.append(command)
        if len(attempts) <= failures:
            path.write_text('partial', encoding='utf-8')
            raise navigation.subprocess.TimeoutExpired(command, 60)
        path.write_text('<html>SingleFile snapshot</html>', encoding='utf-8')
    monkeypatch.setattr(navigation.subprocess, 'run', run)
    if failures == 4:
        with pytest.raises(RuntimeError, match='after 4 attempts'):
            navigation.save_native_chrome_snapshot_3('https://example.test', path)
        assert not path.exists()
    else:
        assert navigation.save_native_chrome_snapshot_3('https://example.test', path) == path
    assert len(attempts) == min(failures + 1, 4)


def test_singlefile_rejects_empty_output(tmp_path, monkeypatch):
    executable = tmp_path / 'tool.exe'
    executable.touch()
    monkeypatch.setattr(navigation, 'SINGLE_FILE_EXECUTABLE', executable)
    monkeypatch.setattr(navigation, 'CHROME_EXECUTABLE', executable)
    run = Mock()
    monkeypatch.setattr(navigation.subprocess, 'run', run)
    with pytest.raises(RuntimeError, match='nonempty HTML'):
        navigation.save_native_chrome_snapshot_3('https://example.test', tmp_path / 'snapshot.html')
    assert run.call_count == 4


def test_navigation_accepts_alternative_saver(tmp_path):
    saver = Mock()
    page = Mock()
    original_goto = page.goto
    path = tmp_path / 'snapshot.html'
    with navigation.local_html_navigation(page, path, snapshot_saver=saver):
        page.goto('https://example.test', timeout=1000)
    saver.assert_called_once_with('https://example.test', path)
    original_goto.assert_called_once_with(path.as_uri(), timeout=1000)
