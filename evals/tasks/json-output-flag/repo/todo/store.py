"""The todo list, kept in memory for this demo."""
from dataclasses import dataclass


@dataclass
class Item:
    title: str
    done: bool = False


def load():
    return [Item("write report", True), Item("email Sam"), Item("book flights")]
