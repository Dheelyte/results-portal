"""D132: a phrase's placeholders filled from the pupil's record."""

from app.services.narrative import fill_phrase

PHRASE = "{name} takes pride in {his} work. {He} asks for help, and I thank {him}. {His} {topic}."


def test_a_boy_s_phrase() -> None:
    assert fill_phrase(PHRASE, first_name="Chidi", sex="M") == (
        "Chidi takes pride in his work. He asks for help, and I thank him. His {topic}."
    )


def test_a_girl_s_phrase() -> None:
    assert fill_phrase(PHRASE, first_name="Ada", sex="F") == (
        "Ada takes pride in her work. She asks for help, and I thank her. Her {topic}."
    )


def test_with_no_sex_recorded_only_the_name_is_filled() -> None:
    assert fill_phrase(PHRASE, first_name="Ada", sex=None) == (
        "Ada takes pride in {his} work. {He} asks for help, and I thank {him}. {His} {topic}."
    )


def test_other_placeholders_and_plain_text_are_left_alone() -> None:
    assert fill_phrase("Testing on {day} at {time}.", first_name="Ada", sex="F") == (
        "Testing on {day} at {time}."
    )
