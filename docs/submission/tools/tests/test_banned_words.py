"""Tests for banned_words.py. No real name from the list, key or address is written here: each test value is built from
parts at run time, so this file passes the check it tests."""

from __future__ import annotations

import re
import runpy
import sys
from pathlib import Path

import pytest
from conftest import TOOLS

import banned_words as bw

FAKE_NAME = "zorb" + "tool"  # a made-up tool name, banned only in these tests
FAKE = frozenset({bw.word_hash(FAKE_NAME)})
NOTHING: frozenset[str] = frozenset()


def kinds(line: str, hashes: frozenset[str] = FAKE, allow: frozenset[str] = NOTHING) -> list[str]:
    return [kind for kind, _ in bw.check_line(line, hashes, allow)]


def test_the_list_is_the_repository_guard_list() -> None:
    hashes = bw.load_hashes()
    assert len(hashes) == 6
    model = (bw.HERE.parents[2] / "ml" / "scripts" / "promo_model.py").read_text(encoding="utf-8")
    block = model.split("BANNED_WORD_HASHES = frozenset(", 1)[1].split(")", 1)[0]
    assert hashes == frozenset(re.findall(r'"([0-9a-f]{64})"', block))


def test_load_hashes_refuses_a_line_that_is_not_a_hash(tmp_path: Path) -> None:
    bad = tmp_path / "list.txt"
    bad.write_text("# comment\n\nnot-a-hash\n", encoding="utf-8")
    with pytest.raises(ValueError, match=":3: not a lower-case SHA-256"):
        bw.load_hashes(bad)


def test_load_allow(tmp_path: Path) -> None:
    assert bw.load_allow(tmp_path / "missing.txt") == frozenset()
    allow = tmp_path / "allow.txt"
    allow.write_text("# reason\nabc\n\n", encoding="utf-8")
    assert bw.load_allow(allow) == frozenset({"abc"})


def test_mask_never_shows_the_whole_value() -> None:
    assert bw.mask("abc") == "a**"
    assert bw.mask("abcdefghijklmnopqrstuvwxyz") == "abcd" + "*" * 12


def test_a_banned_name_is_found_as_a_word_in_any_case() -> None:
    assert kinds(f"Written with {FAKE_NAME.upper()}'s help.") == ["AI tool name (D-10)"]
    assert kinds(f"\\{FAKE_NAME}") == ["AI tool name (D-10)"]
    assert kinds(f"{FAKE_NAME}x and x{FAKE_NAME}") == []


def test_the_app_s_own_services_and_model_ids_pass_the_real_list() -> None:
    real = bw.load_hashes()
    line = "Groq, Gemini, Mistral, OpenRouter and Cerebras; models openai/gpt-oss-120b and gemini-2.5-flash."
    assert kinds(line, real) == []


def test_an_email_address_is_found_but_a_package_version_is_not() -> None:
    assert kinds("write to " + "someone" + "@" + "example.org" + " today") == ["email address"]
    assert kinds("npx supabase@2.120.0 db push") == []


def test_a_url_with_credentials_is_found_unless_the_password_is_a_placeholder() -> None:
    assert kinds("postgresql://" + "postgres:hunter2" + "@localhost:5432/db") == ["URL with credentials"]
    for placeholder in ("<password>", "$PGPASS", "${PGPASS}", "****"):
        assert kinds("postgresql://user:" + placeholder + "@host/db") == []


@pytest.mark.parametrize(
    "value",
    [
        "sk-" + "or-v1-" + "a1" * 12,
        "gsk_" + "A1b2" * 6,
        "AIza" + "x9" * 18,
        "csk-" + "a1" * 12,
        "fc-" + "0a" * 16,
        "jina_" + "a1" * 12,
        "hf_" + "a1" * 16,
        "ghp_" + "a1" * 16,
        "github_pat_" + "a1" * 16,
        "xoxb-" + "1234-abcd-5678",
        "AKIA" + "ABCDEFGH12345678",
        "sb_secret_" + "a1" * 10,
        "eyJ" + "hbGciOiJIUzI1" + "." + "eyJzdWIiOiIxMjM0" + "." + "abc123",
        "-----BEGIN " + "RSA PRIVATE KEY-----",
    ],
)
def test_key_shapes_are_found(value: str) -> None:
    assert len(kinds(f"value {value} end")) == 1


def test_a_labelled_token_needs_letters_and_digits() -> None:
    assert kinds("api_key = " + "abcd1234" * 3) == ["labelled token"]
    assert kinds('"token": "' + "abcdefgh" * 3 + '"') == []
    assert kinds("sha256 " + "0123456789abcdef" * 4) == []


def test_latex_escaped_keys_are_still_found() -> None:
    assert kinds("gsk\\_" + "A1b2" * 6) == ["key (gsk_)"]


def test_the_allow_list_and_the_inline_marker() -> None:
    token = "abcd1234" * 3
    line = "token: " + token
    assert kinds(line, allow=frozenset({token})) == []
    url = "postgresql://u:" + "p4ss@"
    assert kinds(url + "h", allow=frozenset({url})) == []
    assert kinds(line + "  % banned-words: allow") == []
    assert kinds(f"{FAKE_NAME} {line} % banned-words: allow") == ["AI tool name (D-10)"]


def test_iter_files_walks_text_files_and_skips_build_output(tmp_path: Path) -> None:
    (tmp_path / "build").mkdir()
    (tmp_path / "node_modules").mkdir()
    (tmp_path / "a.tex").write_text("x", encoding="utf-8")
    (tmp_path / "b.png").write_bytes(b"\x89PNG")
    (tmp_path / "build" / "c.tex").write_text("x", encoding="utf-8")
    (tmp_path / "node_modules" / "d.json").write_text("{}", encoding="utf-8")
    assert [p.name for p in bw.iter_files([tmp_path])] == ["a.tex"]
    assert [p.name for p in bw.iter_files([tmp_path / "b.png"])] == ["b.png"]
    with pytest.raises(FileNotFoundError):
        list(bw.iter_files([tmp_path / "missing"]))


def test_check_files_reports_file_and_line(tmp_path: Path) -> None:
    (tmp_path / "a.tex").write_text(f"fine\n{FAKE_NAME}\n", encoding="utf-8")
    (tmp_path / "b.txt").write_bytes(b"\xff\xfe bad")
    findings = bw.check_files([tmp_path], FAKE, NOTHING)
    assert [(Path(f.path).name, f.line, f.kind) for f in findings] == [
        ("a.tex", 2, "AI tool name (D-10)"),
        ("b.txt", 0, "not UTF-8 text"),
    ]
    assert str(findings[0]).endswith(":2: AI tool name (D-10): zorb****")


def test_main(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    listing = tmp_path / "list.txt"
    listing.write_text(bw.word_hash(FAKE_NAME) + "\n", encoding="utf-8")
    clean = tmp_path / "clean.tex"
    clean.write_text("All fine.\n", encoding="utf-8")
    dirty = tmp_path / "dirty.tex"
    dirty.write_text(f"By {FAKE_NAME}.\n", encoding="utf-8")
    assert bw.main([str(clean), "--list", str(listing), "--allow", str(tmp_path / "none.txt")]) == 0
    assert "0 finding(s)" in capsys.readouterr().out
    assert bw.main([str(dirty), "--list", str(listing)]) == 1
    assert "dirty.tex:1: AI tool name (D-10)" in capsys.readouterr().out
    assert bw.main([str(tmp_path / "missing.tex")]) == 2
    assert "does not exist" in capsys.readouterr().err


def test_runs_as_a_script(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    clean = tmp_path / "clean.tex"
    clean.write_text("All fine.\n", encoding="utf-8")
    monkeypatch.setattr(sys, "argv", ["banned_words.py", str(clean)])
    with pytest.raises(SystemExit) as exit_info:
        runpy.run_path(str(TOOLS / "banned_words.py"), run_name="__main__")
    assert exit_info.value.code == 0


def test_a_folder_named_build_above_the_documents_is_not_skipped(tmp_path: Path) -> None:
    docs = tmp_path / "build" / "doc"
    docs.mkdir(parents=True)
    (docs / "a.tex").write_text("x", encoding="utf-8")
    assert [p.name for p in bw.iter_files([docs])] == ["a.tex"]
