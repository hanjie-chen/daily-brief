from __future__ import annotations

import gzip
import io
import json
import os
import subprocess
import sys
import zlib
from time import monotonic
from urllib.parse import urlparse
from urllib.request import Request

from ..pdf_workers.adobe_pdf_extractor import (
    DEFAULT_CONNECT_TIMEOUT_MS as ADOBE_CONNECT_TIMEOUT_MS,
    DEFAULT_READ_TIMEOUT_MS as ADOBE_READ_TIMEOUT_MS,
    credentials_status as adobe_credentials_status,
)
from .challenges import _challenge_from_headers, _is_challenge_page
from .content import is_page_shell
from .contracts import (
    DEFAULT_ADOBE_PDF_TIMEOUT_SECONDS,
    ArticleFetchError,
    ArticleFetchResult,
    LOGGER,
)
from .extract import extract_html
from .http_safety import (
    _enforce_extracted_limit,
    _read_bounded,
    _validate_public_http_url,
)
from .source_evidence import extract_html_source_evidence


GITHUB_RAW_CONTENT_TYPE = "application/vnd.github.raw+json"
PDF_CONTENT_TYPES = {
    "application/pdf",
    "application/octet-stream",
    "binary/octet-stream",
}


def _read_wayback_response(response, max_bytes: int) -> bytes:
    """Bound both wire bytes and decoded bytes, even if identity was requested."""
    content_encoding = response.headers.get("Content-Encoding", "").strip().lower()
    if content_encoding not in {"", "identity", "gzip"}:
        raise ArticleFetchError(
            f"Wayback returned an unsupported content encoding: {content_encoding[:80]!r}",
            error_code="wayback_unsupported_content_encoding",
            method="wayback",
        )
    payload = _read_bounded(response, max_bytes)
    if content_encoding != "gzip":
        return payload
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(payload)) as decoded:
            return _read_bounded(decoded, max_bytes)
    except (OSError, EOFError, zlib.error) as exc:
        raise ArticleFetchError(
            "Wayback returned invalid or truncated gzip content",
            error_code="wayback_invalid_content_encoding",
            method="wayback",
        ) from exc


def _fetch_direct_response(
    request: Request,
    *,
    opener,
    resolver,
    timeout_seconds: int,
    html_max_bytes: int,
    pdf_max_bytes: int,
    extracted_max_bytes: int,
    pdf_max_pages: int,
    pdf_parse_timeout_seconds: int,
    pdf_address_space_bytes: int,
    adobe_pdf_enabled: bool = True,
    adobe_pdf_timeout_seconds: int = DEFAULT_ADOBE_PDF_TIMEOUT_SECONDS,
    decode_wayback_encoding: bool = False,
    source_evidence_url: str | None = None,
) -> ArticleFetchResult:
    expects_pdf = urlparse(request.full_url).path.lower().endswith(".pdf")
    with opener(request, timeout=timeout_seconds) as response:
        final_url = response.geturl()
        _validate_public_http_url(final_url, resolver)
        header_challenge = _challenge_from_headers(response.headers)
        if header_challenge:
            raise ArticleFetchError(
                "article response was a browser verification challenge page",
                error_code=header_challenge,
            )
        content_type = response.headers.get_content_type().lower()
        if content_type == "text/html":
            raw_limit = html_max_bytes
        elif content_type == "application/pdf":
            raw_limit = pdf_max_bytes
        elif content_type in PDF_CONTENT_TYPES and expects_pdf:
            raw_limit = pdf_max_bytes
        elif content_type == "text/plain":
            raw_limit = extracted_max_bytes
        else:
            raise ArticleFetchError(
                f"unsupported article content type: {content_type}",
                error_code="unsupported_content_type",
            )
        payload = (
            _read_wayback_response(response, raw_limit)
            if decode_wayback_encoding
            else _read_bounded(response, raw_limit)
        )
        charset = response.headers.get_content_charset() or "utf-8"

    if content_type == "text/html":
        markup = payload.decode(charset, errors="replace")
        if _is_challenge_page(final_url, raw_html=markup):
            raise ArticleFetchError(
                "article response was a browser verification challenge page",
                error_code="challenge_page",
                extractor="trafilatura",
            )
        source_evidence = extract_html_source_evidence(markup, source_evidence_url or final_url)
    else:
        source_evidence = None

    result = _extract_response_payload(
        payload,
        content_type=content_type,
        charset=charset,
        method="direct",
        extracted_max_bytes=extracted_max_bytes,
        pdf_max_pages=pdf_max_pages,
        pdf_parse_timeout_seconds=pdf_parse_timeout_seconds,
        pdf_address_space_bytes=pdf_address_space_bytes,
        adobe_pdf_enabled=adobe_pdf_enabled,
        adobe_pdf_timeout_seconds=adobe_pdf_timeout_seconds,
        expects_pdf=expects_pdf,
        allow_octet_stream_pdf=True,
    )
    if _is_challenge_page(final_url, text=result.text):
        raise ArticleFetchError(
            "extracted article text was a browser verification challenge page",
            error_code="challenge_page",
            extractor=result.extractor,
        )
    return ArticleFetchResult(
        text=result.text,
        method=result.method,
        fallback_reason=result.fallback_reason,
        extractor=result.extractor,
        attempts=result.attempts,
        retrieved_url=final_url,
        source_evidence=source_evidence or result.source_evidence,
    )


def _extract_response_payload(
    payload: bytes,
    *,
    content_type: str,
    charset: str,
    method: str,
    extracted_max_bytes: int,
    pdf_max_pages: int,
    pdf_parse_timeout_seconds: int,
    pdf_address_space_bytes: int,
    expects_pdf: bool = False,
    allow_octet_stream_pdf: bool = False,
    adobe_pdf_enabled: bool = True,
    adobe_pdf_timeout_seconds: int = DEFAULT_ADOBE_PDF_TIMEOUT_SECONDS,
) -> ArticleFetchResult:
    has_pdf_magic = payload.startswith(b"%PDF-")
    is_pdf_type = content_type == "application/pdf" or (
        allow_octet_stream_pdf and content_type in PDF_CONTENT_TYPES and expects_pdf
    )

    if expects_pdf and content_type not in PDF_CONTENT_TYPES:
        raise ArticleFetchError(
            f"PDF content type does not match: {content_type}",
            error_code="pdf_content_type_mismatch",
            extractor="pypdf",
        )
    if is_pdf_type:
        if not has_pdf_magic:
            raise ArticleFetchError(
                "PDF response is missing the %PDF- file signature",
                error_code="pdf_magic_mismatch",
                extractor="pypdf",
            )
        text, extractor, fallback_reason = _extract_pdf_payload(
            payload,
            max_pages=pdf_max_pages,
            max_text_bytes=extracted_max_bytes,
            pypdf_timeout_seconds=pdf_parse_timeout_seconds,
            address_space_bytes=pdf_address_space_bytes,
            adobe_pdf_enabled=adobe_pdf_enabled,
            adobe_pdf_timeout_seconds=adobe_pdf_timeout_seconds,
        )
        return ArticleFetchResult(
            text=text,
            method=method,
            extractor=extractor,
            fallback_reason=fallback_reason,
        )

    if has_pdf_magic:
        raise ArticleFetchError(
            f"PDF file returned non-PDF content type: {content_type}",
            error_code="pdf_content_type_mismatch",
            extractor="pypdf",
        )

    if content_type == "text/html":
        markup = payload.decode(charset, errors="replace")
        try:
            text = extract_html(markup)
        except Exception as exc:
            raise ArticleFetchError(
                f"HTML extraction failed: {exc}",
                error_code="html_extraction_failed",
                extractor="trafilatura",
            ) from exc
        extractor = "trafilatura"
        source_evidence = extract_html_source_evidence(markup, "")
    elif content_type.startswith("text/") or content_type in {
        "application/json",
        GITHUB_RAW_CONTENT_TYPE,
    }:
        text = _normalize_document_text(
            payload.decode(charset, errors="replace")
        )
        extractor = "plain_text"
        source_evidence = None
    else:
        raise ArticleFetchError(
            f"unsupported article content type: {content_type}",
            error_code="unsupported_content_type",
        )

    if not text:
        raise ArticleFetchError(
            "article response contained no extractable text",
            error_code="empty_content",
            extractor=extractor,
        )
    _enforce_extracted_limit(text, extracted_max_bytes, extractor=extractor)
    if content_type == "text/html":
        # Exclude our labeled publisher metadata from the body acceptance check.
        body = text
        title = ""
        if text.startswith("Page metadata (publisher-provided context, not article body):\n"):
            metadata, separator, extracted_body = text.partition("\n\nExtracted body:\n")
            if separator:
                body = extracted_body
                title = next((line[7:] for line in metadata.splitlines() if line.startswith("title: ")), "")
        if is_page_shell(body, title=title, markup=markup):
            raise ArticleFetchError(
                "article response contained only page notices or navigation",
                error_code="empty_content",
                extractor=extractor,
            )
    return ArticleFetchResult(
        text=text,
        method=method,
        extractor=extractor,
        source_evidence=source_evidence,
    )


def _extract_pdf_payload(
    payload: bytes,
    *,
    max_pages: int,
    max_text_bytes: int,
    pypdf_timeout_seconds: int,
    address_space_bytes: int,
    adobe_pdf_enabled: bool = True,
    adobe_pdf_timeout_seconds: int = DEFAULT_ADOBE_PDF_TIMEOUT_SECONDS,
) -> tuple[str, str, str]:
    credential_state = (
        adobe_credentials_status(os.environ) if adobe_pdf_enabled else "disabled"
    )
    fallback_reason = ""
    if credential_state == "configured":
        adobe_started = monotonic()
        try:
            text = _extract_pdf_with_adobe_in_subprocess(
                payload,
                max_pages=max_pages,
                max_text_bytes=max_text_bytes,
                timeout_seconds=adobe_pdf_timeout_seconds,
                address_space_bytes=address_space_bytes,
            )
        except ArticleFetchError as exc:
            adobe_duration = monotonic() - adobe_started
            fallback_reason = exc.error_code
            LOGGER.warning(
                "component=pdf_extract extractor=adobe_pdf_to_markdown "
                "status=failed code=%s duration=%.3fs fallback=pypdf",
                exc.error_code,
                adobe_duration,
            )
        else:
            adobe_duration = monotonic() - adobe_started
            LOGGER.info(
                "component=pdf_extract extractor=adobe_pdf_to_markdown "
                "status=success duration=%.3fs",
                adobe_duration,
            )
            return text, "adobe_pdf_to_markdown", ""
    elif credential_state == "incomplete":
        fallback_reason = "adobe_pdf_credentials_incomplete"
        LOGGER.warning(
            "component=pdf_extract extractor=adobe_pdf_to_markdown "
            "status=disabled code=%s fallback=pypdf",
            fallback_reason,
        )

    try:
        text = _extract_pdf_in_subprocess(
            payload,
            max_pages=max_pages,
            max_text_bytes=max_text_bytes,
            timeout_seconds=pypdf_timeout_seconds,
            address_space_bytes=address_space_bytes,
        )
    except ArticleFetchError as exc:
        if not fallback_reason:
            raise
        raise ArticleFetchError(
            str(exc),
            error_code=exc.error_code,
            extractor=exc.extractor,
            fallback_attempted=True,
            fallback_reason=fallback_reason,
        ) from exc
    if fallback_reason:
        LOGGER.warning(
            "component=pdf_extract extractor=pypdf status=success "
            "fallback_from=adobe code=%s",
            fallback_reason,
        )
    else:
        LOGGER.info(
            "component=pdf_extract extractor=pypdf status=success "
            "adobe_status=%s",
            credential_state,
        )
    return text, "pypdf", fallback_reason


def _extract_pdf_with_adobe_in_subprocess(
    payload: bytes,
    *,
    max_pages: int,
    max_text_bytes: int,
    timeout_seconds: int,
    address_space_bytes: int,
) -> str:
    command = [
        sys.executable,
        "-m",
        "daily_brief.pdf_workers.adobe_pdf_extractor",
        str(max_pages),
        str(max_text_bytes),
        str(ADOBE_CONNECT_TIMEOUT_MS),
        str(ADOBE_READ_TIMEOUT_MS),
        str(address_space_bytes),
    ]
    try:
        completed = subprocess.run(
            command,
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ArticleFetchError(
            "Adobe PDF to Markdown timed out",
            error_code="adobe_pdf_timeout",
            extractor="adobe_pdf_to_markdown",
        ) from exc

    if completed.returncode != 0:
        raise ArticleFetchError(
            "Adobe PDF worker subprocess failed",
            error_code="adobe_pdf_worker_failed",
            extractor="adobe_pdf_to_markdown",
        )
    try:
        result = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArticleFetchError(
            "Adobe PDF worker subprocess returned an invalid result",
            error_code="adobe_pdf_worker_failed",
            extractor="adobe_pdf_to_markdown",
        ) from exc

    if result.get("status") != "success":
        raise ArticleFetchError(
            str(result.get("message") or "Adobe PDF extraction failed"),
            error_code=str(
                result.get("error_code") or "adobe_pdf_conversion_failed"
            ),
            extractor="adobe_pdf_to_markdown",
        )
    text = str(result.get("text") or "").strip()
    if not text:
        raise ArticleFetchError(
            "Adobe PDF to Markdown returned empty content",
            error_code="adobe_pdf_empty_content",
            extractor="adobe_pdf_to_markdown",
        )
    _enforce_extracted_limit(
        text,
        max_text_bytes,
        extractor="adobe_pdf_to_markdown",
    )
    return text


def _extract_pdf_in_subprocess(
    payload: bytes,
    *,
    max_pages: int,
    max_text_bytes: int,
    timeout_seconds: int,
    address_space_bytes: int,
) -> str:
    command = [
        sys.executable,
        "-m",
        "daily_brief.pdf_workers.pdf_extractor",
        str(max_pages),
        str(max_text_bytes),
        str(address_space_bytes),
    ]
    try:
        completed = subprocess.run(
            command,
            input=payload,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=False,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired as exc:
        raise ArticleFetchError(
            "PDF parsing timed out",
            error_code="pdf_parse_timeout",
            extractor="pypdf",
        ) from exc

    if completed.returncode != 0:
        diagnostic = _normalize_single_line(
            completed.stderr.decode("utf-8", errors="replace")
        )[:500]
        raise ArticleFetchError(
            f"PDF parser subprocess failed: {diagnostic or 'no diagnostic'}",
            error_code="pdf_parse_failed",
            extractor="pypdf",
        )
    try:
        result = json.loads(completed.stdout.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ArticleFetchError(
            "PDF parser subprocess returned an invalid result",
            error_code="pdf_parse_failed",
            extractor="pypdf",
        ) from exc

    if result.get("status") != "success":
        raise ArticleFetchError(
            str(result.get("message") or "PDF extraction failed"),
            error_code=str(result.get("error_code") or "pdf_parse_failed"),
            extractor="pypdf",
        )
    text = str(result.get("text") or "").strip()
    if not text:
        raise ArticleFetchError(
            "PDF contains no extractable text",
            error_code="pdf_no_extractable_text",
            extractor="pypdf",
        )
    _enforce_extracted_limit(text, max_text_bytes, extractor="pypdf")
    return text


def _fetch_bounded_text_response(
    request: Request,
    *,
    opener,
    resolver,
    timeout_seconds: int,
    max_bytes: int,
    accepted_content_types: set[str],
) -> str:
    with opener(request, timeout=timeout_seconds) as response:
        _validate_public_http_url(response.geturl(), resolver)
        content_type = response.headers.get_content_type().lower()
        if content_type not in accepted_content_types:
            raise ArticleFetchError(
                f"unsupported article content type: {content_type}",
                error_code="unsupported_content_type",
            )
        payload = _read_bounded(response, max_bytes)
        charset = response.headers.get_content_charset() or "utf-8"

    text = _normalize_document_text(payload.decode(charset, errors="replace"))
    if not text:
        raise ArticleFetchError(
            "article response contained no extractable text",
            error_code="empty_content",
        )
    _enforce_extracted_limit(text, max_bytes, extractor="plain_text")
    return text



def _normalize_single_line(value: str) -> str:
    return " ".join(value.split())


def _normalize_document_text(value: str) -> str:
    """Normalize line endings without damaging Markdown or preformatted text."""
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()
