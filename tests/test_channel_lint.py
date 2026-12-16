import importlib.util
from pathlib import Path

spec = importlib.util.spec_from_file_location("common_q_t", Path(__file__).resolve().parents[1] / "channel" / "jobs" / "daily" / "common_q.py")
cq = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cq)


def beats(*lines):
    return [{"dialogue": [("S1", x) for x in lines]}]


def test_un_is_refused_because_the_voice_says_en():
    for line in ("உன்ன மாதிரி நல்லவங்க ஊர்லயே இல்லை!", "உனக்கு மிட்டாய் வேண்டாமா?", "உன் பட்டம் அழகா பறக்குது!"):
        assert any("உன்" in p and "என்" in p for p in cq.lint(beats(line))), line


def test_nee_ungal_and_names_are_fine_and_an_opt_out_exists():
    assert cq.lint(beats("அம்மா மாதிரி நல்லவங்க ஊர்லயே இல்லை!", "நீ தான் ராஜா!", "உங்க பட்டம் அழகா பறக்குது!")) == []
    assert cq.lint(beats("உன் பட்டம் அழகா பறக்குது!"), allow_words=("உன்",)) == []


def test_ponga_is_rejected_unless_allowed():
    assert any("போங்" in p for p in cq.lint(beats("போங்க! இது என் வயல்!")))
    assert cq.lint(beats("போ! இது என் வயல்!", "போடா!")) == []
    assert cq.lint(beats("போங்க!"), allow_words=("போங்க",)) == []
