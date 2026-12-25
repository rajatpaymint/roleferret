import pytest

from pipeline.models import RawJob
from pipeline.regions import classify


def job(location="", remote=False):
    return RawJob(company="Acme", title="Product Manager", location=location, url="https://x/1", source="t",
                  remote=remote)


@pytest.mark.parametrize("location,remote,board,expected", [
    ("Bengaluru, Karnataka", False, "global", "india"),
    ("Gurugram", False, "global", "india"),
    ("Remote - India", True, "global", "india"),
    ("New Delhi, India", False, "india", "india"),
    ("Remote", False, "global", "remote"),
    ("San Francisco, CA", True, "global", "remote"),
    ("Anywhere in the world", False, "global", "remote"),
    ("Worldwide", False, "india", "remote"),
    ("", False, "india", "india"),
    ("", False, "global", None),
    ("London, UK", False, "india", None),
    ("New York", False, "global", None),
])
def test_classify(location, remote, board, expected):
    assert classify(job(location, remote), board) == expected


def test_city_name_inside_word_does_not_count():
    assert classify(job("Punekar Street, Austin"), "global") is None
