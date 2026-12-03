from __future__ import annotations

from pathlib import Path

import pytest

import gen_03_parse as p


def _write(tmp_path: Path, name: str, text: str) -> Path:
    path = tmp_path / name
    path.write_text(text, encoding="utf-8", newline="\n")
    return path


PY = """\
from datetime import timedelta

A = 2 + 3 * 4 - 1
B = -A_LITERAL if False else 1
C: float = 10 / 4
D = {Stage.INTAKE: 5.0, **OTHER}
E = [1, (2, -3)]
F = timedelta(hours=2, **extra)
G, H = 1.0, 2.0
I, J = make()
K = unknown()
L: int
x.y = 3
M = N = 4
self.z, O = 5, 6


class Breaker:
    pass


class Limits:
    value = 1

    def __init__(self, clock, max_failures=3, *, cooldown_s=30.0, name):
        pass
"""


def test_py_constants_reads_what_it_can(tmp_path: Path) -> None:
    out = p.py_constants(_write(tmp_path, "a.py", PY))
    assert out["A"] == 13
    assert out["C"] == 2.5
    assert out["D"] == {"intake": 5.0}
    assert out["E"] == [1, [2, -3]]
    assert out["F"] == 7200
    assert (out["G"], out["H"], out["O"]) == (1.0, 2.0, 6)
    assert not {"B", "I", "J", "K", "L", "M", "N"} & set(out)


def test_init_defaults_and_a_missing_class(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", PY)
    assert p.init_defaults(path, "Limits") == {"max_failures": 3, "cooldown_s": 30.0}
    with pytest.raises(ValueError, match=r"no Breaker\.__init__"):
        p.init_defaults(path, "Breaker")


def test_call_argument(tmp_path: Path) -> None:
    path = _write(tmp_path, "a.py", "x = other(1)\ny = secrets.token_urlsafe(16)\nz = plain(7)\nw = f()()\n")
    assert p.call_argument(path, "token_urlsafe") == 16
    assert p.call_argument(path, "plain") == 7
    with pytest.raises(ValueError, match="no call to missing"):
        p.call_argument(path, "missing")


def test_enum_comments_stop_at_the_next_block(tmp_path: Path) -> None:
    text = 'class Other:\n    X = "x"  # no\n\nclass DataClass(StrEnum):\n    """Doc."""\n\n'
    text += '    PRIVATE = "private"  # typed\n    PLAIN = "plain"\n\nLATER = 1\n    Y = "y"  # no\n'
    assert p.enum_comments(_write(tmp_path, "a.py", text), "DataClass") == {"private": "typed"}
    at_the_end = text.partition("LATER")[0]
    assert p.enum_comments(_write(tmp_path, "b.py", at_the_end), "DataClass") == {"private": "typed"}


def test_ts_constants(tmp_path: Path) -> None:
    text = "export const A = 5 * 1_000;\nexport const B = [1_000, 2_000, ] as const;\nexport const C = 'no';\n"
    assert p.ts_constants(_write(tmp_path, "a.ts", text)) == {"A": 5000.0, "B": [1000.0, 2000.0]}


def test_md_tables_and_plain(tmp_path: Path) -> None:
    text = "Words\n| A | B |\n|---|---|\n| 1 | x \\| y |\n| 2 |\n\n| not a table\nlast\n"
    tables = p.md_tables(_write(tmp_path, "a.md", text))
    assert tables == [[{"A": "1", "B": "x \\| y"}, {"A": "2", "_short": "yes"}]]
    assert p.plain("**Bold** `code` [words](http://example.invalid) a<br>b \\| c") == "Bold code words a b | c"


SQL_ONE = """\
-- a comment
create table if not exists public.things (
  id uuid,
  part text not null,
  note text default 'a, (b',
  owner uuid references auth.users (id),
  constraint things_part check (part in ('a', 'b')),
  primary key (id, part)
);
alter table public.things enable row level security;
create policy things_own on public.things
  for select to authenticated using (owner = (select auth.uid()));
grant select, update (note) on table public.things to authenticated;
"""

SQL_TWO = """\
alter table public.things add column if not exists token text;
alter table public.things
  add constraint things_fk foreign key (id) references public.other;
create unique index if not exists things_token on public.things (token);
create trigger keep_owner
  before update of owner on public.things for each row execute function keep();
"""


def test_read_migrations(tmp_path: Path) -> None:
    _write(tmp_path, "1_one.sql", SQL_ONE)
    _write(tmp_path, "2_two.sql", SQL_TWO)
    tables = p.read_migrations(tmp_path)
    t = tables["public.things"]
    assert [c.name for c in t.columns] == ["id", "part", "note", "owner", "token"]
    assert t.column("id").primary and t.column("part").primary and t.column("part").not_null
    assert t.column("id").references == "public.other"
    assert t.column("owner").references == "auth.users"
    assert t.column("token").unique
    assert t.rls
    assert t.policies == [("things_own", "select", "authenticated", "owner")]
    assert t.grants == ["select, update (note)"]
    assert t.triggers == ["keep_owner (before update of owner)"]
    assert t.migrations == ["1_one", "2_two"]
    with pytest.raises(KeyError, match=r"public\.things\.nothing"):
        t.column("nothing")


def test_first_sentences() -> None:
    text = "One. Two is here (see: https://example.invalid/x). Three https://example.invalid/y is long."
    assert p.first_sentences(text, 18) == "One. Two is here."
    assert p.first_sentences("alpha, beta gamma delta", 12) == "alpha, beta …"


def test_register(tmp_path: Path) -> None:
    text = "| ID | Decision |\n|---|---|\n| D-01 | a |\n| P-2a | b |\n| other | c |\n"
    assert set(p.register(_write(tmp_path, "r.md", text))) == {"D-01", "P-2a"}
