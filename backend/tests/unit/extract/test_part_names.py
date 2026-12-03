"""US-15: a specification or a part is no product, whoever the model says it is."""

from __future__ import annotations

import pytest

from app.extract.parsing import part_only


@pytest.mark.parametrize("name", ["16GB RAM", "SSD", "Intel", "14 inches", "512 GB NVMe storage", "AMD processor"])
def test_a_specification_or_a_part_is_no_product(name: str) -> None:
    assert part_only(name)


@pytest.mark.parametrize("name", ["HP 15", "Dell XPS", "iPhone 15", "Apple MacBook Pro 16 (M5, 2026)", "Dell 15.3"])
def test_a_name_with_any_other_word_is_kept(name: str) -> None:
    assert not part_only(name)
