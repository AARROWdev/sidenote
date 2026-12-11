"""A line of words under a dialog's form (a note, a size, a reason something cannot be done, what was just done) that sits on a glass panel from the look
(skin.py: `QLabel#note`), in the red of the look for a problem (`say(text, True)`). Empty, it has no panel. `setText` keeps the panel in step with the words."""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QLabel


class Note(QLabel):
    def __init__(self, text: str = "", parent=None):
        super().__init__(text, parent)
        self.setObjectName("note")
        self.setTextFormat(Qt.PlainText)  # (a note is words, never a tag: nothing in it can load a picture from elsewhere)
        self.setWordWrap(True)
        self._empty_look()

    def _empty_look(self):
        self.setProperty("empty", not self.text())
        self.style().unpolish(self)
        self.style().polish(self)

    def setText(self, text: str):
        """Plain words: the red of an earlier problem does not stay on them."""
        self.say(text)

    def say(self, text: str, problem: bool = False):
        """The words, in the look's color for a problem or the plain one."""
        super().setText(text)
        self.setProperty("bad", problem)
        self._empty_look()


class Said(str):
    """A sentence for the person that carries, as `.problem`, whether it tells of a failure (a plain str has none: `problem_of`)."""
    problem = False

    def __new__(cls, text: str, problem: bool = False):
        s = super().__new__(cls, text)
        s.problem = problem
        return s


def problem_of(sentence) -> bool:
    return bool(getattr(sentence, "problem", False))
