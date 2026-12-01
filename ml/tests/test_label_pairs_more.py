"""The keyboard labelling tool (ML-1): the raw keyboard on Windows and Unix, typed lines, broken batches, notes on
answers loaded from disk, and the command line. Key presses are scripted and the consoles are fakes; no person's labels
are made here, and every title is synthetic (ml/examples)."""

from __future__ import annotations

import io
import runpy
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import label_pairs
import pytest
from check_labels import check_file
from conftest import write_csv
from label_pairs import IGNORED, LineKeys, TerminalKeys, default_output, run_session, use_utf8_stdin
from listings import FileBusy, write_rows
from make_pairs import BATCH_HEADER
from test_label_pairs import PAIRS, TODAY, Screen, ScriptedKeys, _batch, _labels, _order, _session

SCRIPT = Path(label_pairs.__file__)


# --- the raw keyboard ------------------------------------------------------------------------------------------------


def test_on_windows_a_key_is_read_from_the_console(monkeypatch: pytest.MonkeyPatch) -> None:
    typed = ["3"]
    console = SimpleNamespace(getwch=lambda: typed.pop(0), kbhit=lambda: False)
    monkeypatch.setitem(sys.modules, "msvcrt", console)
    monkeypatch.setattr(label_pairs, "sys", SimpleNamespace(platform="win32"))
    assert TerminalKeys().key() == "3"
    assert typed == []


class FakeTerminal:
    """Stand-ins for termios, tty, select and os.read: what the raw mode was set to, and the bytes still to read."""

    def __init__(self, chunks: list[bytes], waiting: int) -> None:
        self.chunks = chunks
        self.waiting = waiting  # how many select() calls say more is waiting
        self.calls: list[tuple[Any, ...]] = []
        self.TCSANOW = 0

    def tcgetattr(self, descriptor: int) -> str:
        self.calls.append(("get", descriptor))
        return "cooked"

    def tcsetattr(self, descriptor: int, when: int, saved: str) -> None:
        self.calls.append(("set", descriptor, when, saved))

    def setraw(self, descriptor: int, when: int) -> None:
        self.calls.append(("raw", descriptor, when))

    def select(self, read: list[int], write: list[int], error: list[int], timeout: float) -> tuple[list[int], ...]:
        self.waiting -= 1
        return (read if self.waiting >= 0 else [], [], [])

    def read(self, descriptor: int, size: int) -> bytes:
        self.calls.append(("read", descriptor, size))
        return self.chunks.pop(0)


def _unix(monkeypatch: pytest.MonkeyPatch, terminal: FakeTerminal) -> None:
    for name in ("termios", "tty", "select"):
        monkeypatch.setitem(sys.modules, name, terminal)
    monkeypatch.setattr(label_pairs, "sys", SimpleNamespace(platform="linux", stdin=SimpleNamespace(fileno=lambda: 7)))
    monkeypatch.setattr(label_pairs, "os", SimpleNamespace(read=terminal.read))


def test_on_unix_a_key_is_read_raw_and_the_terminal_is_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = FakeTerminal([b"2"], waiting=0)
    _unix(monkeypatch, terminal)
    assert TerminalKeys().key() == "2"
    assert terminal.calls == [("get", 7), ("raw", 7, 0), ("read", 7, 64), ("set", 7, 0, "cooked")]


def test_on_unix_a_paste_is_one_burst_and_the_terminal_is_still_put_back(monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = FakeTerminal([b"16GB", b" RAM", b"1"], waiting=2)
    _unix(monkeypatch, terminal)
    assert TerminalKeys().key() == IGNORED  # never the "1" it ends with
    assert terminal.chunks == []
    assert terminal.calls[-1] == ("set", 7, 0, "cooked")


def test_on_unix_ctrl_c_still_puts_the_terminal_back(monkeypatch: pytest.MonkeyPatch) -> None:
    terminal = FakeTerminal([b"\x03"], waiting=0)
    _unix(monkeypatch, terminal)
    with pytest.raises(KeyboardInterrupt):
        TerminalKeys().key()
    assert terminal.calls[-1] == ("set", 7, 0, "cooked")


def test_a_typed_line_is_read_and_the_end_of_input_is_an_empty_line(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []
    answers = ["right title has no RAM"]

    def typed(prompt: str) -> str:
        prompts.append(prompt)
        if answers:
            return answers.pop(0)
        raise EOFError

    monkeypatch.setattr("builtins.input", typed)
    keys = TerminalKeys()
    assert keys.line("Note: ") == "right title has no RAM"
    assert keys.line("Note: ") == ""
    assert prompts == ["Note: ", "Note: "]


def test_in_line_mode_a_line_is_prompted_for_and_read_without_its_line_ending(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO("₹ price only\r\n"))
    assert LineKeys().line("Note: ") == "₹ price only"
    assert capsys.readouterr().out == "Note: "


def test_piped_input_in_a_legacy_code_page_is_read_as_utf8(monkeypatch: pytest.MonkeyPatch) -> None:
    piped = io.TextIOWrapper(io.BytesIO("₹ price only\n".encode()), encoding="cp1252")
    monkeypatch.setattr(sys, "stdin", piped)
    use_utf8_stdin()
    assert piped.encoding == "utf-8"
    assert sys.stdin.readline() == "₹ price only\n"


def test_input_that_is_not_a_stream_of_bytes_is_left_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    typed = io.StringIO("1\n")
    monkeypatch.setattr(sys, "stdin", typed)
    use_utf8_stdin()
    assert sys.stdin is typed
    assert typed.readline() == "1\n"


# --- the session -----------------------------------------------------------------------------------------------------


def test_a_name_with_no_letters_is_refused_before_anything_is_read(tmp_path: Path) -> None:
    batch = _batch(tmp_path)
    screen = Screen()
    code = run_session(batch, " -- ", tmp_path / "out.csv", ScriptedKeys("1"), today=TODAY, opener=print, write=screen)
    assert code == 1
    assert str(screen) == "The labeller's name must hold letters, such as --labeller Om."
    assert not (tmp_path / "out.csv").exists()


def test_a_batch_with_a_repeated_id_or_a_missing_text_is_refused(tmp_path: Path) -> None:
    rows = [
        {"pair_id": "p0001", "left_text": "Nova Book 14", "right_text": "Nova Book 14 Laptop"},
        {"pair_id": "p0001", "left_text": "Orion X5 5G", "right_text": "Orion X5 5G Blue"},
        {"pair_id": "p0002", "left_text": "Kestrel Buds 2", "right_text": "  "},
    ]
    filled = [{**row, "left_url": "", "right_url": "", "category": "laptop", "product_family": "f"} for row in rows]
    (tmp_path / "batches").mkdir()
    batch = write_csv(tmp_path / "batches" / "agree-1.pairs.csv", BATCH_HEADER, filled)  # its output stays in tmp_path
    code, screen = _session(batch, ScriptedKeys("1"))
    assert code == 1
    assert f"{batch}:3: duplicate pair_id p0001" in screen
    assert f"{batch}:4: a pair needs both texts" in screen
    assert "The batch file is damaged" in screen
    assert not default_output(batch, "Alex").exists()


def test_back_on_the_first_pair_stays_there(tmp_path: Path) -> None:
    batch = _batch(tmp_path)
    code, screen = _session(batch, ScriptedKeys("bq"))
    assert code == 0
    assert "This is the first pair." in screen
    assert screen.count("Pair 1 of 6") == 1  # shown once; back did not move


def test_a_pair_with_no_links_has_no_pages_to_open(tmp_path: Path) -> None:
    (tmp_path / "batches").mkdir()
    row = {"pair_id": "p0001", "left_text": "Nova Book 14", "right_text": "Nova Book 14 Laptop", "left_url": ""}
    row |= {"right_url": "", "category": "laptop", "product_family": "nova-book"}
    batch = write_csv(tmp_path / "batches" / "agree-1.pairs.csv", BATCH_HEADER, [row])
    opened: list[str] = []
    _, screen = _session(batch, ScriptedKeys("oq"), opened=opened)
    assert "No pages to open." in screen
    assert opened == []


def test_a_note_on_an_answer_given_in_this_window_is_shown_and_saved(tmp_path: Path) -> None:
    batch = _batch(tmp_path)
    _, screen = _session(batch, ScriptedKeys("1bnq", lines=["only the colour differs"]))
    first = _order()[0]
    [pair] = [pair for pair in check_file(default_output(batch, "Alex")).pairs if pair.pair_id == first]
    assert (pair.label, pair.notes) == ("same", "only the colour differs")
    assert "Note saved." in screen


def test_a_note_on_a_loaded_answer_whose_file_was_removed_saves_it_again(tmp_path: Path) -> None:
    batch = _batch(tmp_path)
    output = default_output(batch, "Alex")
    _session(batch, ScriptedKeys("1q"))  # order[0] is "same" on disk

    class FileRemovedMeanwhile(ScriptedKeys):
        def key(self) -> str:
            if self.keys and self.keys[0] == "n":
                output.unlink()  # say, a clean-up elsewhere; this window still holds the answer
            return super().key()

    _, screen = _session(batch, FileRemovedMeanwhile("bnq", lines=["only the wording differs"]))
    [pair] = check_file(output).pairs
    assert (pair.pair_id, pair.label, pair.notes) == (_order()[0], "same", "only the wording differs")
    assert "Note saved." in screen


def test_a_changed_answer_that_could_not_be_saved_keeps_the_earlier_one(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    batch = _batch(tmp_path)
    busy = {"on": False}

    def maybe_busy(*args: Any) -> None:
        if busy["on"]:
            raise FileBusy("cannot save agree-1.alex.csv: close it in any other program, then try again")
        write_rows(*args)

    class BusyAfterTheFirstAnswer(ScriptedKeys):
        def key(self) -> str:
            busy["on"] = len(self.keys) <= 2  # the first answer and the back are saved; the change is not
            return super().key()

    monkeypatch.setattr("label_pairs.write_rows", maybe_busy)
    _, screen = _session(batch, BusyAfterTheFirstAnswer("1b2q"))
    assert "Not saved: cannot save agree-1.alex.csv" in screen
    assert "Your answer was not kept" in screen
    assert _labels(batch) == {_order()[0]: "same"}
    assert "Your 1 answers are saved" in screen


# --- the command line ------------------------------------------------------------------------------------------------


def _piped(monkeypatch: pytest.MonkeyPatch, typed: str) -> None:
    monkeypatch.setattr("sys.stdin", io.StringIO(typed))


def test_piped_keys_label_the_batch_into_the_default_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = _batch(tmp_path, pairs=PAIRS[:2])
    _piped(monkeypatch, "1\n3\nq\n")
    assert label_pairs.main([str(batch), "--labeller", "Alex"]) == 0
    out = capsys.readouterr().out
    assert "Keys are read one per line here: press Enter after each key." in out
    assert sorted(_labels(batch).values()) == ["different", "same"]


def test_a_terminal_reads_keys_one_at_a_time_into_the_named_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = _batch(tmp_path, pairs=PAIRS[:1])
    out = tmp_path / "mine.csv"
    pressed = ["2", "q"]
    monkeypatch.setattr("sys.stdin", SimpleNamespace(isatty=lambda: True))
    monkeypatch.setattr(TerminalKeys, "key", lambda self: pressed.pop(0))
    assert label_pairs.main([str(batch), "--labeller", "Alex", "--out", str(out)]) == 0
    assert "press Enter after each key" not in capsys.readouterr().out
    [pair] = check_file(out).pairs
    assert pair.label == "variant"


def test_ctrl_c_stops_and_says_everything_is_saved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = _batch(tmp_path, pairs=PAIRS[:2])
    _piped(monkeypatch, "1\n\x03\n")
    assert label_pairs.main([str(batch), "--labeller", "Alex"]) == 0
    out = capsys.readouterr().out
    assert "Stopped. Everything you labelled is saved in agree-1.alex.csv. Run the same command to carry on." in out
    assert list(_labels(batch).values()) == ["same"]


def test_run_as_a_script_it_exits_with_the_session(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    batch = _batch(tmp_path, pairs=PAIRS[:1])
    _piped(monkeypatch, "4\nright title has no storage\nq\n")
    monkeypatch.setattr("sys.argv", ["label_pairs.py", str(batch), "--labeller", "Alex"])
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(str(SCRIPT), run_name="__main__")
    assert stopped.value.code == 0
    [pair] = check_file(default_output(batch, "Alex")).pairs
    assert (pair.label, pair.notes) == ("unsure", "right title has no storage")
    assert "Why unsure?" in capsys.readouterr().out
