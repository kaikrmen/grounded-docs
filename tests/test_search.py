import pytest

from grounded_docs.documents import Chunk
from grounded_docs.search import Index, reciprocal_rank_fusion
from grounded_docs.text import sentences, terms


def test_related_forms_share_a_stem() -> None:
    assert terms("calls calling called") == ["call"] * 3
    assert terms("batteries battery") == ["battery"] * 2
    assert terms("freezing freezes") == ["freez"] * 2


def test_numbers_and_times_stay_whole() -> None:
    assert terms("At 07:30, 1,500 litres.") == ["07:30", "1,500", "litr"]


def test_sentences_survive_wrapped_lines_and_numbered_lists() -> None:
    text = "Close the valve\nbefore noon. Then wait.\n\n1. Open the door.\n2. Go in.\n- Sit down"
    assert sentences(text) == [
        "Close the valve before noon.",
        "Then wait.",
        "1. Open the door.",
        "2. Go in.",
        "- Sit down",
    ]


def test_fusion_prefers_what_both_rankings_like() -> None:
    assert reciprocal_rank_fusion([[1, 2, 3], [4, 2, 5]])[0] == 2


def test_a_rare_word_beats_a_common_one() -> None:
    chunks = [Chunk("d", "", f"The station has a room {n}.") for n in range(5)]
    chunks.append(Chunk("d", "", "The station has a turbine."))
    _, passages = Index(chunks).search("station turbine")
    assert passages[0].chunk.text == "The station has a turbine."


def test_typing_mistakes_are_repaired(handbook: Index) -> None:
    _, passages = handbook.search("How do I start the genertor by hand?")
    assert passages[0].chunk.heading == "Starting the generator by hand"
    assert passages[0].support == 1.0


def test_unknown_words_lower_the_support(handbook: Index) -> None:
    _, known = handbook.search("Where is the generator?")
    _, mixed = handbook.search("Where is the quantum generator?")
    assert known[0].support == 1.0
    assert mixed[0].support < 0.6


@pytest.mark.parametrize("question", ["", "what is it?", "!!!", "\u00bfd\u00f3nde?"])
def test_questions_without_content_find_nothing_certain(handbook: Index, question: str) -> None:
    _, passages = handbook.search(question)
    assert max((p.support for p in passages), default=0.0) == 0.0


def test_an_empty_library_can_be_searched() -> None:
    assert Index([]).search("anything at all")[1] == []
