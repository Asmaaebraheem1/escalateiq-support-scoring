"""Pure risk-scoring core.

Nothing in this package talks to Flask, the database or the network. Input is
text plus a context dict, output is points with human-readable reasons. That
property is what makes the score testable and reproducible in a courtroom.
"""
