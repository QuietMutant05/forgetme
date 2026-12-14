"""ForgetMe: a privacy ledger for AI apps.

Tracks what an AI app does with each user's data (which records, for which
purpose, for how long), enforces consent and retention, deletes data from every
place it lives (raw store, search index, trained model) and produces a signed
certificate that the deletion happened and was checked.
"""

__version__ = "0.1.0"
