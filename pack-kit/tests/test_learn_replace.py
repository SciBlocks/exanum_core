"""Re-reading a page replaces its previous reading.

The bug this closes: running `learn.sh` twice asserted the old and the new facts
side by side, and nothing flagged the contradiction — while the whole reason to
re-learn a documentation site is that it changed.

Worth recording why it is REPLACE and not SKIP. The sibling monitoring agent
(Materials_science_monitoring) solves the same problem the other way round: its
prompt asks the graph whether a DOI is already known and ignores what is. That
works because a publication carries a stable identifier and never changes under
it. A documentation page has no such key — its content changes under the same
URL — so here the URL is the identity, and the old reading is dropped rather
than the new one.

The memory is faked at the two calls the pipeline actually makes, `add_text` and
`purge_source`, over a real SQLite table. Mocking the module would have let a
purge that never ran pass.
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from unittest.mock import patch

import pytest

from pack_kit import learn
from pack_kit.learn import Page, learn_source


class FakeMemory:
    """always-on-memory's surface, as `learn_source` uses it."""

    def __init__(self, db: Path) -> None:
        self.db = db
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE memories (id INTEGER PRIMARY KEY, source TEXT, raw_text TEXT)")
        conn.commit()
        conn.close()

    async def add_text(self, text: str, source: str) -> None:
        conn = sqlite3.connect(self.db)
        conn.execute("INSERT INTO memories(source, raw_text) VALUES (?,?)", (source, text))
        conn.commit()
        conn.close()

    def purge_source(self, source: str) -> str:
        conn = sqlite3.connect(self.db)
        count = conn.execute("SELECT COUNT(*) FROM memories WHERE source=?", (source,)).fetchone()[0]
        conn.execute("DELETE FROM memories WHERE source=?", (source,))
        conn.commit()
        conn.close()
        return f"Purged {count} memories for {source}"

    def rows(self) -> int:
        conn = sqlite3.connect(self.db)
        try:
            return conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        finally:
            conn.close()


class MemoryWithoutPurge(FakeMemory):
    """An older wrapper — tools_for_agent's copy has no purge_source."""

    purge_source = None

    def __getattribute__(self, name):
        if name == "purge_source":
            raise AttributeError(name)
        return super().__getattribute__(name)


@pytest.fixture
def memory(tmp_path):
    return FakeMemory(tmp_path / "memory.db")


@pytest.fixture
def one_page():
    return [Page(url="https://example.org/doc", content="the page content")]


async def _run(memory, one_page, *, replace=True, times=1):
    source = {"id": "s1", "url": "https://example.org/doc", "mode": "page"}

    async def unchanged_filter(*args, **kwargs):
        return "STRUCTURED FACTS"

    results = []
    with patch.object(learn, "_pages_from_source", return_value=(one_page, [])), \
         patch.object(learn, "_filter_page", unchanged_filter):
        for _ in range(times):
            results.append(
                await learn_source(source, Path("."), {}, memory, None, 20_000, replace=replace)
            )
    return results


@pytest.mark.asyncio
async def test_running_twice_leaves_what_running_once_left(memory, one_page):
    first, second = await _run(memory, one_page, times=2)

    assert first.ingested == 1 and first.replaced == 0
    assert second.ingested == 1 and second.replaced == 1
    assert memory.rows() == 1


@pytest.mark.asyncio
async def test_append_keeps_the_previous_reading(memory, one_page):
    """Two readings of the same page, on purpose — the escape hatch."""
    await _run(memory, one_page)
    await _run(memory, one_page, replace=False)

    assert memory.rows() == 2


@pytest.mark.asyncio
async def test_a_page_that_could_not_be_fetched_is_never_purged(memory, one_page):
    """The purge happens after the fetch succeeded, so a page that has gone
    missing keeps what was learned from it rather than losing it silently."""
    await _run(memory, one_page)
    assert memory.rows() == 1

    async def unchanged_filter(*args, **kwargs):
        return "STRUCTURED FACTS"

    with patch.object(learn, "_pages_from_source", return_value=([], ["404"])), \
         patch.object(learn, "_filter_page", unchanged_filter):
        result = await learn_source(
            {"id": "s1", "url": "https://example.org/doc", "mode": "page"},
            Path("."), {}, memory, None, 20_000,
        )

    assert result.errors == 1
    assert result.replaced == 0
    assert memory.rows() == 1


@pytest.mark.asyncio
async def test_an_old_wrapper_without_purge_still_ingests(tmp_path, one_page):
    """Degraded, not broken: the memories pile up as before, and learn_pack warns."""
    memory = MemoryWithoutPurge(tmp_path / "memory.db")

    await _run(memory, one_page, times=2)

    assert memory.rows() == 2


@pytest.mark.asyncio
async def test_a_failing_purge_does_not_stop_the_ingestion(memory, one_page, capsys):
    """Cleanup that breaks must not cost the run: the page still lands."""
    def explode(source):
        raise sqlite3.OperationalError("database is locked")

    memory.purge_source = explode
    result, = await _run(memory, one_page)

    assert result.ingested == 1
    assert "[purge-failed]" in capsys.readouterr().out
