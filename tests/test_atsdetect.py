from __future__ import annotations

import pytest

from pipeline.atsdetect import detect

CASES = [
    # greenhouse
    ("https://boards.greenhouse.io/razorpaysoftwareprivatelimited/jobs/123", ("greenhouse", "razorpaysoftwareprivatelimited")),
    ("https://job-boards.greenhouse.io/twinhealth/jobs/6303929004", ("greenhouse", "twinhealth")),
    ("https://job-boards.eu.greenhouse.io/Groww/jobs/55", ("greenhouse", "groww")),
    ("https://boards-api.greenhouse.io/v1/boards/sigmoid/jobs?content=true", ("greenhouse", "sigmoid")),
    ("https://boards.greenhouse.io/embed/job_app?for=appier&token=1", ("greenhouse", "appier")),
    ("https://acme.com/careers?gh_jid=123&for=acmeinc", ("greenhouse", "acmeinc")),
    # lever
    ("https://jobs.lever.co/paytm/abc-123", ("lever", "paytm")),
    ("https://jobs.eu.lever.co/meesho", ("lever", "meesho")),
    ("https://api.lever.co/v0/postings/cred?mode=json", ("lever", "cred")),
    # lever slugs are case-sensitive (api.lever.co/v0/postings/Sprinto works, /sprinto 404s)
    ("https://jobs.lever.co/Sprinto/abc", ("lever", "Sprinto")),
    ("https://api.lever.co/v0/postings/Sprinto?mode=json", ("lever", "Sprinto")),
    ("https://jobs.eu.lever.co/MeeSho", ("lever", "MeeSho")),
    # ashby
    ("https://jobs.ashbyhq.com/sarvam/uuid/application", ("ashby", "sarvam")),
    ("https://jobs.ashbyhq.com/atlan", ("ashby", "atlan")),
    ("https://jobs.ashbyhq.com/Sarvam/uuid", ("ashby", "Sarvam")),
    ("https://api.ashbyhq.com/posting-api/job-board/Atlan", ("ashby", "Atlan")),
    ("https://Lokal.workable.com/", ("workable", "lokal")),
    # workable
    ("https://apply.workable.com/lokal-app/j/ABC123/", ("workable", "lokal-app")),
    ("https://exponent-energy.workable.com/", ("workable", "exponent-energy")),
    # smartrecruiters (case kept)
    ("https://jobs.smartrecruiters.com/PHONEPELIMITED/743999-role", ("smartrecruiters", "PHONEPELIMITED")),
    ("https://careers.smartrecruiters.com/Freshworks", ("smartrecruiters", "Freshworks")),
    ("https://careers.smartrecruiters.com/oneclick-ui/company/Swiggy/publication/x", ("smartrecruiters", "Swiggy")),
    # recruitee
    ("https://lenskartcareers.recruitee.com/o/some-role", ("recruitee", "lenskartcareers")),
    ("https://acme.recruitee.com/", ("recruitee", "acme")),
    # keka
    ("https://jupiter.keka.com/careers/jobdetails/1", ("keka", "jupiter")),
    ("https://Signzy.keka.com/careers", ("keka", "signzy")),
    # zoho
    ("https://agnikul.zohorecruit.in/jobs/Careers/123", ("zoho", "agnikul")),
    ("https://auxoai.zohorecruit.com/jobs/Careers", ("zoho", "auxoai")),
    # freshteam
    ("https://zolve.freshteam.com/jobs/abc", ("freshteam", "zolve")),
    ("https://acme.freshteam.com/jobs", ("freshteam", "acme")),
    # kula
    ("https://careers.kula.ai/cashfree/123", ("kula", "cashfree")),
    ("https://careers.kula.ai/acme", ("kula", "acme")),
    ("https://careers.kula.ai/CashFree/1", ("kula", "CashFree")),
    # rippling
    ("https://ats.rippling.com/asite/jobs/uuid", ("rippling", "asite")),
    ("https://ats.rippling.com/api/v2/board/asite/jobs", ("rippling", "asite")),
    ("https://acme.rippling-ats.com/jobs", ("rippling", "acme")),
    ("https://ats.rippling.com/ASite/jobs/uuid", ("rippling", "ASite")),
    ("https://ats.rippling.com/api/v2/board/ASite/jobs", ("rippling", "ASite")),
    ("https://ats.rippling.com/en-GB/asite/jobs/uuid", ("rippling", "asite")),
    ("https://ats.rippling.com/fr/asite/jobs", ("rippling", "asite")),
    ("https://Acme.rippling-ats.com/jobs", ("rippling", "acme")),
    ("https://Acme.breezy.hr/json", ("breezy", "acme")),
    ("https://Acme.bamboohr.com/jobs", ("bamboohr", "acme")),
    ("https://Acme.teamtailor.com/jobs", ("teamtailor", "acme")),
    ("https://Acme.zohorecruit.in/jobs", ("zoho", "acme")),
    ("https://Acme.freshteam.com/jobs", ("freshteam", "acme")),
    ("https://Acme.recruitee.com/", ("recruitee", "acme")),
    # breezy
    ("https://creative-capsule.breezy.hr/p/abc-role", ("breezy", "creative-capsule")),
    ("https://acme.breezy.hr/json", ("breezy", "acme")),
    # bamboohr
    ("https://exaze.bamboohr.com/careers/12", ("bamboohr", "exaze")),
    ("https://acme.bamboohr.com/jobs/view.php?id=1", ("bamboohr", "acme")),
    # teamtailor
    ("https://73strings.teamtailor.com/jobs/123-x", ("teamtailor", "73strings")),
    ("https://acme.teamtailor.com/jobs", ("teamtailor", "acme")),
]


@pytest.mark.parametrize("url,expected", CASES)
def test_detect(url, expected):
    assert detect(url) == expected


@pytest.mark.parametrize("url", [
    "https://in.indeed.com/cmp/Brick&Bolt/jobs?jk=1cff87b4eddc1761",
    "https://in.linkedin.com/jobs/view/associate-director-4499940813",
    "https://pwhr.darwinbox.in/ms/candidate/careers/a1",
    "https://idfy.turbohire.co/",
    "https://acme.wd3.myworkdayjobs.com/en-US/External/job/x",
    "https://acme.com/careers?gh_jid=123",  # no board param
    "https://www.keka.com/careers",
    "https://careers.keka.com/x",
    "https://jobs.lever.co/",
    "https://boards.greenhouse.io/",
    "https://example.com/jobs",
    "",
    "not a url",
    None,
])
def test_detect_none(url):
    assert detect(url) is None
