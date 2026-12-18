"""Conservative shell detection shared by HTML retrieval and Reader output."""

from __future__ import annotations

import re

from lxml import etree
from lxml import html as lxml_html


# Match entire notices, never mentions of JavaScript inside ordinary prose.
_JS_NOTICE = re.compile(
    r"(?:"
    r"you have javascript disabled|"
    r"javascript is (?:disabled|not enabled)|"
    r"javascript must be enabled(?: (?:in|on) (?:your |the )?browser(?: settings)?)?"
    r"(?:, otherwise (?:content(?: or functionality)?|functionality)"
    r" may be (?:limited(?: or unavailable)?|unavailable))?|"
    r"(?:please )?enable javascript(?: in (?:your |the )browser(?: settings)?)?"
    r"(?: (?:to (?:continue|view this (?:page|website)|use this (?:site|website|app))"
    r"|and (?:reload|refresh) (?:this |the )page))?|"
    r"you (?:need to|must) enable javascript to (?:run this app|use this (?:site|website))|"
    r"(?:this (?:site|website|page|app|application)) requires javascript"
    r"(?: to (?:run|work|function)(?: properly)?)?|"
    r"to use the site, you must enable javascript in the browser settings and reload the page"
    r")[.!]?",
    re.IGNORECASE,
)
_SECURITY_NOTICE = re.compile(
    r"(?:performing security verification|"
    r"this (?:website|site) uses a security service to protect against malicious bots|"
    r"this page is displayed while the (?:website|site) verifies you are not a bot"
    r")[.!]?",
    re.IGNORECASE,
)
_READING_LIMIT = re.compile(
    r"(?:"
    r"(?:please )?(?:subscribe|register|sign in|log in) to "
    r"(?:continue reading|(?:read|unlock|access) (?:this|the) (?:full )?(?:article|story))|"
    r"this (?:article|story) is (?:available )?for subscribers only|"
    r"you(?:['’]ve| have) reached your (?:free )?article limit"
    r")[.!]?", re.IGNORECASE,
)
# These controls and benefits are ambiguous without a separate reading limit.
# Match each bullet in full so an unrecognized benefit or lead preserves the page.
_SUBSCRIPTION_OFFER = re.compile(
    r"(?:"
    r"subscribe(?: now)?|already a subscriber\?(?: (?:sign|log) in)?|"
    r"register for (?:[\w-]+ ){1,4}now|"
    r"(?:start your )?free trial|[$€£]\d+(?:\.\d{2})?(?:/| per )(?:month|year|week)|"
    r"once (?:registered|subscribed), you can:|"
    r"read this article(?: and many more,)? (?:for free|free for \d+ days)"
    r"(?: with no (?:credit )?card(?: details)? required)?|"
    r"enjoy \d+ (?:[\w-]+ ){0,2}articles a day"
    r"(?: chosen (?:for you )?by (?:our |senior )?editors)?|"
    r"(?:explore|view|discover|see) (?:more |all (?:the )?|our (?:full range of )?)?"
    r"(?:offers|subscriptions|(?:subscription )?plans)(?: currently available in your country)?|"
    r"for (?:individuals|teams|businesses)"
    r")[.!]?", re.IGNORECASE,
)
_HOSTNAME = re.compile(
    r"(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}",
    re.IGNORECASE,
)
_NAVIGATION = re.compile(
    r"(?:(?:home|menu|navigation|about(?: us)?|contact(?: us)?|search|"
    r"sign in|log in|login|sign up|register|privacy(?: policy)?|"
    r"terms(?: of (?:use|service))?|cookie policy|skip to content|"
    r"region|select region|choose region|language|select language)"
    r"(?:\s*[|/•·›>]\s*|\s+|$))+",
    re.IGNORECASE,
)
# Only interpreted as options when a corresponding selector label is present.
# Unknown options/prose keep the page; this is not a geography/language classifier.
_REGION_OPTIONS = re.compile(
    r"(?:(?:all|global|worldwide|africa|americas|asia|europe|australia|"
    r"russia|kazakhstan|china|japan|india|united states|united kingdom|us|uk|eu)"
    r"(?:\s*[|/•·,]\s*|\s+|$))+", re.IGNORECASE,
)
_LANGUAGE_OPTIONS = re.compile(
    r"(?:(?:english|русский|қазақша|中文|日本語|deutsch|français|español)"
    r"(?:\s*[|/•·,]\s*|\s+|$))+", re.IGNORECASE,
)
_IMAGE = re.compile(r"!\[[^\]\n]*\]\([^\n]*?\)")
_LINK = re.compile(r"\[([^\]\n]*)\]\([^\n]*?\)")

# Reader can include whole menus, pricing cards and a footer around a single
# article heading. Keep this separate from checks on extracted HTML prose.
_OFFER_HEADING = re.compile(
    r"## (?:try (?:unlimited |full )?access|choose (?:a|your) plan|"
    r"(?:explore |view )?(?:our full range of |more )?(?:offers|subscriptions|"
    r"(?:subscription )?plans|pricing))[.!]?", re.I,
)
_FOOTER_HEADING = re.compile(r"## (?:useful links|quick links|footer|site (?:map|navigation))", re.I)
_PRICE = re.compile(
    r"(?:only |then )?[$€£]\d+(?:\.\d{2})?(?:/| per | for \d+ )(?:weeks?|months?|years?)\b",
    re.I,
)
_MENU_CONTROL = re.compile(
    r"(?:sections|most read|popular searches|show more [\w &-]+|"
    r"(?:open |close )?(?:side )?navigation menu[\w :.-]*|search[\w ]+search(?: bar)?(?: close)?)",
    re.I,
)
_PLAN_COPY = re.compile(
    r"(?:access to (?:\w+ ){1,3}articles? |(?:\w+ )?digital access (?:to|for) |"
    r"for (?:\w+ )?reading,? access |(?:pay|save|cancel) (?:a year|anytime|upfront) |"
    r"includes? (?:exclusive |unlimited )|check (?:whether|if) .{0,64}free access |"
    r"complete coverage$|terms (?:&|and) conditions\s+apply$)", re.I,
)
_PLAN_ACTION = re.compile(
    r"(?:subscribe(?: now)?|select|start (?:your |a )?(?:free )?trial|"
    r"keep reading for [$€£]\d+(?:\.\d{2})?|find out (?:more|why)|try for free)", re.I,
)


def _short_label(text: str) -> bool:
    return len(text) <= 100 and not re.search(r"[.!?](?:\s|$)", text)


def _reader_menu(lines: list[str], *, footer: bool = False) -> bool:
    """Validate surrounding navigation without treating long URLs as prose."""
    for line in lines:
        if len(line) > 8192:
            return False
        link = _LINK.fullmatch(line)
        if link and not _short_label(link[1]):
            return False
        # Ignore destinations only in a menu. Keep any text outside links.
        label = _LINK.sub("", _IMAGE.sub("", line)).strip(" *-#")
        if not label or _NAVIGATION.fullmatch(label) or _MENU_CONTROL.fullmatch(label):
            continue
        if footer and (
            (line.startswith(("## ", "### ")) and _short_label(line))
            or "©" in line or re.search(r"\b(?:code of practice|terms of use)\b", line, re.I)
        ):
            continue
        return False
    return True


def _plan_description(text: str) -> bool:
    return bool(_SUBSCRIPTION_OFFER.fullmatch(text) or _PLAN_COPY.match(text))


def _reader_offers(lines: list[str]) -> bool:
    """Require a plan section with commercial evidence and no independent prose."""
    if not lines or not _OFFER_HEADING.fullmatch(lines[0]):
        return False
    priced = False
    benefits = False
    for index, line in enumerate(lines):
        if len(line) > 1024:
            return False
        if benefits and line.startswith(("- ", "* ")) and "[" not in line and _short_label(line):
            continue
        benefits = False
        if line.startswith("## "):
            if not _OFFER_HEADING.fullmatch(line):
                return False
            continue
        if line.startswith("### "):
            # A card title needs a price or plan description directly below it.
            following = lines[index + 1] if index + 1 < len(lines) else ""
            if not _short_label(line) or not (_PRICE.fullmatch(following) or _plan_description(following)):
                return False
            continue
        visible = _IMAGE.sub("", line).strip()
        if not visible:
            continue
        label = _LINK.sub(r"\1 ", visible).strip()
        if re.fullmatch(r"(?:select\s+)?what['’]s included:?", label, re.I):
            benefits = True
            continue
        if not _LINK.sub("", visible).strip():
            if _PLAN_ACTION.fullmatch(label) or (_short_label(label) and _plan_description(lines[index - 1])):
                continue
            return False
        # A price and an unrelated fact may share the same Markdown paragraph.
        for part in re.split(r"(?<=[.!?])\s+", label):
            if _PRICE.fullmatch(part.rstrip(".")):
                priced = True
            elif not _plan_description(part):
                return False
    return priced


def _reader_subscription_shell(lines: list[str]) -> bool:
    """Look for one Markdown H1 immediately followed by a reading restriction."""
    headings = [i for i, line in enumerate(lines) if line.startswith("# ")]
    if len(headings) != 1:
        return False
    start = headings[0]
    if start + 1 >= len(lines) or len(lines[start + 1]) > 512:
        return False
    notice = _LINK.sub(r"\1", lines[start + 1]).strip("*")
    if not _READING_LIMIT.fullmatch(notice):
        return False
    end = next(
        (i for i in range(start + 2, len(lines)) if _FOOTER_HEADING.fullmatch(lines[i])),
        len(lines),
    )
    return (
        _reader_menu(lines[:start])
        and _reader_offers(lines[start + 2:end])
        and _reader_menu(lines[end:], footer=True)
    )


def _is_js_notice(line: str) -> bool:
    return all(_JS_NOTICE.fullmatch(part) for part in re.split(r"(?<=[.!?])\s+", line))


def _is_security_notice(line: str) -> bool:
    return all(_SECURITY_NOTICE.fullmatch(part) for part in re.split(r"(?<=[.!?])\s+", line))


def _is_subscription_shell(lines: list[str], title: str, markup: str) -> bool:
    if not any(_READING_LIMIT.fullmatch(line) for line in lines):
        return False

    # Only a leading headline can be set aside, never an arbitrary first paragraph.
    headline = ""
    for index, line in enumerate(lines):
        if _READING_LIMIT.fullmatch(line) or _NAVIGATION.fullmatch(line):
            continue
        if all(_SUBSCRIPTION_OFFER.fullmatch(part.strip()) for part in line.split("•")):
            continue
        if index:
            return False
        headline = line.casefold()

    if not markup:
        # Reader has no HTML structure to distinguish a heading from a short fact.
        return not headline or (headline == title and not re.search(r"[.!?\d]", headline))

    # Only inspect the DOM for an otherwise complete match. Plain text extraction
    # loses quote/code boundaries and <title> may describe the subscription page.
    parser = lxml_html.HTMLParser(encoding="utf-8", no_network=True, huge_tree=False)
    try:
        document = lxml_html.document_fromstring(markup.encode("utf-8"), parser=parser)
    except (etree.ParserError, etree.XMLSyntaxError):
        return False
    for node in document.iter("blockquote", "q", "pre", "code"):
        # A publisher may wrap the headline itself in quotation markup.
        if (node.tag in {"blockquote", "q"} and headline
                and next(node.iterancestors("h1"), None) is not None
                and " ".join(node.text_content().split()).casefold() == headline):
            continue
        return False
    if not headline:
        return True
    titles = [node.text_content() for node in document.xpath("(//h1)[1]")]
    titles.extend(document.xpath('./head/meta[@property="og:title" or @name="og:title"]/@content'))
    return any(headline == " ".join(value.split()).casefold() for value in titles)


def is_page_shell(text: str, *, title: str = "", markup: str = "") -> bool:
    """Reject only recognized notices/navigation with no other body remaining.

    Publisher metadata is not evidence of a body. Callers pass the extracted body
    separately, with the original HTML or Reader title to verify repeated headings.
    No minimum length or semantic sufficiency requirement applies to real text.
    This function decides acceptance only; accepted material is never rewritten.
    """
    raw_lines = text.splitlines()
    if not markup and "# " in text and _reader_subscription_shell(
        [line.rstrip() for line in raw_lines if line.strip()]
    ):
        return True
    lines = []
    for raw_line in raw_lines:
        # Long or code/quoted lines are ambiguous content, not a known shell.
        if len(raw_line) > 512 or raw_line.lstrip().startswith((">", "`", "~~~")):
            return False
        line = _LINK.sub(r"\1", _IMAGE.sub("", raw_line))
        line = re.sub(r"^\s*(?:#{1,6}\s+|[-*+]\s+)", "", line)
        line = " ".join(line.strip(" *_").split())
        if line and not re.fullmatch(r"[-=*_]+", line):
            lines.append(line)

    normalized_title = " ".join(title.split()).casefold()
    if _is_subscription_shell(lines, normalized_title, markup):
        return True

    has_region = any(line.casefold() in {"region", "select region", "choose region"} for line in lines)
    has_language = any(line.casefold() in {"language", "select language"} for line in lines)
    has_js_notice = any(_is_js_notice(line) for line in lines)
    has_security_notice = any(_is_security_notice(line) for line in lines)
    recognized_shell = False
    for line in lines:
        # Several notice sentences can share a paragraph after HTML extraction.
        if _is_js_notice(line) or _is_security_notice(line):
            recognized_shell = True
        elif _NAVIGATION.fullmatch(line):
            recognized_shell = True
        elif has_region and _REGION_OPTIONS.fullmatch(line):
            continue
        elif has_language and _LANGUAGE_OPTIONS.fullmatch(line):
            continue
        elif has_security_notice and _HOSTNAME.fullmatch(line):
            # Verification interstitials often repeat the protected hostname.
            # Other prose, including articles explaining these notices, stays.
            continue
        elif (
            has_js_notice and normalized_title and line.casefold() == normalized_title
            and not re.search(r"[.!?\d]", line)
        ):
            # Only a repeated site heading alongside a JS notice can be ignored.
            # A title can itself be a short status/release announcement.
            continue
        elif (
            re.match(r"^(?:select |choose )?region\s+", line, re.IGNORECASE)
            and _REGION_OPTIONS.fullmatch(re.sub(
                r"^(?:select |choose )?region\s+", "", line, flags=re.IGNORECASE,
            ))
        ):
            recognized_shell = True
        else:
            return False
    return recognized_shell
