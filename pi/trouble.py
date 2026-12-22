"""Errors that several parts share. A file of its own, because bridge.py is the main program
and importing from it would load it twice. MIT licence."""


class UnoTrouble(Exception):
    """The Uno did not do what was asked."""
