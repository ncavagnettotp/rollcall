"""Passwords and the other details staff sign in with: hashing, the rules and their messages, and
temporary passwords. See add-accounts design.md decisions 3 and 4.

Passwords are stored only as argon2id hashes (argon2-cffi's defaults). Rule messages say what to
fix and never repeat what was typed.
"""

import re
import secrets
from functools import cache
from pathlib import Path

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError

HASHER = PasswordHasher()

PASSWORD_MIN = 12
PASSWORD_MAX = 200
USERNAME_MIN = 2
USERNAME_MAX = 40
NAME_MAX = 80

# The EFF short word list 2.0 (vendored, see static/vendor/VENDORED.txt): "1111<tab>aardvark".
WORD_LIST = Path(__file__).parent / "eff-short-wordlist-2.0.txt"


def _letters_only_words() -> tuple[str, ...]:
    """The list's words made only of letters, so a temporary password reads word-word-word-58
    (this leaves out "yo-yo")."""
    words = (line.split("\t")[1] for line in WORD_LIST.read_text().splitlines())
    return tuple(word for word in words if word.isascii() and word.isalpha())


WORDS = _letters_only_words()


# --- hashing ------------------------------------------------------------------------------


def hash_password(password: str) -> str:
    return HASHER.hash(password)


def verify_password(stored_hash: str, password: str) -> bool:
    """True when the password matches. A damaged stored hash is simply no match."""
    try:
        return HASHER.verify(stored_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def needs_rehash(stored_hash: str) -> bool:
    """True when the hash was made with weaker settings than today's; re-hash after sign-in."""
    return HASHER.check_needs_rehash(stored_hash)


@cache
def _unknown_account_hash() -> str:
    return HASHER.hash(secrets.token_urlsafe(32))


def verify_unknown_account(password: str) -> bool:
    """For a username with no account: does a real verify so the answer takes as long as a wrong
    password does, and always returns False."""
    verify_password(_unknown_account_hash(), password)
    return False


# --- rules --------------------------------------------------------------------------------


def _too_long(limit: int, length: int) -> str:
    return f"Use at most {limit} characters; this one has {length}."


def password_problems(password: str, again: str) -> dict[str, str]:
    """What is wrong with a new password typed twice, by field: "password", "password_again".
    No rules beyond length: any characters count, spaces included."""
    problems = {}
    if not password:
        problems["password"] = "Enter a password."
    elif len(password) < PASSWORD_MIN:
        problems["password"] = (
            f"Use at least {PASSWORD_MIN} characters; this one has {len(password)}."
        )
    elif len(password) > PASSWORD_MAX:
        problems["password"] = _too_long(PASSWORD_MAX, len(password))
    if password and again != password:
        problems["password_again"] = "The two passwords are different."
    return problems


USERNAME_CHARACTERS = re.compile(r"[a-z0-9.-]+")


def normalize_username(typed: str) -> str:
    """Usernames are kept trimmed and in lowercase, so signing in ignores case."""
    return typed.strip().lower()


def username_problem(typed: str) -> str | None:
    """What is wrong with a username, or None. Matches the database's check on
    staff_accounts.username."""
    username = normalize_username(typed)
    if not username:
        return "Enter a username."
    if not USERNAME_CHARACTERS.fullmatch(username):
        return "Use letters, digits, dots and dashes only, no spaces: e.g. marcus.o"
    if len(username) < USERNAME_MIN:
        return f"Use at least {USERNAME_MIN} characters."
    if len(username) > USERNAME_MAX:
        return _too_long(USERNAME_MAX, len(username))
    if not username[0].isalnum():
        return "Start with a letter or a digit."
    return None


def name_problem(typed: str, *, yours: bool = False) -> str | None:
    """What is wrong with a person's name, or None. yours: the setup form, where people give
    their own name."""
    name = typed.strip()
    if not name:
        if yours:
            return "Enter your name; it is shown beside every change you make."
        return "Enter the person's name; it is shown beside every change they make."
    if len(name) > NAME_MAX:
        return _too_long(NAME_MAX, len(name))
    return None


# --- temporary passwords ------------------------------------------------------------------


def make_temporary_password() -> str:
    """Three words and two digits, like cobalt-river-lamp-58: easy to read out, at least 14
    characters. Used until the person chooses their own at the first sign-in."""
    words = [secrets.choice(WORDS) for _ in range(3)]
    return "-".join([*words, f"{secrets.randbelow(100):02d}"])
