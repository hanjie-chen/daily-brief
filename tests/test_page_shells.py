"""Empty page shells must not stop retrieval recovery (no live services)."""

import json
from datetime import UTC, datetime
from html import escape

import pytest
import trafilatura

from daily_brief.article_fetcher import (
    ArticleFetchPolicy,
    ArticleFetchError,
    extract_html,
    fetch_article,
    fetch_jina_reader_text,
)
from daily_brief.article_fetcher.content import is_page_shell
from test_article_fetcher import (
    FakeResponse, make_jina_payload, make_wayback_payload, resolver_for,
)


URL = "https://example.com/incident/42"
TITLE = "Example Cloud"
JS_BODY = (
    "Example Cloud\nYou have JavaScript disabled\n"
    "To use the site, you must enable JavaScript in the browser settings and reload the page."
)
PASSIVE_JS_BODY = (
    "JavaScript must be enabled on your browser, otherwise content or functionality "
    "may be limited or unavailable."
)
NAV_BODY = (
    '[![Image 1: Example Cloud](https://example.com/logo.svg)]'
    '(https://example.com/ "Example Cloud")\n\n'
    "Region\n\nAll Russia Kazakhstan\n\nRegion"
)
FACT = "The storage API is unavailable in the western region."
READING_LIMIT = "Register to unlock this article"
SUBSCRIPTION_BODY = (
    f"{READING_LIMIT}\nRead this article for free\nRegister for Daily News now\n"
    "Once registered, you can: • Read this article and many more, free for 14 days "
    "with no card details required • Enjoy 5 selected articles a day chosen by our editors\n"
    "Explore more offers.\nExplore our full range of subscriptions.\n"
    "For individuals\nDiscover all the plans currently available in your country"
)
READER_OFFERS = """## Try unlimited access

Only $2 for 4 weeks

[Start your trial](/trial)

## Subscription plans

### Digital

$12 per month

Unlimited digital access to the archive.

[Select](/subscribe) What's included

* Daily newsletter
* Mobile app
"""
READER_NAV = "[Skip to main content](#main)\n* [World](/world)\n* [Science](/science)"
READER_FOOTER = "## Useful links\n\n### Help\n\n[Contact](/contact)[Privacy](/" + "x" * 600 + ")"
READER_WALL = (
    f"{READER_NAV}\n\n# > Observatory update\n\n{READING_LIMIT}\n\n"
    f"{READER_OFFERS}\n{READER_FOOTER}"
)
SECURITY_BODY = (
    "![Site icon](https://example.com/favicon.ico)\n\n"
    "## www.example.com\n\n## Performing security verification\n\n"
    "This website uses a security service to protect against malicious bots. "
    "This page is displayed while the website verifies you are not a bot."
)


def html_page(body):
    return (
        f"<html><head><title>{TITLE}</title>"
        '<meta name="description" content="Service availability and incident reports.">'
        "</head><body><main>"
        + "".join(f"<p>{escape(line)}</p>" for line in body.splitlines())
        + "</main></body></html>"
    )


def reader_response(body, title=TITLE):
    payload = json.loads(make_jina_payload(body, url=URL))
    payload["data"]["title"] = title
    return FakeResponse(
        json.dumps(payload).encode(), content_type="application/json",
        final_url=f"https://r.jina.ai/{URL}",
    )


@pytest.mark.parametrize("body", [
    JS_BODY,
    "You need to enable JavaScript to run this app.",
    "Please enable JavaScript. You have JavaScript disabled.",
    "This website requires JavaScript to function properly.",
    PASSIVE_JS_BODY,
    "JavaScript must be enabled.",
    "JavaScript must be enabled in your browser settings.",
    "JavaScript must be enabled in the browser, otherwise functionality may be unavailable.",
    NAV_BODY,
    "Home | About us | Contact | Privacy policy",
    "Region All Russia Kazakhstan",
    "[Home](/)\n[Search](/search)\n[Log in](/login)",
    "Language\nEnglish Deutsch Français",
    SECURITY_BODY,
    SECURITY_BODY.replace("website", "site").replace("www.example.com", "journal.example.org"),
    "Performing security verification",
    SUBSCRIPTION_BODY,
    "Subscribe to continue reading.\nAlready a subscriber? Sign in",
    "Sign in to read the full article",
    "This article is for subscribers only.\nStart your free trial\n$9.99/month",
    "You’ve reached your free article limit.\n[Subscribe now](/subscribe)",
    f"# {TITLE}\n[Subscribe to continue reading](/subscribe)",
    pytest.param(READER_WALL, id="reader-menu-and-plans"),
    f"# Observatory update\n\nSubscribe to continue reading.\n\n{READER_OFFERS}",
    "# Observatory update\n[Subscribe to continue reading](/start)\n\n## Pricing\n"
    "Only £2 for 3 weeks\nThen £8 per month. Cancel anytime during the trial.",
    f"{READER_NAV}\n# Weekly dispatch\nSign in to read the full article\n"
    "## Choose a plan\n$5/month\n[Subscribe](/start)",
])
def test_reader_rejects_known_shells(body):
    with pytest.raises(ArticleFetchError) as caught:
        fetch_jina_reader_text(
            URL, opener=lambda *args, **kwargs: reader_response(body),
            resolver=resolver_for({}),
        )
    assert caught.value.error_code == "empty_content"
    assert caught.value.method == "jina"


@pytest.mark.parametrize("body", [
    FACT,
    "All systems operational.",
    "v2 is out.",
    JS_BODY + "\n" + FACT,
    PASSIVE_JS_BODY + "\n" + FACT,
    PASSIVE_JS_BODY + " " + FACT,
    NAV_BODY + "\n" + FACT,
    "JavaScript is disabled by default in our sandbox.",
    "JavaScript must be enabled in our sandbox to reproduce the bug.",
    "JavaScript must be enabled on your browser for the benchmark to measure compilation.",
    "> " + PASSIVE_JS_BODY,
    "`" + PASSIVE_JS_BODY + "`",
    "The browser displays 'You have JavaScript disabled' when scripts are blocked.",
    'The message "Please enable JavaScript" is misleading.',
    "> Please enable JavaScript.",
    "`You have JavaScript disabled`",
    "```text\nYou have JavaScript disabled\n```",
    "# Enable JavaScript\nThe setting restores interactive charts.",
    "[An interesting project](/project)\n[Another useful project](/other)",
    "Region\nAll systems operational.",
    "Region\nUnknown option",
    "Home\nA short announcement.",
    SECURITY_BODY + "\n" + FACT,
    "The message 'Performing security verification' indicates a browser check.",
    "> This website uses a security service to protect against malicious bots.",
    "```text\n" + SECURITY_BODY + "\n```",
    '"Performing security verification"',
    "www.example.com",
    "Subscribe\nFree trial\nSign in",
    SUBSCRIPTION_BODY.replace(READING_LIMIT, "Subscribe now"),
    f"{FACT}\n{SUBSCRIPTION_BODY}",
    f"{SUBSCRIPTION_BODY}\nv2 is out.",
    f"{READING_LIMIT}. {FACT}",
    f"{READING_LIMIT}\nOnce registered, you can: • {FACT}",
    f"{READING_LIMIT}\nUnknown plan details",
    f"# Unverified title\n{READING_LIMIT}",
    f"> {READING_LIMIT}",
    f"`{READING_LIMIT}`",
    f'Our test displayed "{READING_LIMIT}" to half the readers.',
    f"The paywall doubled subscription revenue.\n{READING_LIMIT}",
])
def test_reader_preserves_short_facts_and_ambiguous_or_substantive_material(body):
    result = fetch_jina_reader_text(
        URL, opener=lambda *args, **kwargs: reader_response(body),
        resolver=resolver_for({}),
    )
    assert result == body


@pytest.mark.parametrize("body", [
    READER_WALL.replace(READING_LIMIT, "Subscribe now"),
    READER_WALL.replace(READING_LIMIT, f"> {READING_LIMIT}"),
    READER_WALL.replace(READING_LIMIT, f"v2 is out.\n\n{READING_LIMIT}"),
    READER_WALL.replace(READING_LIMIT, f"{READING_LIMIT}\n\n{FACT}"),
    READER_WALL.replace(READING_LIMIT, f"* [Dataset](/data)\n{READING_LIMIT}"),
    READER_WALL.replace(READING_LIMIT, f"{READING_LIMIT}\n\n## Results\n\n{FACT}"),
    READER_WALL.replace(READER_FOOTER, f"{FACT}\n\n{READER_FOOTER}"),
    READER_WALL.replace(READER_FOOTER, "## Resources\n\n* [Dataset](/data)"),
    READER_WALL.replace(READER_FOOTER, "[Research notes](/notes)"),
    READER_WALL.replace(READER_FOOTER, ("Long prose " * 80).strip()),
    READER_WALL.replace("### Digital", "### Digital\n\n" + FACT),
    READER_WALL.replace("$12 per month", "$12 per month. " + FACT),
    READER_WALL.replace("* Daily newsletter", "* Trading halted."),
    READER_WALL.replace("### Digital", "### Trading halted."),
    READER_WALL.replace(READER_FOOTER, "[Trading halted.](/report)"),
    READER_WALL.replace(READING_LIMIT, "    " + READING_LIMIT),
    READER_WALL.replace(READER_OFFERS, "## Subscription plans\n[Subscribe](/plans)"),
    READER_WALL.replace("# >", "Earlier findings.\n\n# >"),
    READER_WALL.replace("# >", "# First article\n\n# >"),
    READER_WALL.replace("# >", "##"),
    READER_WALL + "\n\n" + FACT,
    "```markdown\n" + READER_WALL + "\n```",
], ids=[
    "no-limit", "quoted-limit", "lead", "body-after-limit", "linked-lead", "article-section",
    "body-after-plans", "resource-section", "linked-body", "long-body", "body-inside-plans",
    "fact-after-price", "fact-in-list", "fact-in-heading", "linked-fact", "indented-code", "no-price",
    "text-before-heading", "multiple-headings", "no-heading", "text-after-footer", "fenced-code",
])
def test_reader_preserves_markdown_around_subscription_offers(body):
    assert fetch_jina_reader_text(
        URL, opener=lambda *args, **kwargs: reader_response(body), resolver=resolver_for({}),
    ) == body


@pytest.mark.parametrize("body", [JS_BODY, PASSIVE_JS_BODY, SECURITY_BODY, "Home\nAbout us\nContact\nPrivacy policy"])
def test_real_html_extractor_rejects_nonempty_shell_before_metadata(body):
    markup = html_page(body)
    # Regression must exercise a genuinely nonempty extraction, not mock it empty.
    assert trafilatura.extract(markup, favor_precision=True, include_comments=False)
    requests = []

    def opener(request, timeout):
        requests.append(request.full_url)
        return FakeResponse(markup.encode(), final_url=URL)

    with pytest.raises(ArticleFetchError) as caught:
        fetch_article(
            URL, opener=opener, resolver=resolver_for({}),
            policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
        )
    assert caught.value.error_code == "empty_content"
    assert requests == [URL]


@pytest.mark.parametrize("body", [FACT, JS_BODY + "\n" + FACT, SECURITY_BODY + "\n" + FACT, "Home\nContact\n" + FACT])
def test_real_html_extractor_keeps_short_body_and_publisher_metadata(body):
    result = extract_html(html_page(body))
    assert FACT in result
    assert "title: Example Cloud" in result
    assert "description: Service availability" in result


@pytest.mark.parametrize("body", [JS_BODY, PASSIVE_JS_BODY, SUBSCRIPTION_BODY])
def test_html_shell_recovers_via_reader(body):
    requests = []

    def opener(request, timeout):
        requests.append(request.full_url)
        if request.full_url == URL:
            return FakeResponse(html_page(body).encode(), final_url=URL)
        assert request.full_url == f"https://r.jina.ai/{URL}"
        return reader_response(FACT)

    result = fetch_article(URL, opener=opener, resolver=resolver_for({}))
    assert result.text == FACT
    assert result.method == "jina"
    assert result.fallback_reason == "empty_content"
    assert result.attempts == len(requests) == 2


@pytest.mark.parametrize("headline_source", ["h1", "quoted_h1", "og:title", "neither"])
@pytest.mark.parametrize("lead", ["", "v2 is out."])
def test_subscription_page_requires_verified_headline_and_no_lead(headline_source, lead):
    headline = "New data from the observatory"
    heading = {
        "h1": f"<h1>{headline}</h1>",
        "quoted_h1": f"<h1><blockquote>{headline}</blockquote></h1>",
    }.get(headline_source, f"<p>{headline}</p>")
    meta = f'<meta property="og:title" content="{headline}">' if headline_source == "og:title" else ""
    markup = html_page(SUBSCRIPTION_BODY).replace(
        f"<title>{TITLE}</title>", f"<title>Subscribe to read</title>{meta}"
    ).replace("<main>", f"<main>{heading}<p>{lead}</p>")
    extracted = extract_html(markup)
    assert headline in extracted and READING_LIMIT in extracted and lead in extracted

    def fetch():
        return fetch_article(
            URL, opener=lambda *args, **kwargs: FakeResponse(markup.encode(), final_url=URL),
            resolver=resolver_for({}),
            policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
        )

    if lead or headline_source == "neither":
        assert fetch().text == extracted
    else:
        with pytest.raises(ArticleFetchError) as caught:
            fetch()
        assert caught.value.error_code == "empty_content"


@pytest.mark.parametrize("tag", ["blockquote", "code"])
def test_html_quoted_reading_limit_is_not_a_subscription_page(tag):
    markup = f"<html><body><main><{tag}>{READING_LIMIT}</{tag}></main></body></html>"
    assert READING_LIMIT in extract_html(markup)
    result = fetch_article(
        URL, opener=lambda *args, **kwargs: FakeResponse(markup.encode(), final_url=URL),
        resolver=resolver_for({}),
        policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
    )
    assert READING_LIMIT in result.text


def test_noscript_notice_is_rejected_despite_publisher_metadata():
    markup = (
        f"<html><head><title>{TITLE}</title>"
        '<meta name="description" content="Service availability and incident reports.">'
        f"</head><body><noscript><div><div>{PASSIVE_JS_BODY}</div></div></noscript>"
        '<div id="root"></div><script src="/app.js"></script>'
        "</body></html>"
    )
    assert PASSIVE_JS_BODY in extract_html(markup)
    with pytest.raises(ArticleFetchError) as caught:
        fetch_article(
            URL,
            opener=lambda *args, **kwargs: FakeResponse(markup.encode(), final_url=URL),
            resolver=resolver_for({}),
            policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
        )
    assert caught.value.error_code == "empty_content"


@pytest.mark.parametrize("separator", ["\n", " "])
def test_html_notice_with_real_body_remains_usable(separator):
    markup = html_page(PASSIVE_JS_BODY + separator + FACT)
    result = fetch_article(
        URL,
        opener=lambda *args, **kwargs: FakeResponse(markup.encode(), final_url=URL),
        resolver=resolver_for({}),
        policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
    )
    assert PASSIVE_JS_BODY in result.text
    assert FACT in result.text
    assert result.method == "direct"


@pytest.mark.parametrize("reader_body", [
    NAV_BODY, SECURITY_BODY, PASSIVE_JS_BODY, pytest.param(READER_WALL, id="reader-plans"),
])
@pytest.mark.parametrize("archive_body", [FACT, JS_BODY, PASSIVE_JS_BODY, SECURITY_BODY, "Home\nAbout us\nContact"])
def test_reader_shell_continues_to_archive_and_archive_uses_same_check(archive_body, reader_body):
    requests = []
    timestamp = "20261012060000"
    replay_url = f"https://web.archive.org/web/{timestamp}id_/{URL}"

    def opener(request, timeout):
        requests.append(request.full_url)
        if request.full_url == URL:
            return FakeResponse(html_page(JS_BODY).encode(), final_url=URL)
        if request.full_url == f"https://r.jina.ai/{URL}":
            return reader_response(reader_body)
        if request.full_url.startswith("https://web.archive.org/cdx/"):
            return FakeResponse(
                make_wayback_payload([timestamp, URL, "text/html", "200", "HASH", "512"]),
                content_type="application/json", final_url=request.full_url,
            )
        assert request.full_url == replay_url
        return FakeResponse(html_page(archive_body).encode(), final_url=replay_url)

    kwargs = dict(
        opener=opener, resolver=resolver_for({}),
        wayback_not_before=datetime(2026, 10, 12, tzinfo=UTC),
        wayback_not_after=datetime(2026, 10, 13, tzinfo=UTC),
    )
    if archive_body == FACT:
        result = fetch_article(URL, **kwargs)
        assert FACT in result.text
        assert result.method == "wayback"
        assert result.material_origin == "archived_copy"
        assert result.attempts == 4
        assert result.fallback_reason == "empty_content"
    else:
        with pytest.raises(ArticleFetchError) as caught:
            fetch_article(URL, **kwargs)
        assert caught.value.error_code == "wayback_empty_content"
        assert caught.value.method == "wayback"
        assert caught.value.fallback_attempted
        assert caught.value.fallback_reason == "empty_content"
        assert caught.value.attempts == 4
    assert len(requests) == 4


def test_title_alone_does_not_establish_shell_and_unknown_text_is_preserved():
    assert not is_page_shell("A brief fact", title="A brief fact")
    assert not is_page_shell("Home\n" + "A" * 513)
    assert is_page_shell("You have JavaScript disabled", title="You have JavaScript disabled")


@pytest.mark.parametrize("notice", ["Home", "Please enable JavaScript.", READING_LIMIT])
@pytest.mark.parametrize("fact", ["All systems operational.", "v2 is out."])
def test_reader_preserves_fact_that_is_also_the_page_title(notice, fact):
    body = f"{fact}\n{notice}" if notice == READING_LIMIT else f"{notice}\n{fact}"
    assert fetch_jina_reader_text(
        URL, opener=lambda *args, **kwargs: reader_response(body, title=fact),
        resolver=resolver_for({}),
    ) == body


@pytest.mark.parametrize("channel", ["html", "reader"])
def test_size_limit_still_precedes_shell_rejection(channel):
    from daily_brief.article_fetcher import ArticleFetchPolicy

    with pytest.raises(ArticleFetchError) as caught:
        if channel == "reader":
            fetch_jina_reader_text(
                URL, opener=lambda *args, **kwargs: reader_response(JS_BODY),
                resolver=resolver_for({}), max_bytes=32,
            )
        else:
            fetch_article(
                URL, opener=lambda *args, **kwargs: FakeResponse(html_page(JS_BODY).encode(), final_url=URL),
                resolver=resolver_for({}), extracted_max_bytes=32,
                policy=ArticleFetchPolicy(jina_enabled=False, wayback_enabled=False),
            )
    assert caught.value.error_code in {"response_too_large", "extracted_content_too_large"}


@pytest.mark.parametrize(("reader_body", "archive_body"), [
    (NAV_BODY, JS_BODY),
    (SECURITY_BODY, JS_BODY),
    (SUBSCRIPTION_BODY, SUBSCRIPTION_BODY),
    pytest.param(READER_WALL, SUBSCRIPTION_BODY, id="reader-plans-then-archive-wall"),
])
def test_shells_exhaust_source_channels_then_attempt_search_and_report_no_body(reader_body, archive_body):
    from daily_brief.generation.material import prepare_candidate_material
    from daily_brief.models import Candidate, Story
    from daily_brief.time_window import TimeWindow

    requests = []
    searches = []
    timestamp = "20261012060000"
    replay = f"https://web.archive.org/web/{timestamp}id_/{URL}"

    class Finder:
        provider = "test"

        def __init__(self, name):
            self.name = name

        def find(self, candidate):
            searches.append(self.name)
            return []

    def opener(request, timeout):
        requests.append(request.full_url)
        if request.full_url == URL:
            return FakeResponse(html_page(JS_BODY).encode(), final_url=URL)
        if request.full_url == f"https://r.jina.ai/{URL}":
            return reader_response(reader_body)
        if request.full_url.startswith("https://web.archive.org/cdx/"):
            return FakeResponse(
                make_wayback_payload([timestamp, URL, "text/html", "200", "HASH", "512"]),
                content_type="application/json", final_url=request.full_url,
            )
        assert request.full_url == replay
        return FakeResponse(html_page(archive_body).encode(), final_url=replay)

    candidate = Candidate(Story(
        "algolia", "123", "Storage service outage", URL,
        "https://news.ycombinator.com/item?id=123", "2026-10-12T01:00:00Z", 100, 20,
    ))
    window = TimeWindow(
        datetime(2026, 10, 12, tzinfo=UTC), datetime(2026, 10, 13, tzinfo=UTC), "2026-10-13",
    )
    available = prepare_candidate_material(
        candidate,
        lambda url, **kwargs: fetch_article(url, opener=opener, resolver=resolver_for({}), **kwargs),
        None, Finder("alternate"), window, same_article_finder=Finder("same_article"),
    )
    assert not available
    assert searches == ["same_article", "alternate"]
    assert len(requests) == 4
    assert candidate.story.fetched_text == ""
    assert candidate.article_retrieval.status == "failed"
    assert candidate.article_retrieval.fallback_reason == "empty_content"
    assert candidate.article_retrieval.error_code == "wayback_empty_content"
