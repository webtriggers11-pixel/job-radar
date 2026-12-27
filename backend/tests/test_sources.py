from datetime import UTC, datetime

import httpx
import pytest
from pydantic import ValidationError

from app.profile import AdzunaConfig, AdzunaSearch, BoardCompany
from app.sources.adzuna import AdzunaSource, parse_adzuna
from app.sources.ashby import parse_ashby
from app.sources.greenhouse import GreenhouseSource, parse_greenhouse
from app.sources.http import get_json, safe_error
from app.sources.lever import PAGE_SIZE, LeverSource, parse_lever
from app.sources.text import html_to_text
from tests.helpers import load_fixture


def mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


# ── parsers ──


def test_parse_greenhouse():
    jobs = parse_greenhouse(load_fixture("greenhouse_jobs.json"), BoardCompany(slug="acme"))
    first = jobs[0]
    assert first.source == "greenhouse"
    assert first.external_id == "acme:4001"
    assert first.title == "Python Backend Engineer"
    assert first.company == "Acme Labs"  # company_name from the API
    assert first.location == "Pune, Maharashtra, India"
    assert first.description_level == "full"
    assert "FastAPI & PostgreSQL" in first.description
    assert "alert" not in first.description  # scripts dropped
    assert first.posted_at.isoformat() == "2026-12-15T04:49:42-05:00"
    second = jobs[1]
    assert second.company == "acme"  # falls back to the slug
    assert second.description is None


def test_parse_greenhouse_name_from_profile_wins():
    jobs = parse_greenhouse(
        load_fixture("greenhouse_jobs.json"), BoardCompany(slug="acme", name="Acme")
    )
    assert jobs[0].company == "Acme"


def test_parse_lever():
    jobs = parse_lever(load_fixture("lever_postings.json"), BoardCompany(slug="beta", name="Beta"))
    first = jobs[0]
    assert first.external_id == "beta:a1b2c3d4-0000-4000-8000-000000000001"
    assert first.title == "Backend Developer (Django)"
    assert first.location == "Mumbai"
    assert first.posted_at == datetime.fromtimestamp(1788199939.703, UTC)
    assert "Requirements" in first.description and "Django REST" in first.description
    assert first.salary_text == "INR 1200000-1800000 per year salary"
    assert jobs[1].location == "Remote"
    assert jobs[1].posted_at is None and jobs[1].salary_text is None


def test_parse_ashby():
    jobs = parse_ashby(load_fixture("ashby_board.json"), BoardCompany(slug="gamma", name="Gamma"))
    assert [j.title for j in jobs] == ["Senior Python Engineer", "QA Engineer"]  # unlisted skipped
    assert jobs[0].external_id == "gamma:7458d4e9-da2e-47bd-98cb-adfda43d4201"
    assert jobs[0].location == "Bengaluru (Remote)"
    assert jobs[0].salary_text == "₹30L - ₹45L"
    assert jobs[1].external_id == "gamma:11111111-0000-4000-8000-000000000003"  # id from URL
    assert jobs[1].description == "Test things"
    assert jobs[1].location == "Pune"


def test_parse_adzuna():
    jobs = parse_adzuna(load_fixture("adzuna_search.json"))
    first = jobs[0]
    assert first.external_id == "6011411817"
    assert first.title == "Python Backend Engineer"
    assert first.company == "Acme Labs Pvt Ltd"
    assert first.description_level == "partial"
    assert first.apply_type == "job_board"
    assert first.salary_text == "1500000-2500000 INR (estimated)"
    second = jobs[1]
    assert second.company == "Unknown company"
    assert second.posted_at is None and second.salary_text is None


@pytest.mark.parametrize(
    ("html", "escaped", "expected"),
    [
        (None, False, None),
        ("", False, None),
        ("<p>One</p><p>Two</p>", False, "One\nTwo"),
        ("&lt;b&gt;Bold&lt;/b&gt; &amp;amp; more", True, "Bold & more"),
        ("<style>p{}</style>Text&nbsp;here", False, "Text here"),
    ],
)
def test_html_to_text(html, escaped, expected):
    assert html_to_text(html, escaped=escaped) == expected


# ── http ──


def test_get_json_retries_then_succeeds():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else httpx.Response(200, json={"ok": 1})

    sleeps = []
    assert get_json(mock_client(handler), "https://x.test/", sleep=sleeps.append) == {"ok": 1}
    assert len(calls) == 3 and sleeps == [1.0, 2.0]


def test_get_json_gives_up_after_three_retries():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(429)

    with pytest.raises(httpx.HTTPStatusError):
        get_json(mock_client(handler), "https://x.test/", sleep=lambda _: None)
    assert len(calls) == 4  # first try + 3 retries


def test_get_json_does_not_retry_404():
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(404)

    with pytest.raises(httpx.HTTPStatusError):
        get_json(mock_client(handler), "https://x.test/", sleep=lambda _: None)
    assert len(calls) == 1


def test_get_json_retries_timeouts():
    calls = []

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ReadTimeout("slow", request=request)
        return httpx.Response(200, json=[])

    assert get_json(mock_client(handler), "https://x.test/", sleep=lambda _: None) == []


def test_safe_error_hides_url_and_key():
    request = httpx.Request("GET", "https://api.test/?app_key=SECRET123")
    exc = httpx.HTTPStatusError("bad", request=request, response=httpx.Response(401))
    assert safe_error(exc) == "HTTP 401"
    assert "SECRET123" not in safe_error(httpx.ConnectError("SECRET123", request=request))
    assert safe_error(httpx.ReadTimeout("SECRET123", request=request)) == "timeout"


# ── sources ──


def test_one_bad_company_does_not_stop_the_others():
    payload = load_fixture("greenhouse_jobs.json")

    def handler(request):
        if "/missing/" in request.url.path:
            return httpx.Response(404)
        return httpx.Response(200, json=payload)

    companies = [BoardCompany(slug="missing"), BoardCompany(slug="acme")]
    result = GreenhouseSource(mock_client(handler), companies, delay=0).fetch()
    assert len(result.jobs) == 2
    assert result.errors == {"greenhouse:missing": "HTTP 404"}


def test_lever_pages_through_results():
    def handler(request):
        skip = int(request.url.params["skip"])
        count = PAGE_SIZE if skip == 0 else 3
        items = [
            {"id": f"id{skip + i}", "text": "Dev", "hostedUrl": f"https://l/{skip + i}"}
            for i in range(count)
        ]
        return httpx.Response(200, json=items)

    result = LeverSource(mock_client(handler), [BoardCompany(slug="beta")], delay=0).fetch()
    assert len(result.jobs) == PAGE_SIZE + 3
    assert result.errors == {}


def test_adzuna_sends_params_and_hides_key_in_errors(monkeypatch):
    seen = []

    def handler(request):
        seen.append(dict(request.url.params))
        if request.url.params.get("where") == "Pune":
            return httpx.Response(500)
        return httpx.Response(200, json=load_fixture("adzuna_search.json"))

    config = AdzunaConfig(
        searches=[
            AdzunaSearch(what="python", where="Mumbai"),
            AdzunaSearch(what="python", where="Pune"),
        ]
    )
    source = AdzunaSource(mock_client(handler), config, "ID", "SECRET123", delay=0)
    monkeypatch.setattr("app.sources.http.time.sleep", lambda _: None)
    result = source.fetch()
    assert len(result.jobs) == 2
    assert seen[0]["app_key"] == "SECRET123" and seen[0]["max_days_old"] == "14"
    assert seen[0]["where"] == "Mumbai" and seen[0]["sort_by"] == "date"
    assert result.errors == {"adzuna:python@Pune:p1": "HTTP 500"}
    assert "SECRET123" not in str(result.errors)


STRATEGY_KEYWORDS = [
    "python developer", "python backend developer", "django developer",
    "django rest framework", "fastapi developer", "backend engineer python",
    "python api developer",
]  # fmt: skip


def test_adzuna_searches_every_keyword_in_every_location():
    config = AdzunaConfig(
        keywords=STRATEGY_KEYWORDS,
        locations=["Mumbai", "Pune"],
        searches=[AdzunaSearch(what="Python Developer", where="mumbai")],  # a repeat
    )
    found = [(s.what, s.where) for s in config.all_searches()]
    assert len(found) == 14
    assert found[:2] == [("python developer", "Mumbai"), ("python developer", "Pune")]


def test_adzuna_without_locations_searches_all_india():
    config = AdzunaConfig(keywords=["python developer"])
    assert [(s.what, s.where) for s in config.all_searches()] == [("python developer", None)]


@pytest.mark.parametrize(
    "word", ["CMMS developer", "EAM", "Maximo", "IFS consultant", "SAP python"]
)
def test_blocked_words_are_never_search_terms(word):
    with pytest.raises(ValidationError, match="must not be an Adzuna search word"):
        AdzunaConfig(keywords=[word])
    with pytest.raises(ValidationError):
        AdzunaConfig(searches=[AdzunaSearch(what=word)])


def test_teams_and_steam_are_not_blocked():
    AdzunaConfig(keywords=["python developer teams", "steam"])  # whole words only


def test_adzuna_stops_at_max_requests(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request.url.params["what"])
        return httpx.Response(200, json=load_fixture("adzuna_search.json"))

    config = AdzunaConfig(keywords=STRATEGY_KEYWORDS, locations=["Mumbai"], max_requests=3)
    monkeypatch.setattr("app.sources.http.time.sleep", lambda _: None)
    result = AdzunaSource(mock_client(handler), config, "ID", "KEY", delay=0).fetch()
    assert len(calls) == 3
    assert result.errors == {}  # a limit reached is not a failure
    assert result.notes == {"adzuna": "stopped at 3 requests (max_requests)"}


# ── Workable and SmartRecruiters (STRATEGY section 9) ──


def test_parse_workable():
    from app.sources.workable import parse_workable

    jobs = parse_workable(load_fixture("workable_account.json"), BoardCompany(slug="example"))
    first, second = jobs
    assert (first.source, first.external_id, first.title) == (
        "workable", "example:AB12CD", "Python Backend Developer",
    )  # fmt: skip
    assert first.company == "Example Labs" and first.location == "Pune, Maharashtra, India"
    assert first.description_level == "full" and "Django" in first.description
    assert first.posted_at == datetime(2026, 12, 20, tzinfo=UTC)
    assert second.location == "India (Remote)" and second.description_level == "partial"


def test_workable_failure_is_per_company(monkeypatch):
    from app.sources.workable import WorkableSource

    def handler(request):
        if "/bad" in request.url.path:
            return httpx.Response(404, json={"error": "not-found"})
        assert request.url.params["details"] == "true"
        return httpx.Response(200, json=load_fixture("workable_account.json"))

    monkeypatch.setattr("app.sources.http.time.sleep", lambda _: None)
    companies = [BoardCompany(slug="bad"), BoardCompany(slug="example")]
    result = WorkableSource(mock_client(handler), companies, delay=0).fetch()
    assert len(result.jobs) == 2 and result.errors == {"workable:bad": "HTTP 404"}


def test_workable_keeps_india_and_remote_jobs_within_the_age_limit():
    from app.sources.workable import parse_workable

    payload = load_fixture("workable_account.json")
    payload["jobs"].append(
        {
            "title": "Python Developer",
            "shortcode": "US1",
            "country": "United States",
            "city": "Austin",
            "published_on": "2026-12-22",
            "url": "https://x.test/us",
        }
    )
    payload["jobs"].append({"title": "Python Developer", "shortcode": "OLD", "country": "India",
                            "published_on": "2026-10-01", "url": "https://x.test/old"})  # fmt: skip
    since = datetime(2026, 12, 13, tzinfo=UTC)
    codes = [j.external_id for j in parse_workable(payload, BoardCompany(slug="e"), since)]
    assert codes == ["e:AB12CD", "e:EF34GH"]  # India, and remote; not US, not old


def _sr_handler(calls):
    def handler(request):
        calls.append(request.url.path)
        if request.url.path.endswith("/postings"):
            assert request.url.params["country"] == "in"
            assert request.url.params["releasedAfter"] == "2026-12-13T06:00:00Z"
            return httpx.Response(200, json=load_fixture("smartrecruiters_list.json"))
        return httpx.Response(200, json=load_fixture("smartrecruiters_posting.json"))

    return handler


def test_smartrecruiters_reads_descriptions_only_for_wanted_titles(monkeypatch):
    from app.sources.smartrecruiters import SmartRecruitersSource

    calls = []
    monkeypatch.setattr("app.sources.smartrecruiters.time.sleep", lambda _: None)
    source = SmartRecruitersSource(
        mock_client(_sr_handler(calls)), [BoardCompany(slug="ExampleCo")], delay=0,
        wanted=lambda title: "python" in title.lower(),
        now=lambda: datetime(2026, 12, 27, 6, 0, tzinfo=UTC),
    )  # fmt: skip
    result = source.fetch()
    python, hr = result.jobs
    assert calls == ["/v1/companies/ExampleCo/postings", "/v1/companies/ExampleCo/postings/744001"]
    assert python.description_level == "full"
    assert (
        "Build FastAPI services." in python.description and "We are great" not in python.description
    )
    assert python.url == "https://jobs.smartrecruiters.com/ExampleCo/744001"
    assert python.location == "Pune, MH, India" and python.company == "Example Co"
    assert python.external_id == "ExampleCo:744001"
    assert hr.description is None and hr.description_level == "partial"  # filtered later
    assert result.errors == {} and result.notes == {}


def test_smartrecruiters_caps_detail_requests(monkeypatch):
    from app.sources import smartrecruiters

    calls = []
    monkeypatch.setattr("app.sources.smartrecruiters.time.sleep", lambda _: None)
    monkeypatch.setattr(smartrecruiters, "MAX_DETAILS", 0)
    source = smartrecruiters.SmartRecruitersSource(
        mock_client(_sr_handler(calls)), [BoardCompany(slug="ExampleCo")], delay=0,
        now=lambda: datetime(2026, 12, 27, 6, 0, tzinfo=UTC),
    )  # fmt: skip
    result = source.fetch()
    assert len(calls) == 1 and len(result.jobs) == 2
    assert "first 0 matching jobs" in result.notes["smartrecruiters"]
    assert result.errors == {}  # a cap is a note, not a problem


def test_new_sources_run_twice_without_duplicates(session, monkeypatch):
    from sqlalchemy import func, select

    from app.models import Job, JobSource
    from app.services.pipeline import collect
    from app.sources.smartrecruiters import SmartRecruitersSource
    from app.sources.workable import WorkableSource

    def handler(request):
        if "workable" in request.url.host:
            return httpx.Response(200, json=load_fixture("workable_account.json"))
        if request.url.path.endswith("/postings"):
            return httpx.Response(200, json=load_fixture("smartrecruiters_list.json"))
        return httpx.Response(200, json=load_fixture("smartrecruiters_posting.json"))

    monkeypatch.setattr("app.sources.smartrecruiters.time.sleep", lambda _: None)
    now = lambda: datetime(2026, 12, 27, tzinfo=UTC)  # noqa: E731
    client = mock_client(handler)
    sources = [
        WorkableSource(client, [BoardCompany(slug="example")], 0, now=now),
        SmartRecruitersSource(client, [BoardCompany(slug="ExampleCo")], 0, now=now),
    ]
    first = collect(session, sources)
    second = collect(session, sources)
    assert first.counts["workable"]["new"] == 2 and first.counts["smartrecruiters"]["new"] == 2
    assert second.counts["workable"]["new"] == 0 and second.counts["smartrecruiters"]["new"] == 0
    assert session.scalar(select(func.count()).select_from(Job)) == 4
    assert session.scalar(select(func.count()).select_from(JobSource)) == 4
    assert first.errors == second.errors == {}
