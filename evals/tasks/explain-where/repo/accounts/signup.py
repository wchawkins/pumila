from .models import User
from .validators import is_strong_password, is_valid_email


def sign_up(name, email, password):
    if not is_valid_email(email):
        raise ValueError("invalid email")
    if not is_strong_password(password):
        raise ValueError("weak password")
    return User(name, email)
