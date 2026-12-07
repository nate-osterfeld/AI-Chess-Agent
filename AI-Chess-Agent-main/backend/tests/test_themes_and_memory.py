import asyncio

from agents import SQLiteSession

from themes import recurring_themes, themes_prompt_block


def write_log(path, lines):
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def test_recurring_themes_counts_case_insensitively(tmp_path):
    log = tmp_path / "training_log.txt"
    write_log(log, [
        "[2026-12-01 10:00] White (Move 12): Hanging Piece",
        "[2026-12-01 10:00] Black (Move 7): hanging piece",
        "[2026-12-02 10:00] White (Move 3): Fork",
        "garbage line that must be ignored",
        "[2026-12-03 10:00] White (Move 20): Hanging Piece",
    ])
    assert recurring_themes(str(log)) == [("Hanging Piece", 3)]


def test_no_log_means_no_prompt_block(tmp_path):
    assert recurring_themes(str(tmp_path / "missing.txt")) == []
    assert themes_prompt_block(str(tmp_path / "missing.txt")) == ""


def test_prompt_block_mentions_themes(tmp_path):
    log = tmp_path / "t.txt"
    write_log(log, ["[x] White (Move 1): Pin", "[x] Black (Move 2): Pin"])
    block = themes_prompt_block(str(log))
    assert "Pin (x2)" in block and "recurring" in block.lower()


def test_chat_memory_survives_a_restart(tmp_path):
    """Phase 4 evidence: a NEW SQLiteSession object (as after a backend restart) sees old turns."""
    db = str(tmp_path / "chess_coach_memory.db")

    async def first_process():
        s = SQLiteSession("session_123", db)
        await s.add_items([{"role": "user", "content": "Why was Nxe5 a blunder?"},
                           {"role": "assistant", "content": "It hangs the knight to the pawn on d6."}])

    async def after_restart():
        s = SQLiteSession("session_123", db)       # brand-new object, same file and session id
        return await s.get_items()

    asyncio.run(first_process())
    items = asyncio.run(after_restart())
    assert [i["content"] for i in items][0] == "Why was Nxe5 a blunder?" and len(items) == 2

    async def other_session():
        return await SQLiteSession("another_session", db).get_items()

    assert asyncio.run(other_session()) == []      # memory is keyed per session_id
