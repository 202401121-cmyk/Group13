"""S3-4: a training run with no checkpoint folder yet starts from the beginning."""

from __future__ import annotations

from pathlib import Path

from checkpoints import latest_checkpoint


def test_a_missing_checkpoint_folder_means_no_checkpoint(tmp_path: Path) -> None:
    assert latest_checkpoint(tmp_path / "never-made") is None


def test_a_file_where_the_folder_should_be_means_no_checkpoint(tmp_path: Path) -> None:
    root = tmp_path / "checkpoints"
    root.write_text("not a folder\n", encoding="utf-8")
    assert latest_checkpoint(root) is None
