"""python -m app.collect --source: run one source only."""

from types import SimpleNamespace

from app import collect
from app.sources.base import SourceResult


class FakeSource:
    def __init__(self, name):
        self.name, self.fetched = name, False

    def fetch(self):
        self.fetched = True
        return SourceResult()


def setup(monkeypatch, sources):
    monkeypatch.setattr(collect, "load_profile", lambda: SimpleNamespace())
    monkeypatch.setattr(collect, "get_settings", lambda: SimpleNamespace())
    monkeypatch.setattr(collect, "build_sources", lambda profile, settings, client: sources)


def test_source_runs_only_that_source(monkeypatch, capsys):
    gmail, lever = FakeSource("gmail"), FakeSource("lever")
    setup(monkeypatch, [gmail, lever])
    assert collect.main(["--source", "gmail", "--dry-run"]) == 0
    assert gmail.fetched and not lever.fetched
    assert "gmail: 0 jobs" in capsys.readouterr().out


def test_source_not_enabled(monkeypatch, capsys):
    setup(monkeypatch, [FakeSource("lever")])
    assert collect.main(["--source", "gmail", "--dry-run"]) == 1
    assert "not enabled" in capsys.readouterr().out
