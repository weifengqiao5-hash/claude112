import pytest

from xiaotudou.ui.indices import parse_indices


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("1,3,5-8", [1, 3, 5, 6, 7, 8]),
        (" 3 , 5 - 6 ", [3, 5, 6]),
        ("3,1-3,2", [3, 1, 2]),
        ("500", [500]),
    ],
)
def test_parse_indices(text, expected):
    assert parse_indices(text) == expected


@pytest.mark.parametrize("text", ["8-5", "1,a", "", "1,", "0", "501", "1--3"])
def test_parse_indices_invalid(text):
    with pytest.raises(ValueError, match="商品序号"):
        parse_indices(text)
