"""Unit tests for the document logic in src/window.py.

src/window.py imports PyGObject, WebKit, pypandoc, weasyprint and the
suite-common meson subproject, none of which are importable in CI, so its
statements have no unit or end-to-end coverage. These tests load the real
module behind minimal stubs and drive the methods that decide window titles,
dirty tracking, save/export output and the close prompts, without a display.
"""

import importlib.util
import json
import sys
import tempfile
import types
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"


class FakeFile:
    def __init__(self, path):
        self._path = path

    def get_path(self):
        return self._path

    def get_basename(self):
        return self._path.rpartition("/")[2]


class FakePage:
    def __init__(self, title="Untitled Document", dirty=False, child=None):
        self.title = title
        self.dirty = dirty
        self.child = child
        self.closing_after_save = False

    def get_title(self):
        return self.title

    def set_title(self, title):
        self.title = title

    def get_needs_attention(self):
        return self.dirty

    def set_needs_attention(self, value):
        self.dirty = value

    def get_child(self):
        return self.child


class FakeWebview:
    def __init__(self, file=None, content="<p>hi</p>", fail_finish=False):
        self.file = file
        self.fresh = False
        self.terminated = False
        self.cursor_calls = []
        self.js = []
        self.content = content
        self.fail_finish = fail_finish
        self.callback = None

    def set_cursor(self, cursor):
        self.cursor_calls.append(cursor)

    def evaluate_javascript(self, code, length, a, b, c, callback=None, *rest):
        self.js.append(code)
        self.callback = callback

    def evaluate_javascript_finish(self, result):
        if self.fail_finish:
            raise RuntimeError("js failed")
        return types.SimpleNamespace(to_string=lambda: self.content)

    def terminate_web_process(self):
        self.terminated = True


class FakeTabView:
    def __init__(self, pages=()):
        self.pages = list(pages)
        self.selected = self.pages[0] if self.pages else None
        self.finished = []

    def get_selected_page(self):
        return self.selected

    def get_n_pages(self):
        return len(self.pages)

    def get_nth_page(self, i):
        return self.pages[i]

    def get_page(self, webview):
        for page in self.pages:
            if page.child is webview:
                return page
        return None

    def close_page_finish(self, page, confirm):
        self.finished.append((page, confirm))

    def close_page(self, page):
        self.pages.remove(page)


class FakeAlertDialog:
    instances = []

    def __init__(self):
        self.heading = None
        self.body = None
        self.responses = []
        self.chosen = None
        self.on_choose = None
        FakeAlertDialog.instances.append(self)

    def set_heading(self, heading):
        self.heading = heading

    def set_body(self, body):
        self.body = body

    def add_response(self, rid, label):
        self.responses.append(rid)

    def set_default_response(self, rid):
        pass

    def set_close_response(self, rid):
        pass

    def set_response_appearance(self, rid, appearance):
        pass

    def choose(self, parent, cancellable, callback):
        self.on_choose = callback

    def choose_finish(self, result):
        if isinstance(result, Exception):
            raise result
        return result


class FakeSuiteWindow:
    def __init__(self, *args, **kwargs):
        pass

    def toast(self, message, timeout=2):
        self.toasts.append(message)


class FakeConvert:
    def __init__(self):
        self.calls = []
        self.error = None

    def convert_text(self, content, ext, **kwargs):
        if self.error:
            raise self.error
        self.calls.append((content, ext, kwargs))


@pytest.fixture
def mod(monkeypatch):
    """Import src/window.py with its GTK, WebKit and suite-common deps stubbed."""
    FakeAlertDialog.instances = []
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args, **kwargs: None

    class Template:
        Child = staticmethod(lambda *a, **k: None)

        def __init__(self, **kwargs):
            pass

        def __call__(self, cls):
            return cls

    adw = types.SimpleNamespace(
        AlertDialog=FakeAlertDialog,
        ToolbarStyle=types.SimpleNamespace(RAISED="raised", FLAT="flat"),
        ResponseAppearance=types.SimpleNamespace(
            SUGGESTED="suggested", DESTRUCTIVE="destructive"
        ),
    )
    glib = types.SimpleNamespace(
        timeout_add=lambda ms, fn, *args: glib.timeouts.append((ms, fn, args)),
        timeouts=[],
    )
    gdk = types.SimpleNamespace(
        Cursor=types.SimpleNamespace(new_from_name=lambda n: "cursor:" + n)
    )
    repo = types.ModuleType("gi.repository")
    repo.Gdk = gdk
    repo.Gio = types.SimpleNamespace()
    repo.Adw = adw
    repo.Gtk = types.SimpleNamespace(Template=Template)
    repo.WebKit = types.SimpleNamespace()
    repo.GLib = glib
    gi.repository = repo

    suite_common = types.ModuleType("suite_common")
    suite_window = types.ModuleType("suite_common.window")
    suite_window.SuiteWindow = FakeSuiteWindow
    suite_common.window = suite_window

    pandoc = types.ModuleType("pypandoc")
    convert = FakeConvert()
    pandoc.convert_text = convert.convert_text
    weasy = types.ModuleType("weasyprint")

    stubs = {
        "gi": gi,
        "gi.repository": repo,
        "gi.repository.Gdk": gdk,
        "suite_common": suite_common,
        "suite_common.window": suite_window,
        "pypandoc": pandoc,
        "weasyprint": weasy,
    }
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)

    spec = importlib.util.spec_from_file_location(
        "_letters_window_under_test", SRC / "window.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module._convert = convert
    module._glib = glib
    return module


class _Recorder:
    def __init__(self, **attrs):
        self.__dict__.update(attrs)


@pytest.fixture
def win(mod):
    """A LettersWindow built without running __init__ (no GTK template)."""
    w = mod.LettersWindow.__new__(mod.LettersWindow)
    w.toasts = []
    w.titles = []
    w.set_title = w.titles.append
    w.errors = []
    w.show_error = lambda heading, body: w.errors.append((heading, body))
    w.tabview = FakeTabView()
    w.stack = _Recorder(visible=None, set_visible_child=lambda c: setattr(w.stack, "visible", c))
    w.statuspage = "statuspage"
    w.toolbar = _Recorder(visible=True, set_visible=lambda v: setattr(w.toolbar, "visible", v), get_visible=lambda: w.toolbar.visible)
    w.tbview = _Recorder(style=None, set_top_bar_style=lambda s: setattr(w.tbview, "style", s))
    w.closed = 0
    w.close = lambda: setattr(w, "closed", w.closed + 1)
    return w


def _page(win, **kwargs):
    view = FakeWebview(file=kwargs.pop("file", None))
    page = FakePage(child=view, **kwargs)
    win.tabview.pages.append(page)
    if win.tabview.selected is None:
        win.tabview.selected = page
    return page, view


# ---- update_title ----


def test_update_title_without_a_page_uses_app_name(win):
    win.update_title()
    assert win.titles == ["Letters"]


def test_update_title_clean_page(win):
    _page(win, title="Report.odt")
    win.update_title()
    assert win.titles == ["Report.odt - Letters"]


def test_update_title_dirty_page_is_starred(win):
    _page(win, title="Report.odt", dirty=True)
    win.update_title()
    assert win.titles == ["Report.odt (*) - Letters"]


# ---- JS to GTK sync ----


class _Msg:
    def __init__(self, text=None, payload=None):
        self._text = text
        self._payload = payload

    def to_string(self):
        return self._text

    def to_json(self, indent):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


@pytest.fixture
def toolbar_widgets(win):
    class Selectable:
        selected = None

        def set_selected(self, i):
            self.selected = i

    class Toggle:
        active = None

        def set_active(self, v):
            self.active = v

    win.styles_dropdown = Selectable()
    win.bold_button, win.italic_button, win.underline_button = Toggle(), Toggle(), Toggle()
    return win


@pytest.mark.parametrize(
    "style,index",
    [("p", 0), ("h1", 1), ("h3", 3), ("h6", 6), ("pre", 7), ("blockquote", 8)],
)
def test_style_from_js_selects_matching_dropdown_row(toolbar_widgets, style, index):
    toolbar_widgets.on_style_change_from_js(None, _Msg(style))
    assert toolbar_widgets.styles_dropdown.selected == index


def test_unknown_style_from_js_falls_back_to_paragraph(toolbar_widgets):
    toolbar_widgets.on_style_change_from_js(None, _Msg("h9"))
    assert toolbar_widgets.styles_dropdown.selected == 0


@pytest.mark.parametrize("empty", ["", None])
def test_empty_style_from_js_leaves_dropdown_alone(toolbar_widgets, empty):
    toolbar_widgets.on_style_change_from_js(None, _Msg(empty))
    assert toolbar_widgets.styles_dropdown.selected is None


def test_inline_styles_from_js_toggle_buttons(toolbar_widgets):
    msg = _Msg(payload=json.dumps({"bold": True, "italic": False, "underline": True}))
    toolbar_widgets.on_inline_style_change_from_js(None, msg)
    assert toolbar_widgets.bold_button.active is True
    assert toolbar_widgets.italic_button.active is False
    assert toolbar_widgets.underline_button.active is True


def test_inline_styles_missing_keys_default_to_off(toolbar_widgets):
    toolbar_widgets.on_inline_style_change_from_js(None, _Msg(payload="{}"))
    assert toolbar_widgets.bold_button.active is False
    assert toolbar_widgets.italic_button.active is False
    assert toolbar_widgets.underline_button.active is False


@pytest.mark.parametrize("payload", ["not json", RuntimeError("boom")])
def test_inline_styles_bad_payload_changes_nothing(toolbar_widgets, payload):
    toolbar_widgets.on_inline_style_change_from_js(None, _Msg(payload=payload))
    assert toolbar_widgets.bold_button.active is None


def test_style_dropdown_change_runs_matching_apply_style(win):
    view = FakeWebview()
    js = []
    win.run_js = lambda webview, code: js.append((webview, code))
    dropdown = _Recorder(
        get_model=lambda: [_Recorder(get_string=lambda: "Heading 2"), _Recorder(get_string=lambda: "Code")],
        get_selected=lambda: 1,
    )
    win.on_style_dropdown_changed(view, dropdown)
    assert js == [(view, "applyStyle('pre')")]


# ---- dirty tracking ----


def test_first_content_change_of_fresh_page_is_not_dirty(win):
    page, view = _page(win)
    view.fresh = True
    page.dirty = True
    win.on_content_changed(None, None, view)
    assert page.dirty is False
    assert view.fresh is False


def test_later_content_change_marks_page_dirty(win):
    page, view = _page(win, title="Doc")
    view.fresh = False
    win.on_content_changed(None, None, view)
    assert page.dirty is True
    assert win.titles == ["Doc (*) - Letters"]


# ---- busy cursor and word count ----


def test_busy_cursor_set_and_cleared(win):
    view = FakeWebview()
    win.set_busy_cursor(view, True)
    win.set_busy_cursor(view, False)
    assert view.cursor_calls == ["cursor:progress", None]


def test_busy_cursor_tolerates_missing_webview(win):
    win.set_busy_cursor(None, True)


def test_word_count_updates_label(win):
    labels = []
    win.word_count_label = _Recorder(set_label=labels.append)
    value = _Recorder(to_string=lambda: json.dumps({"words": 12, "chars": 80}))
    win._on_word_count(_Recorder(get_js_value=lambda: value))
    assert labels == ["12 words"]


def test_word_count_missing_words_key_shows_zero(win):
    labels = []
    win.word_count_label = _Recorder(set_label=labels.append)
    value = _Recorder(to_string=lambda: "{}")
    win._on_word_count(_Recorder(get_js_value=lambda: value))
    assert labels == ["0 words"]


@pytest.mark.parametrize("raw", ["", "not json"])
def test_word_count_ignores_empty_or_bad_payload(win, raw):
    labels = []
    win.word_count_label = _Recorder(set_label=labels.append)
    value = _Recorder(to_string=lambda: raw)
    win._on_word_count(_Recorder(get_js_value=lambda: value))
    assert labels == []


def test_update_word_count_needs_label_and_webview(win):
    assert win._update_word_count(None) is False
    view = FakeWebview()
    assert win._update_word_count(view) is False
    assert view.js == []


def test_update_word_count_requests_count_once(win):
    win.word_count_label = object()
    view = FakeWebview()
    assert win._update_word_count(view) is False
    assert view.js == ["JSON.stringify(formatting.wordCount())"]


def test_run_js_schedules_a_word_count_refresh(win, mod):
    page, view = _page(win)
    win.run_js(None, "formatting.bold()")
    assert view.js == ["formatting.bold()"]
    ms, fn, args = mod._glib.timeouts[0]
    assert ms == 300 and fn == win._update_word_count and args == (view,)


# ---- save ----


def test_save_skips_clean_page(win):
    page, view = _page(win)
    called = []
    win.save_out = called.append
    win.save(None)
    assert called == []


def test_save_without_any_page_is_noop(win):
    win.save_out = lambda v: pytest.fail("save_out must not run")
    win.save(None)


def test_save_existing_file_writes_straight_out(win):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/a.md"))
    called = []
    win.save_out = called.append
    win.save(None)
    assert called == [view]


def test_save_out_converts_by_file_extension_and_clears_dirty(win, mod):
    page, view = _page(win, title="a", dirty=True, file=FakeFile("/tmp/notes.md"))
    win.toast = lambda message, timeout=2: win.toasts.append(message)
    win.save_out(view)
    assert view.js == ["document.documentElement.outerHTML"]
    view.callback(view, "r")
    content, ext, kwargs = mod._convert.calls[0]
    assert (content, ext) == ("<p>hi</p>", "md")
    assert kwargs["outputfile"] == "/tmp/notes.md"
    assert page.dirty is False
    assert page.title == "notes.md"
    assert view.cursor_calls == ["cursor:progress", None]
    assert win.toasts == ["Document saved"]
    assert win.errors == []


def test_save_out_unknown_extension_falls_back_to_odt(win, mod):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/letter.xyz"))
    win.toast = lambda message, timeout=2: win.toasts.append(message)
    win.save_out(view)
    view.callback(view, "r")
    assert mod._convert.calls[0][1] == "odt"


def test_save_out_file_without_dot_falls_back_to_odt(win, mod):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/README"))
    win.toast = lambda message, timeout=2: win.toasts.append(message)
    win.save_out(view)
    view.callback(view, "r")
    assert mod._convert.calls[0][1] == "odt"


def test_save_out_closes_page_when_close_was_waiting_on_save(win, mod):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/a.txt"))
    page.closing_after_save = True
    win.toast = lambda message, timeout=2: win.toasts.append(message)
    win.save_out(view)
    view.callback(view, "r")
    assert win.tabview.finished == [(page, True)]
    assert view.terminated is True


def test_save_out_conversion_failure_keeps_page_dirty_and_open(win, mod):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/a.docx"))
    mod._convert.error = RuntimeError("pandoc missing")
    win.toast = lambda message, timeout=2: win.toasts.append(message)
    win.save_out(view)
    view.callback(view, "r")
    assert page.dirty is True
    assert win.toasts == []
    assert win.errors == [("Error Saving File", "pandoc missing")]
    assert win.tabview.finished == [(page, False)]
    assert view.cursor_calls == ["cursor:progress", None]


def test_save_out_js_failure_reports_error(win, mod):
    page, view = _page(win, dirty=True, file=FakeFile("/tmp/a.docx"))
    view.fail_finish = True
    win.save_out(view)
    view.callback(view, "r")
    assert win.errors == [("Error Saving File", "js failed")]
    assert win.tabview.finished == [(page, False)]
    assert mod._convert.calls == []


# ---- export ----


def test_export_out_js_failure_reports_error(win):
    page, view = _page(win)
    view.fail_finish = True
    win.export_out(view, FakeFile("/tmp/out.pdf"))
    view.callback(view, "r")
    assert win.errors == [("Error Exporting File", "js failed")]


def test_export_without_page_is_noop(win):
    win.export(None)
    assert win.errors == []


# ---- closing tabs and windows ----


def test_clean_page_closes_without_prompt_and_shows_status_when_last(win):
    page, view = _page(win)
    win.tabview.pages.clear()
    win.page_closing(win.tabview, page)
    assert win.tabview.finished == [(page, True)]
    assert view.terminated is True
    assert win.stack.visible == "statuspage"
    assert win.toolbar.visible is False
    assert win.tbview.style == "flat"
    assert FakeAlertDialog.instances == []


def test_clean_page_close_keeps_editor_when_other_tabs_remain(win):
    page, view = _page(win)
    _page(win)
    win.page_closing(win.tabview, page)
    assert win.stack.visible is None
    assert win.toolbar.visible is True


def test_dirty_page_close_is_deferred_behind_a_prompt(win):
    page, view = _page(win, title="Draft", dirty=True)
    assert win.page_closing(win.tabview, page) is True
    dialog = FakeAlertDialog.instances[0]
    assert dialog.responses == ["cancel", "discard", "save"]
    assert "Draft" in dialog.body
    assert win.tabview.finished == []


def test_dirty_page_cancel_keeps_page_open(win):
    page, view = _page(win, dirty=True)
    win.page_closing(win.tabview, page)
    FakeAlertDialog.instances[0].on_choose(None, "cancel")
    assert win.tabview.finished == [(page, False)]
    assert view.terminated is False


def test_dirty_page_discard_closes_and_terminates(win):
    page, view = _page(win, dirty=True)
    win.page_closing(win.tabview, page)
    FakeAlertDialog.instances[0].on_choose(None, "discard")
    assert win.tabview.finished == [(page, True)]
    assert view.terminated is True
    # one page left reports n_pages == 1 after the last close
    assert win.stack.visible == "statuspage"
    assert win.toolbar.visible is False


def test_dirty_page_save_defers_close_until_saved(win):
    page, view = _page(win, dirty=True)
    saved = []
    win.save = saved.append
    win.page_closing(win.tabview, page)
    FakeAlertDialog.instances[0].on_choose(None, "save")
    assert saved == [None]
    assert page.closing_after_save is True
    assert win.tabview.finished == []


def test_dirty_page_prompt_error_keeps_page_open(win):
    page, view = _page(win, dirty=True)
    win.page_closing(win.tabview, page)
    FakeAlertDialog.instances[0].on_choose(None, RuntimeError("dismissed"))
    assert win.tabview.finished == [(page, False)]


def test_close_window_allows_close_when_nothing_is_dirty(win):
    _page(win)
    assert win.close_window(win) is False
    assert FakeAlertDialog.instances == []


def test_close_window_force_close_skips_prompt(win):
    _page(win, dirty=True)
    win.FORCE_CLOSE = True
    assert win.close_window(win) is False
    assert FakeAlertDialog.instances == []


def test_close_window_lists_only_dirty_documents(win):
    _page(win, title="Clean")
    _page(win, title="Draft A", dirty=True)
    _page(win, title="Draft B", dirty=True)
    assert win.close_window(win) is True
    body = FakeAlertDialog.instances[0].body
    assert "• Draft A" in body and "• Draft B" in body
    assert "Clean" not in body


def test_close_window_discard_all_forces_close(win):
    _page(win, dirty=True)
    win.close_window(win)
    dialog = FakeAlertDialog.instances[0]
    dialog.on_choose(dialog, "discard")
    assert win.FORCE_CLOSE is True
    assert win.closed == 1


def test_close_window_cancel_keeps_window(win):
    _page(win, dirty=True)
    win.close_window(win)
    dialog = FakeAlertDialog.instances[0]
    dialog.on_choose(dialog, "cancel")
    assert win.closed == 0
    assert win.FORCE_CLOSE is False


def test_close_page_closes_selected_tab_when_pages_remain(win):
    page, _view = _page(win)
    win.close_page(None)
    assert page not in win.tabview.pages


def test_close_page_with_no_tabs_hides_toolbar_first(win):
    win.toolbar.visible = True
    win.close_page(None)
    assert win.toolbar.visible is False
    assert win.closed == 0


def test_close_page_with_no_tabs_and_hidden_toolbar_closes_window(win):
    removed = []
    win.get_application = lambda: _Recorder(remove_window=removed.append)
    win.toolbar.visible = False
    win.close_page(None)
    assert removed == [win] and win.closed == 1


class _UserContent:
    def register_script_message_handler(self, name):
        pass

    def connect(self, *args):
        pass


class _WebViewStub:
    def __init__(self):
        self.file = None
        self.html = None

    def get_settings(self):
        return None

    def get_user_content_manager(self):
        return _UserContent()

    def connect(self, *args):
        pass

    def set_cursor(self, cursor):
        pass

    def load_html(self, html):
        self.html = html


class _LoadedFile(FakeFile):
    def __init__(self, path, data):
        super().__init__(path)
        self.data = data

    def load_contents(self, cancellable):
        return True, self.data


@pytest.fixture
def temp_dir(monkeypatch, tmp_path):
    """Point tempfile at an empty directory so leaked copies are visible."""
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(tempfile, "tempdir", str(scratch))
    return scratch


@pytest.fixture
def new_view(win, mod, monkeypatch):
    monkeypatch.setattr(mod.WebKit, "WebView", _WebViewStub, raising=False)
    win._settings = None
    return win.new_webview


def test_pandoc_failure_removes_temp_copy(new_view, mod, monkeypatch, temp_dir):
    def boom(*args, **kwargs):
        raise RuntimeError("pandoc exploded")

    monkeypatch.setattr(sys.modules["pypandoc"], "convert_file", boom, raising=False)
    webview = new_view(_LoadedFile("/docs/report.docx", b"PK\x03\x04"))
    assert list(temp_dir.iterdir()) == []
    assert "Error loading file: pandoc exploded" in webview.html


def test_pandoc_success_removes_temp_copy(new_view, mod, monkeypatch, temp_dir):
    monkeypatch.setattr(
        sys.modules["pypandoc"],
        "convert_file",
        lambda path, fmt, **kwargs: "<p>converted</p>",
        raising=False,
    )
    webview = new_view(_LoadedFile("/docs/report.docx", b"PK\x03\x04"))
    assert list(temp_dir.iterdir()) == []
    assert webview.html == "<p>converted</p>"


def test_undecodable_html_leaves_no_temp_copy(new_view, temp_dir):
    new_view(_LoadedFile("/docs/page.html", b"\xff\xfe<p>x</p>"))
    assert list(temp_dir.iterdir()) == []


# ---- opening and creating documents ----


def _open_stubs(win):
    """Give the window a tabview that can append and a recording new_webview."""
    created = []

    def append(view):
        page = FakePage(child=view)
        win.tabview.pages.append(page)
        win.tabview.selected = win.tabview.selected or page
        return page

    def new_webview(file=None):
        view = FakeWebview(file=file)
        created.append(view)
        return view

    win.tabview.append = append
    win.new_webview = new_webview
    win.toolbar.visible = False
    return created


def test_new_file_adds_a_fresh_untitled_tab_and_shows_the_editor(win):
    created = _open_stubs(win)
    win.new_file()
    page = win.tabview.pages[0]
    assert page.get_title() == "Untitled Document"
    assert page.child is created[0]
    # a blank page must not prompt to save when closed unchanged
    assert created[0].fresh is True
    assert page.closing_after_save is False
    assert win.titles == ["Untitled Document - Letters"]
    assert win.toolbar.visible is True
    assert win.stack.visible is win.tabview
    assert win.tbview.style == "raised"


def test_open_files_opens_one_clean_tab_per_file(win):
    created = _open_stubs(win)
    files = [FakeFile("/home/u/a.odt"), FakeFile("/home/u/b.md")]
    win.open_files(files)
    assert [p.get_title() for p in win.tabview.pages] == ["a.odt", "b.md"]
    assert [v.file for v in created] == files
    assert all(v.fresh is False for v in created)
    assert all(p.get_needs_attention() is False for p in win.tabview.pages)
    assert win.toolbar.visible is True
    assert win.stack.visible is win.tabview
    assert win.tbview.style == "raised"
    assert win.titles == ["a.odt - Letters"]


class FakeFileDialog:
    last = None

    def __init__(self):
        self.result = None
        self.callback = None
        self.parent = None
        FakeFileDialog.last = self

    def open(self, parent, cancellable, callback, data):
        self.parent = parent
        self.callback = callback

    def open_finish(self, result):
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


@pytest.fixture
def open_win(win, mod, monkeypatch):
    monkeypatch.setattr(mod.Gtk, "FileDialog", FakeFileDialog, raising=False)
    FakeAlertDialog.instances = []
    win.created = _open_stubs(win)
    win.open(None)
    return win


def test_open_shows_a_file_dialog_parented_to_the_window(open_win):
    assert FakeFileDialog.last.parent is open_win
    assert open_win.tabview.pages == []


@pytest.mark.parametrize("name", ["a.docx", "a.odt", "a.txt", "a.md", "a.html"])
def test_open_callback_opens_supported_formats(open_win, name):
    dialog = FakeFileDialog.last
    dialog.result = FakeFile("/home/u/" + name)
    dialog.callback(dialog, "result")
    assert [p.get_title() for p in open_win.tabview.pages] == [name]
    assert open_win.created[0].fresh is False
    assert open_win.errors == []
    assert open_win.toolbar.visible is True
    assert open_win.stack.visible is open_win.tabview


@pytest.mark.parametrize("name", ["a.pdf", "a.rtf", "README"])
def test_open_callback_rejects_unsupported_formats(open_win, name):
    dialog = FakeFileDialog.last
    dialog.result = FakeFile("/home/u/" + name)
    dialog.callback(dialog, "result")
    assert open_win.tabview.pages == []
    assert open_win.created == []
    alert = FakeAlertDialog.instances[0]
    assert alert.heading == "Unsupported File Format"
    assert alert.responses == ["ok"]


def test_open_callback_reports_a_failed_dialog_or_conversion(open_win, capsys):
    dialog = FakeFileDialog.last
    dialog.result = RuntimeError("dismissed")
    dialog.callback(dialog, "result")
    assert open_win.errors == [("Error Opening File", "dismissed")]
    assert open_win.tabview.pages == []


# ---- load_changed ----


class _Settings:
    def __init__(self, font="", margin=16.0):
        self.font, self.margin = font, margin

    def get_string(self, key):
        assert key == "font"
        return self.font

    def get_double(self, key):
        assert key == "editor-margin"
        return self.margin


@pytest.fixture
def loader(win, mod, monkeypatch):
    sheets = []
    win.js = []
    win.run_js = lambda view, code: win.js.append(code)
    win._settings = _Settings(font="Cantarell")
    monkeypatch.setattr(
        mod.WebKit,
        "UserStyleSheet",
        lambda *args: sheets.append(args[0]) or args[0],
        raising=False,
    )
    monkeypatch.setattr(
        mod.Gtk,
        "Settings",
        types.SimpleNamespace(
            get_default=lambda: _Recorder(
                get_property=lambda name: "Adwaita Sans 11"
            )
        ),
        raising=False,
    )
    page, view = _page(win)
    view.get_user_content_manager = lambda: _Recorder(add_style_sheet=lambda s: None)
    win.sheets = sheets
    win.view, win.page = view, page
    return win


def test_load_changed_ignores_every_event_but_finished(loader):
    for event in (0, 1, 2):
        loader.load_changed(loader.view, event)
    assert loader.js == [] and loader.sheets == []


def test_load_changed_injects_editor_script_and_clears_dirty_flag(loader):
    loader.page.dirty = True
    loader.load_changed(loader.view, 3)
    editor = (SRC / "editor.js").read_text()
    assert loader.js[0] == "document.body.contentEditable = true;"
    assert loader.js[1] == editor
    assert loader.js[2] == 'loadCSS("styles.css")'
    assert "firstElem.focus()" in loader.js[3]
    assert len(loader.js) == 4
    assert loader.page.dirty is False


def test_load_changed_styles_page_with_settings_font_and_margin(loader):
    loader._settings = _Settings(font="Cantarell", margin=24.9)
    loader.load_changed(loader.view, 3)
    (sheet,) = loader.sheets
    assert 'font-family: "Cantarell"' in sheet
    assert "margin-left:24%" in sheet and "margin-right:24%" in sheet


def test_load_changed_falls_back_to_gtk_font_without_size(loader):
    loader._settings = _Settings(font="")
    loader.load_changed(loader.view, 3)
    assert 'font-family: "Adwaita Sans"' in loader.sheets[0]


def test_load_changed_without_settings_uses_default_margin(loader):
    loader._settings = None
    loader.load_changed(loader.view, 3)
    sheet = loader.sheets[0]
    assert 'font-family: "Adwaita Sans"' in sheet
    assert "margin-left:16%" in sheet


# ---- toolbar style dropdown and window size ----


@pytest.mark.parametrize(
    "label,tag",
    [("Paragraph", "p"), ("Heading 1", "h1"), ("Heading 6", "h6"),
     ("Code", "pre"), ("Quote", "blockquote")],
)
def test_style_dropdown_applies_the_matching_tag(win, label, tag):
    sent = []
    win.run_js = lambda view, code: sent.append(code)
    dropdown = _Recorder(get_model=lambda: [_Recorder(get_string=lambda: label)],
                         get_selected=lambda: 0)
    win.on_style_dropdown_changed("view", dropdown)
    assert sent == [f"applyStyle('{tag}')"]


def _sized(win, maximized, settings):
    win._settings = settings
    win.is_maximized = lambda: maximized
    win.get_default_size = lambda: types.SimpleNamespace(width=900, height=700)
    return win


class _IntSettings:
    def __init__(self):
        self.saved = {}

    def set_int(self, key, value):
        self.saved[key] = value


def test_window_size_change_is_persisted(win):
    settings = _IntSettings()
    _sized(win, False, settings)._on_window_size_changed(win, None)
    assert settings.saved == {"window-width": 900, "window-height": 700}


def test_window_size_change_is_ignored_when_maximized(win):
    settings = _IntSettings()
    _sized(win, True, settings)._on_window_size_changed(win, None)
    assert settings.saved == {}


def test_window_size_change_without_settings_is_a_noop(win):
    _sized(win, False, None)._on_window_size_changed(win, None)
