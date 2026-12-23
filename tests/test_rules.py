import inspect

import pytest

from snap_judgment.rules import make_call


@pytest.mark.parametrize(
    ("status", "practice", "v1", "v2"),
    [
        ("Questionable", "Full", "plays", "plays"),
        ("Questionable", "Limited", "no_call", "no_call"),
        ("Questionable", "DNP", "sits", "no_call"),
        ("Questionable", None, "no_call", "no_call"),
        ("Doubtful", "Full", "sits", "sits"),
        ("Doubtful", "Limited", "sits", "sits"),
        ("Doubtful", "DNP", "sits", "sits"),
        ("Doubtful", None, "sits", "sits"),
    ],
)
def test_every_combination(status, practice, v1, v2):
    assert make_call("v1", status, practice) == v1
    assert make_call("v2", status, practice) == v2


def test_rules_take_no_outcome():
    assert list(inspect.signature(make_call).parameters) == ["version", "status", "practice"]


@pytest.mark.parametrize("args", [("v9", "Doubtful", None), ("v2", "Out", "DNP")])
def test_unknown_input_is_an_error(args):
    with pytest.raises(ValueError):
        make_call(*args)
