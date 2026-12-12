from dataclasses import dataclass


@dataclass
class User:
    name: str
    email: str
    active: bool = True
