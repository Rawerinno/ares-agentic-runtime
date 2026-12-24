import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from ares.runtime.evidence_team_store import DurableEvidenceStore, EvidenceTaskConflict


@pytest.mark.parametrize("status", ["running", "unknown", ""])
def test_recovery_rejects_nonfailed_status(tmp_path: Path, status: str) -> None:
    store = DurableEvidenceStore(tmp_path / "evidence.db")
    store.claim("task", "request")
    with closing(sqlite3.connect(store.path)) as db:
        db.execute("UPDATE evidence_tasks SET status = ?", (status,))
        db.commit()

    with pytest.raises(EvidenceTaskConflict, match="recovery requires failed status"):
        store.claim("task", "request", recover=True)

    with closing(sqlite3.connect(store.path)) as db:
        assert db.execute("SELECT status, attempts FROM evidence_tasks").fetchone() == (
            status,
            1,
        )


def test_recovery_requires_explicit_failed_claim(tmp_path: Path) -> None:
    store = DurableEvidenceStore(tmp_path / "evidence.db")
    store.claim("task", "request")
    store.fail("task")
    with pytest.raises(EvidenceTaskConflict, match="recovery requires failed status"):
        store.claim("task", "request")
    assert store.claim("task", "request", recover=True) is None
    assert store.status_counts() == {"running": 1}
