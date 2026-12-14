"""Google site 검색식 생성."""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from .models import RunConfig
from .paths import normalize_keyword


@dataclass(frozen=True, slots=True)
class SearchJob:
    sequence: int
    keyword_index: int
    keyword_original: str
    keyword_normalized: str
    domain: str
    query: str


_DOMAIN_LABEL = re.compile(r"[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?")


def normalize_domains(values: Iterable[str]) -> tuple[str, ...]:
    domains: list[str] = []
    seen: set[str] = set()
    for raw_value in values:
        domain = raw_value.strip().lower()
        if not domain:
            continue
        try:
            ascii_domain = domain.encode("idna").decode("ascii").lower()
        except UnicodeError:
            ascii_domain = ""
        labels = ascii_domain.split(".")
        if (
            len(ascii_domain) > 253
            or len(labels) < 2
            or not all(_DOMAIN_LABEL.fullmatch(label) for label in labels)
            or any(not (ch.isalnum() or ch in ".-") for ch in domain)
        ):
            raise ValueError(
                f"도메인은 실제 도메인 형식으로 입력해야 합니다: {raw_value}"
            )
        if ascii_domain in seen:
            continue
        seen.add(ascii_domain)
        domains.append(domain)
    return tuple(domains)


def build_query(
    domain: str,
    keyword: str,
    *,
    exact_phrase: bool = False,
) -> str:
    domain = domain.strip().lower()
    keyword = " ".join(keyword.strip().split())
    if not domain:
        raise ValueError("도메인이 비어 있습니다.")
    if not keyword:
        raise ValueError("키워드가 비어 있습니다.")

    # exact 모드에서는 사용자가 입력한 큰따옴표가 검색식을 깨지 않게 제거한다.
    search_term = keyword.replace('"', " ")
    search_term = " ".join(search_term.split())
    if not search_term:
        raise ValueError("따옴표 외에 검색할 키워드를 입력하세요.")
    if exact_phrase:
        search_term = f'"{search_term}"'

    return f"site:{domain} {search_term}"


def build_search_jobs(config: RunConfig) -> tuple[SearchJob, ...]:
    jobs: list[SearchJob] = []
    sequence = 0
    for keyword_index, keyword in enumerate(config.keywords, start=1):
        normalized = normalize_keyword(keyword)
        if not normalized:
            continue
        for domain in config.domains:
            sequence += 1
            jobs.append(
                SearchJob(
                    sequence=sequence,
                    keyword_index=keyword_index,
                    keyword_original=keyword,
                    keyword_normalized=normalized,
                    domain=domain,
                    query=build_query(
                        domain,
                        normalized,
                        exact_phrase=config.exact_phrase,
                    ),
                )
            )
    return tuple(jobs)
