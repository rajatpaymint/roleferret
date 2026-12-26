"""Parsers on synthetic alert emails (tests/fixtures/*.eml: fictional companies, example addresses)."""
import email
from pathlib import Path

from roleferret_mail import iimjobs, linkedin, wellfound

FIX = Path(__file__).parent / "fixtures"


def load(name):
    return email.message_from_bytes((FIX / name).read_bytes())


def rows(jobs):
    return [(j.title, j.company, j.location, j.remote, j.url) for j in jobs]


def test_linkedin_html_cards_and_canonical_urls():
    assert rows(linkedin.parse(load("linkedin_alert.eml"))) == [
        ("Senior Product Manager", "Acme Robotics", "Bengaluru, Karnataka, India", False,
         "https://www.linkedin.com/jobs/view/1000000001/"),
        ("Product Manager, Payments", "Globex Fintech", "India", True, "https://www.linkedin.com/jobs/view/1000000002/"),
        ("Product Lead", "Initech Labs", "London, England, United Kingdom", False,
         "https://www.linkedin.com/jobs/view/1000000003/"),
    ]  # the closed-posting link and the search/unsubscribe links are not jobs


def test_linkedin_plain_text_fallback():
    assert rows(linkedin.parse(load("linkedin_text.eml"))) == [
        ("Head of Growth", "Umbrella Health", "Pune, Maharashtra, India", False, "https://www.linkedin.com/jobs/view/1000000011/"),
        ("Growth Marketing Manager", "Hooli Commerce", "Remote", True, "https://www.linkedin.com/jobs/view/1000000012/"),
    ]


def test_iimjobs_unwraps_click_tracking_and_drops_experience():
    assert rows(iimjobs.parse(load("iimjobs_recommended.eml"))) == [
        ("Head of Growth", "Acme Robotics", "Mumbai", False, "https://www.iimjobs.com/j/head-of-growth-acme-robotics-1234567"),
        ("Chief of Staff", "Globex Fintech", "Gurgaon/Gurugram", False,
         "https://www.iimjobs.com/j/chief-of-staff-globex-fintech-1234568"),
        ("VP Strategy", "Initech Labs", "Dubai", False, "https://www.iimjobs.com/j/vp-strategy-initech-1234569"),
    ]


def test_wellfound_digest():
    assert rows(wellfound.parse(load("wellfound_digest.eml"))) == [
        ("Senior Backend Engineer", "Globex Fintech", "Remote", True, "https://wellfound.com/jobs/2000001-senior-backend-engineer"),
        ("Founding Product Designer", "Acme Robotics", "Bengaluru", False,
         "https://wellfound.com/jobs/2000002-founding-product-designer"),
    ]


def test_parsers_ignore_non_job_mail():
    msg = email.message_from_string("From: x@example.com\nContent-Type: text/html\n\n<a href='https://example.org'>Hi</a>")
    assert linkedin.parse(msg) == iimjobs.parse(msg) == wellfound.parse(msg) == []
