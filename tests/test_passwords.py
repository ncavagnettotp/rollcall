"""Passwords, temporary passwords, and the username and name rules (accounts spec: Password rules,
Usernames and names; add-accounts design.md decisions 3 and 4)."""

import re

import pytest
from argon2 import PasswordHasher

from rollcall.accounts import passwords
from rollcall.accounts.passwords import (
    hash_password,
    make_temporary_password,
    name_problem,
    needs_rehash,
    normalize_username,
    password_problems,
    username_problem,
    verify_password,
    verify_unknown_account,
)

GOOD = "correct horse battery"  # 22 characters, used only in these tests


# --- hashing ------------------------------------------------------------------------------


def test_a_hashed_password_verifies_and_a_wrong_one_does_not():
    stored = hash_password(GOOD)
    assert verify_password(stored, GOOD)
    assert not verify_password(stored, GOOD + "!")
    assert not verify_password(stored, "")


def test_the_hash_is_argon2id_and_never_the_password():
    stored = hash_password(GOOD)
    assert stored.startswith("$argon2id$")
    assert GOOD not in stored


def test_two_hashes_of_the_same_password_differ():
    """Each hash has its own salt, so equal passwords can't be spotted in the database."""
    assert hash_password(GOOD) != hash_password(GOOD)


def test_a_damaged_stored_hash_just_fails_to_verify():
    assert not verify_password("not-a-hash", GOOD)
    assert not verify_password("", GOOD)


def test_a_current_hash_needs_no_rehash_and_a_weaker_one_does():
    assert not needs_rehash(hash_password(GOOD))
    weaker = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(GOOD)
    assert verify_password(weaker, GOOD)  # an older hash still signs in...
    assert needs_rehash(weaker)  # ...and is then replaced with a current one


def test_an_unknown_account_takes_a_real_verify_and_never_matches(monkeypatch):
    """A wrong username costs as much time as a wrong password (spec: Sign in)."""
    calls = []
    real_verify = passwords.verify_password

    def counting_verify(stored, password):
        calls.append((stored, password))
        return real_verify(stored, password)

    monkeypatch.setattr(passwords, "verify_password", counting_verify)
    assert verify_unknown_account(GOOD) is False
    [(stored, password)] = calls
    assert stored.startswith("$argon2id$") and password == GOOD


# --- password rules -----------------------------------------------------------------------


def test_eleven_characters_is_too_short():
    assert password_problems("x" * 11, "x" * 11) == {
        "password": "Use at least 12 characters; this one has 11."
    }


def test_the_mockup_message_for_eight_characters():
    assert password_problems("x" * 8, "x" * 8)["password"] == (
        "Use at least 12 characters; this one has 8."
    )


@pytest.mark.parametrize("length", [12, 200])
def test_twelve_to_two_hundred_characters_pass(length):
    assert password_problems("x" * length, "x" * length) == {}


def test_two_hundred_and_one_characters_is_too_long():
    assert password_problems("x" * 201, "x" * 201) == {
        "password": "Use at most 200 characters; this one has 201."
    }


def test_no_other_rules_spaces_and_any_characters_count():
    assert password_problems("  ünïcode ok  ", "  ünïcode ok  ") == {}


def test_an_empty_password_asks_for_one():
    assert password_problems("", "") == {"password": "Enter a password."}


def test_entries_that_differ_are_reported_beside_the_second():
    assert password_problems(GOOD, GOOD + " ") == {
        "password_again": "The two passwords are different."
    }


def test_both_problems_are_reported_together():
    """As in the first-admin errors mockup: too short and different, each beside its field."""
    assert password_problems("x" * 8, "y" * 8) == {
        "password": "Use at least 12 characters; this one has 8.",
        "password_again": "The two passwords are different.",
    }


def test_messages_never_contain_the_password():
    secret = "hunter2-secret"
    for problems in (password_problems(secret, secret + "x"), password_problems(secret, "")):
        assert all(secret not in message for message in problems.values())


# --- temporary passwords ------------------------------------------------------------------

TEMPORARY = re.compile(r"^[a-z]+-[a-z]+-[a-z]+-\d\d$")


def test_temporary_passwords_look_like_the_mockup_and_pass_the_rules():
    for _ in range(200):
        made = make_temporary_password()
        assert TEMPORARY.match(made), made
        assert len(made) >= 12
        assert password_problems(made, made) == {}


def test_a_thousand_temporary_passwords_are_all_different():
    assert len({make_temporary_password() for _ in range(1000)}) == 1000


def test_temporary_passwords_use_the_letters_only_words_of_the_list():
    assert len(passwords.WORDS) == 1295  # 1,296 less "yo-yo"
    assert "yo-yo" not in passwords.WORDS
    assert all(re.fullmatch(r"[a-z]{3,}", word) for word in passwords.WORDS)
    assert len(set(passwords.WORDS)) == len(passwords.WORDS)


def test_temporary_passwords_draw_from_the_whole_list():
    words = {part for _ in range(500) for part in make_temporary_password().split("-")[:3]}
    assert len(words) > 500  # 1,500 draws from 1,295 words: a narrow source would show here


# --- usernames ----------------------------------------------------------------------------

LETTERS_ONLY = "Use letters, digits, dots and dashes only, no spaces: e.g. marcus.o"


@pytest.mark.parametrize(
    ("typed", "stored"),
    [("marcus.o", "marcus.o"), ("Marcus.O", "marcus.o"), ("  jpike ", "jpike")],
)
def test_usernames_are_kept_trimmed_and_lowercase(typed, stored):
    assert normalize_username(typed) == stored
    assert username_problem(typed) is None


@pytest.mark.parametrize("typed", ["dana-w", "k2", "x" * 40, "7up"])
def test_good_usernames_have_no_problem(typed):
    assert username_problem(typed) is None


@pytest.mark.parametrize(
    ("typed", "message"),
    [
        ("marcus o", LETTERS_ONLY),
        ("dana_w", LETTERS_ONLY),
        ("dana@shop", LETTERS_ONLY),
        ("", "Enter a username."),
        ("   ", "Enter a username."),
        ("d", "Use at least 2 characters."),
        ("x" * 41, "Use at most 40 characters; this one has 41."),
        (".dana", "Start with a letter or a digit."),
        ("-dana", "Start with a letter or a digit."),
    ],
)
def test_bad_usernames_say_what_to_fix(typed, message):
    assert username_problem(typed) == message


def test_every_username_that_passes_fits_the_database_rule():
    """The same rule as the check on staff_accounts.username in 0001_accounts.sql."""
    database_rule = re.compile(r"^[a-z0-9][a-z0-9.-]{1,39}$")
    for typed in ["Marcus.O", " jpike ", "dana-w", "k2", "x" * 40, "a.b-c"]:
        assert username_problem(typed) is None
        assert database_rule.match(normalize_username(typed))


# --- names --------------------------------------------------------------------------------


@pytest.mark.parametrize("typed", ["Dana Whitfield", "  Inês Carvalho ", "x" * 80, "K"])
def test_good_names_have_no_problem(typed):
    assert name_problem(typed) is None


def test_an_empty_name_on_the_new_account_form():
    assert name_problem("  ") == (
        "Enter the person's name; it is shown beside every change they make."
    )


def test_an_empty_name_on_the_setup_form_speaks_to_the_person():
    assert name_problem("", yours=True) == (
        "Enter your name; it is shown beside every change you make."
    )


def test_a_long_name():
    assert name_problem("x" * 81) == "Use at most 80 characters; this one has 81."
