from __future__ import annotations

import pytest

from pipeline.discovery import companies as dc
from pipeline.discovery.companies import normalise_domain


@pytest.mark.parametrize("raw,expected", [
    ("https://www.Acme.com/careers?x=1", "acme.com"),
    ("acme.io", "acme.io"),
    ("jobs.acme.co.in/path", "acme.co.in"),
    ("", None), (None, None), ("10.0.0.1", None), ("http://192.168.1.5/x", None),
    ("https://www.linkedin.com/company/acme", None),
    ("https://github.com/acme", None), ("x.com/acme", None), ("en.wikipedia.org/wiki/Acme", None),
    ("https://play.google.com/store/apps/x", None), ("localhost", None),
    # shared hosting keeps the full host; a bare platform suffix is rejected
    ("https://acme.vercel.app/x", "acme.vercel.app"), ("www.foo.wixsite.com/site", "foo.wixsite.com"),
    ("acme.github.io", "acme.github.io"), ("a.b.netlify.app", "b.netlify.app"), ("vercel.app", None),
    ("github.io", None), ("acme.framer.website", "acme.framer.website"), ("x.notion.site", "x.notion.site"),
    # two-level public suffixes
    ("shop.acme.co.uk", "acme.co.uk"), ("acme.com.au", "acme.com.au"), ("www.acme.com.sg", "acme.com.sg"),
    ("iitb.ac.in", "iitb.ac.in"), ("co.in", None), ("com.au", None),
    # rejected hosts
    ("lnkd.in/abc", None), ("https://mca.gov.in/x", None), ("x.nic.in", None), ("sites.google.com/view/a", None),
    ("https://www.amazon.com/acme", None), ("apple.com", None), ("microsoft.com", None), ("google.com", None),
])
def test_normalise_domain(raw, expected):
    assert normalise_domain(raw) == expected



@pytest.mark.parametrize("raw,expected", [
    ("Acme", ("Acme", "ok")),
    ("Biddano Fund 2 Acquired Exited Closed", ("Biddano", "cleaned")),
    ("Ally Io Acquired", ("Ally Io", "cleaned")),
    ("Acme logo", ("Acme", "cleaned")),
    ("Acme – link to website", ("Acme", "cleaned")),
    ("Acme - Link to website", ("Acme", "cleaned")),
    ("Acme (opens in a new tab)", ("Acme", "cleaned")),
    ("Visit Acme website", ("Acme", "cleaned")),
    ("Akeyless - The Secrets Management Company", ("Akeyless", "cleaned")),
    ("Alphalife Sciences| Ai Powered Clinical Research Platform", ("Alphalife Sciences", "cleaned")),
    ("Arya 2 Ec1D1423 6Bf6 42Ab 8Dea 4Fa96Dd1C5D4", ("Arya", "cleaned")),
    ("Investor Login", ("", "nav")), ("Log in", ("", "nav")), ("Blog", ("", "nav")), ("Read more", ("", "nav")),
    ("Careers", ("", "nav")), ("Apply", ("", "nav")), ("portal", ("", "nav")), ("Home", ("", "nav")),
    ("Nuitee Enabling All Companies To Build Travel Solutions", ("", "junk")),
    ("A" * 61, ("", "junk")), ("", ("", "junk")),
    ("Visito", ("Visito", "ok")), ("ClosedLoop", ("ClosedLoop", "ok")), ("Voyager Portal", ("Voyager Portal", "ok")),
])
def test_clean_name(raw, expected):
    assert dc.clean_name(raw) == expected
