"""a picture put into an Office document gets a plain alternative text, never the picture's file path (it holds the account name)."""
import inspect

import officecom


class FakeShape:
    def __init__(self):
        self.puts = []

    def put(self, name, value):
        self.puts.append((name, value))


def test_the_alternative_text_is_the_plain_sentence():
    shape = FakeShape()
    officecom._neutral_alt(shape)
    assert shape.puts == [("AlternativeText", "Picture from Sidenote")]


def test_a_program_that_refuses_the_property_still_gets_the_picture():
    class Refuses:
        def put(self, name, value):
            raise OSError("not supported")

    officecom._neutral_alt(Refuses())  # no exception


def test_every_picture_insert_sets_the_neutral_text():
    for fn in (officecom._in_word, officecom._in_powerpoint, officecom._in_excel):
        assert "_neutral_alt(" in inspect.getsource(fn), fn.__name__
