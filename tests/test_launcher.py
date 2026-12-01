"""Tests for the default command of the double-clickable executable (spec S1)."""

from launcher import with_default_command


def test_no_arguments_starts_the_dashboard():
    assert with_default_command([]) == ["serve"]


def test_serve_options_default_to_serve():
    assert with_default_command(["--demo", "--port", "9000"]) == ["serve", "--demo", "--port", "9000"]


def test_explicit_subcommand_is_kept():
    assert with_default_command(["scan"]) == ["scan"]
