"""Unit tests for the action wiring in src/main.py.

src/main.py imports PyGObject and the suite-common meson subproject, neither
of which is importable in CI, so its statements have no unit or end-to-end
coverage. These tests load the real module behind minimal stubs and assert the
behaviour the application relies on: which actions are registered, their
accelerators, and the JavaScript each formatting action dispatches.
"""

import importlib.util
import sys
import types
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"


class _Action:
    def __init__(self, name):
        self._name = name

    def get_name(self):
        return self._name


class _FakeSettings:
    def __init__(self, **kwargs):
        self.kwargs = kwargs

    def get_string(self, key):
        return ""


class _FakeWindow:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []

    def present(self):
        self.calls.append(("present",))

    def open_files(self, files):
        self.calls.append(("open_files", files))

    def new_file(self):
        self.calls.append(("new_file",))

    def close_page(self, action, param):
        self.calls.append(("close_page", action, param))

    def open(self, action, param):
        self.calls.append(("open", action, param))

    def save(self, action, param):
        self.calls.append(("save", action, param))

    def save_as(self, action, param):
        self.calls.append(("save_as", action, param))

    def export(self, action, param):
        self.calls.append(("export", action, param))

    def run_js(self, webview, code):
        self.calls.append(("run_js", webview, code))


class _FakePreferencesWindow:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.calls = []

    def set_transient_for(self, window):
        self.calls.append(("set_transient_for", window))

    def present(self):
        self.calls.append(("present",))


class _FakeApplicationBase:
    def __init__(self, **kwargs):
        self.kwargs = kwargs
        self.props = types.SimpleNamespace(active_window=None)
        self.actions = {}
        self.shortcuts = {}
        self.files = []
        self.connected = []
        self.activations = 0

    def connect(self, *args):
        self.connected.append(args)

    def _add_action(self, name, callback, accelerators=None):
        self.actions[name] = (callback, accelerators)

    def _win(self):
        return self.props.active_window

    def activate(self):
        self.activations += 1

    def run(self, argv):
        return 0


class _Template:
    Child = staticmethod(lambda *args, **kwargs: None)

    def __init__(self, **kwargs):
        pass


@pytest.fixture
def app_module(monkeypatch):
    """Import src/main.py with its GTK and suite-common dependencies stubbed."""
    gi = types.ModuleType("gi")
    gi.require_version = lambda *args, **kwargs: None

    gi_repository = types.ModuleType("gi.repository")
    gi_repository.Gtk = types.SimpleNamespace(Template=_Template)
    gi_repository.Adw = types.SimpleNamespace()
    gi_repository.Gio = types.SimpleNamespace(Settings=_FakeSettings)
    gi_repository.GLib = types.SimpleNamespace()
    gi.repository = gi_repository

    suite_common = types.ModuleType("suite_common")
    application = types.ModuleType("suite_common.application")
    application.SuiteApplication = _FakeApplicationBase
    suite_common.application = application

    package = types.ModuleType("_letters_src")
    package.__path__ = [str(SRC)]

    window_module = types.ModuleType("_letters_src.window")
    window_module.LettersWindow = _FakeWindow

    preferences_module = types.ModuleType("_letters_src.preferences")
    preferences_module.LettersPreferencesWindow = _FakePreferencesWindow

    stubs = {
        "gi": gi,
        "gi.repository": gi_repository,
        "suite_common": suite_common,
        "suite_common.application": application,
        "_letters_src": package,
        "_letters_src.window": window_module,
        "_letters_src.preferences": preferences_module,
    }
    for name, module in stubs.items():
        monkeypatch.setitem(sys.modules, name, module)

    spec = importlib.util.spec_from_file_location(
        "_letters_src.main", SRC / "main.py"
    )
    module = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, "_letters_src.main", module)
    spec.loader.exec_module(module)
    return module


@pytest.fixture
def app(app_module):
    return app_module.LettersApplication()


EXPECTED_ACTIONS = {
    "new-tab",
    "underline",
    "insertlink",
    "insertimage",
    "insertlist",
    "strikethrough",
    "highlight",
    "indent",
    "outdent",
    "find",
    "replace",
    "increase-font",
    "decrease-font",
    "align-left",
    "align-center",
    "align-right",
    "align-justify",
    "insert-table",
    "style_p",
    "style_h1",
    "style_h2",
    "style_h3",
    "style_h4",
    "style_h5",
    "style_h6",
    "style_code",
    "style_quote",
}

STYLE_TAGS = {
    "style_p": "p",
    "style_h1": "h1",
    "style_h2": "h2",
    "style_h3": "h3",
    "style_h4": "h4",
    "style_h5": "h5",
    "style_h6": "h6",
    "style_code": "pre",
    "style_quote": "blockquote",
}

FORMAT_JS = {
    "underline": "formatting.underline()",
    "insertlink": "formatting.createLink()",
    "insertimage": "insertImage()",
    "insertlist": "document.execCommand('insertUnorderedList')",
    "strikethrough": "formatting.strikethrough()",
    "highlight": "formatting.highlight()",
    "indent": "formatting.indent()",
    "outdent": "formatting.outdent()",
    "increase-font": "formatting.increaseFontSize()",
    "decrease-font": "formatting.decreaseFontSize()",
    "align-left": "formatting.alignLeft()",
    "align-center": "formatting.alignCenter()",
    "align-right": "formatting.alignRight()",
    "align-justify": "formatting.alignJustify()",
}


def test_registers_every_letters_action(app):
    assert set(app.actions) == EXPECTED_ACTIONS


def test_connects_open_handler(app):
    assert any(args[0] == "open" and args[1] == app._open_files for args in app.connected)


def test_action_accelerators(app):
    assert app.actions["new-tab"][1] == ["<primary>t"]
    assert app.actions["find"][1] == ["<primary>f"]
    assert app.actions["replace"][1] == ["<primary>h"]
    assert app.actions["increase-font"][1] == ["<primary><shift>greater"]
    assert app.actions["decrease-font"][1] == ["<primary><shift>less"]
    assert app.actions["align-left"][1] == ["<primary>l"]
    assert app.actions["insertimage"][1] is None
    assert app.actions["insert-table"][1] is None


def test_shortcuts_overlay(app):
    assert app.shortcuts["Format"] == [
        ("<primary>b", "Bold"),
        ("<primary>i", "Italic"),
        ("<primary>u", "Underline"),
        ("<primary>k", "Insert Link"),
        ("<primary>t", "New Tab"),
    ]
    assert [binding for binding, _ in app.shortcuts["Alignment"]] == [
        "<primary>l",
        "<primary>e",
        "<primary>r",
        "<primary>j",
    ]
    assert [binding for binding, _ in app.shortcuts["Font"]] == [
        "<primary><shift>greater",
        "<primary><shift>less",
    ]


@pytest.mark.parametrize("action_name, javascript", FORMAT_JS.items())
def test_format_action_dispatches_javascript(app, action_name, javascript):
    dispatched = []
    app._run_js = dispatched.append
    app._on_format(_Action(action_name))
    assert dispatched == [javascript]


def test_unknown_format_action_dispatches_nothing(app):
    dispatched = []
    app._run_js = dispatched.append
    app._on_format(_Action("not-a-format-action"))
    assert dispatched == []


@pytest.mark.parametrize("action_name, tag", STYLE_TAGS.items())
def test_style_action_applies_its_tag(app, action_name, tag):
    dispatched = []
    app._run_js = dispatched.append
    app.actions[action_name][0](None, None)
    assert dispatched == [f"applyStyle('{tag}')"]


def test_find_dispatches_find_javascript(app):
    dispatched = []
    app._run_js = dispatched.append
    app._on_find(_Action("find"))
    assert dispatched == ['JSON.stringify(formatting.findText(prompt("Find:","")))']


def test_replace_dispatches_replace_javascript(app):
    dispatched = []
    app._run_js = dispatched.append
    app._on_find(_Action("replace"))
    assert dispatched == [
        'JSON.stringify(formatting.replaceText(prompt("Find:",""), '
        'prompt("Replace with:",""), true))'
    ]


def test_insert_table_undo_and_redo_dispatch(app):
    dispatched = []
    app._run_js = dispatched.append
    app._on_insert_table()
    app._on_undo()
    app._on_redo()
    assert dispatched == [
        "formatting.insertTable(3,3)",
        "undo()",
        "redo()",
    ]


def test_run_js_targets_the_active_window(app):
    window = _FakeWindow()
    app.props.active_window = window
    app._run_js("undo()")
    assert window.calls == [("run_js", None, "undo()")]


def test_run_js_without_window_is_noop(app):
    app._run_js("undo()")


@pytest.mark.parametrize(
    "method, expected",
    [
        ("_on_new_tab", ("new_file",)),
        ("_on_close", ("close_page", None, None)),
        ("_on_open", ("open", None, None)),
        ("_on_save", ("save", None, None)),
        ("_on_save_as", ("save_as", None, None)),
        ("_on_print", ("export", None, None)),
    ],
)
def test_window_actions_delegate_to_active_window(app, method, expected):
    window = _FakeWindow()
    app.props.active_window = window
    getattr(app, method)(None)
    assert window.calls == [expected]


def test_window_actions_without_window_are_noop(app):
    for method in (
        "_on_new_tab",
        "_on_close",
        "_on_open",
        "_on_save",
        "_on_save_as",
        "_on_print",
    ):
        getattr(app, method)(None)


def test_new_action_activates_the_application(app):
    app._on_new()
    assert app.activations == 1


def test_open_files_stores_files_and_activates(app):
    files = ["first.md", "second.md"]
    app._open_files(None, files, len(files), None)
    assert app.files == files
    assert app.activations == 1


def test_activate_reuses_existing_window(app):
    window = _FakeWindow()
    app.props.active_window = window
    app.do_activate()
    assert window.calls == [("present",)]


def test_activate_creates_window_and_opens_pending_files(app_module, app, monkeypatch):
    window = _FakeWindow()
    created = []
    monkeypatch.setattr(
        app_module,
        "LettersWindow",
        lambda **kwargs: created.append(kwargs) or window,
    )
    app.files = ["first.md"]
    app.do_activate()
    assert created == [{"application": app, "opening_with_files": True}]
    assert window.calls == [("present",), ("open_files", ["first.md"])]
    assert not hasattr(app, "files")


def test_activate_creates_plain_window_without_files(app_module, app, monkeypatch):
    window = _FakeWindow()
    created = []
    monkeypatch.setattr(
        app_module,
        "LettersWindow",
        lambda **kwargs: created.append(kwargs) or window,
    )
    app.do_activate()
    assert created == [{"application": app}]
    assert window.calls == [("present",)]


def test_preferences_uses_letters_window_with_settings(app_module, app, monkeypatch):
    created = []
    preferences = _FakePreferencesWindow()
    monkeypatch.setattr(
        app_module,
        "LettersPreferencesWindow",
        lambda **kwargs: created.append(kwargs) or preferences,
    )
    active = _FakeWindow()
    app.props.active_window = active
    app._on_preferences()
    assert created == [{"settings": app.settings}]
    assert preferences.calls == [("set_transient_for", active), ("present",)]
