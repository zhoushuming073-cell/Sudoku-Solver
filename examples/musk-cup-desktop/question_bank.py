"""Read the original HTML data and match recognized question text."""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path

from rapidfuzz import fuzz, process

LETTERS = "ABCD"
PREFIX = re.compile(
    r"^(?:(?:第\s*)?\d+\s*(?:/\s*\d+\s*)?[题、.:)]\s*|"
    r"[【\[(]?\s*(?:单选题?|多选题?|判断题|填空题|不定项选择题)\s*[】\])]?[：:、.\s]*)+"
)
OPTION = re.compile(r"(?<![a-zA-Z0-9])([A-D])(?:\s*[.、:)]\s*|[^\S\n]+(?=[^\x00-\x7F])|[ \t]*\n)")
KEEP = re.compile(r"[^\w%+−×÷=<>≤≥./\-]|_")
DOT = re.compile(r"(?<!\d)\.|\.(?!\d)")
NUMBERS = re.compile(r"\d+(?:\.\d+)?%?")
NEGATIVE = re.compile(r"不(?:正确|符合|属于|包括|恰当|准确|是)|错误的|无关")


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).casefold()
    return KEEP.sub("", DOT.sub("", text))


@dataclass(frozen=True)
class Query:
    stem: str
    options: tuple[tuple[str, str], ...]

    @classmethod
    def parse(cls, text: str) -> Query:
        text = unicodedata.normalize("NFKC", text).strip()
        markers = list(OPTION.finditer(text))
        if not markers:
            return cls(PREFIX.sub("", text), ())
        options = []
        for index, marker in enumerate(markers):
            end = markers[index + 1].start() if index + 1 < len(markers) else len(text)
            value = text[marker.end():end].strip()
            if normalize(value):
                options.append((marker[1], value))
        return cls(PREFIX.sub("", text[:markers[0].start()].strip()), tuple(options))


@dataclass(frozen=True)
class Question:
    number: int
    category: str
    stem: str
    answer: str
    options: tuple[str, ...]

    @property
    def answer_texts(self) -> tuple[str, ...]:
        return tuple(self.options[LETTERS.index(letter)] for letter in self.answer)


@dataclass(frozen=True)
class Match:
    question: Question
    score: float
    exact: bool
    screen_answer: str
    option_score: float | None

    @property
    def answer_key(self) -> tuple[str, ...]:
        return tuple(sorted(map(normalize, self.question.answer_texts)))

    @property
    def full_exact(self) -> bool:
        return self.exact and self.option_score == 100 and bool(self.screen_answer)


@dataclass(frozen=True)
class SearchResult:
    matches: tuple[Match, ...]
    accepted: bool
    status: str


def read_array(source: str, name: str) -> list:
    pattern = r"\bconst\s+" + name + r"\s*=\s*"
    match = re.search(pattern, source)
    if not match:
        raise ValueError(f"题库缺少 {name}。")
    data, _ = json.JSONDecoder().raw_decode(source, match.end())
    if not isinstance(data, list):
        raise ValueError(f"{name} 不是数组。")
    return data


def compare_options(
    bank: tuple[str, ...], seen: tuple[tuple[str, str], ...]
) -> tuple[float | None, dict[int, str]]:
    if not seen:
        return None, {}
    scores = []
    mapping = {}
    used = set()
    for label, value in seen:
        ratios = [
            100.0 if option == value else fuzz.ratio(option, value)
            for option in bank
        ]
        ranks = sorted(range(len(ratios)), key=ratios.__getitem__, reverse=True)
        first, second = ranks[:2]
        best = ratios[first]
        scores.append(best)
        # Short options, percentages and dates need exact agreement.
        fuzzy = len(value) >= 8 and not any(c.isdigit() for c in value)
        safe = best == 100 or (fuzzy and best >= 91 and best - ratios[second] >= 12)
        if not safe or best == ratios[second] or first in mapping or label in used:
            continue
        mapping[first] = label
        used.add(label)
    return sum(scores) / len(scores), mapping


class QuestionBank:
    def __init__(self, questions: list[Question]):
        self.questions = questions
        self.stems = [normalize(question.stem) for question in questions]
        self.options = [tuple(map(normalize, question.options)) for question in questions]

    @classmethod
    def from_html(cls, path: Path) -> QuestionBank:
        source = path.read_text(encoding="utf-8-sig")
        categories = read_array(source, "CATEGORIES")
        questions = []
        for number, row in enumerate(read_array(source, "RAW_DATA"), 1):
            try:
                category, stem, answer, options = row
                if not (
                    type(category) is int and 0 <= category < len(categories)
                    and isinstance(categories[category], str)
                    and isinstance(stem, str) and normalize(stem)
                    and isinstance(options, list) and 2 <= len(options) <= len(LETTERS)
                    and all(isinstance(option, str) for option in options)
                    and isinstance(answer, str) and answer
                    and set(answer) <= set(LETTERS[:len(options)])
                ):
                    raise ValueError
            except (TypeError, ValueError) as exc:
                raise ValueError(f"题库第 {number} 道题的格式有误。") from exc
            questions.append(Question(number, categories[category], stem, answer, tuple(options)))
        if not questions:
            raise ValueError("题库没有题目。")
        return cls(questions)

    def search(self, text: str) -> SearchResult:
        query = Query.parse(text)
        stem = normalize(query.stem)
        if len(stem) < 4:
            return SearchResult((), False, "题干太短。请选择完整题干，或编辑识别结果。")
        seen = tuple((letter, normalize(value)) for letter, value in query.options)
        shortlist = dict(
            (index, score) for _, score, index in process.extract(
                stem, self.stems, scorer=fuzz.ratio, limit=60, score_cutoff=37
            )
        )
        shortlist.update({index: 100.0 for index, other in enumerate(self.stems) if other == stem})
        if len(stem) >= 8:
            for _, score, index in process.extract(
                stem, self.stems, scorer=fuzz.partial_ratio, limit=60, score_cutoff=70
            ):
                other_len = len(self.stems[index])
                coverage = min(len(stem), other_len) / max(len(stem), other_len)
                # A short substring is evidence for a candidate, not an exact match.
                adjusted = min(score, 99) - 26 * (1 - coverage)
                shortlist[index] = max(shortlist.get(index, 0), adjusted)

        matches = []
        for index, stem_score in shortlist.items():
            question = self.questions[index]
            option_score, mapping = compare_options(self.options[index], seen)
            score = stem_score
            if option_score is not None:
                weight = 0.07 * min(len(seen), len(question.options))
                score += weight * (option_score - score)
            screen_answer = ""
            if len(mapping) == len(question.options) == len(seen):
                screen_answer = "".join(sorted(mapping[LETTERS.index(a)] for a in question.answer))
            exact = stem == self.stems[index]
            matches.append(Match(question, score, exact, screen_answer, option_score))

        matches.sort(key=lambda match: (-match.score, not match.exact, match.question.number))
        unique = {}
        for match in matches:
            key = (
                normalize(match.question.stem),
                tuple(sorted(map(normalize, match.question.options))),
                match.answer_key,
            )
            unique.setdefault(key, match)
        candidates = tuple(list(unique.values())[:5])
        if not candidates or candidates[0].score < 58:
            return SearchResult((), False, "未找到相似题目。可以点击「AI 搜索」。")
        best = candidates[0]
        threshold = 88 if len(stem) >= 12 else 95
        if not best.exact and best.score < threshold:
            return SearchResult(candidates, False, "匹配度偏低，请核对候选或点击「AI 搜索」。")
        matched_stem = normalize(best.question.stem)
        if not best.exact and (NUMBERS.findall(stem) != NUMBERS.findall(matched_stem)
                               or NEGATIVE.findall(stem) != NEGATIVE.findall(matched_stem)):
            return SearchResult(candidates, False, "题干的数字或否定表述有差异，请核对候选。")
        if best.option_score is not None and best.option_score < 80:
            return SearchResult(candidates, False, "屏幕选项与题库差异较大，请核对候选。")
        for candidate in unique.values():
            if best.score - candidate.score > 4:
                break
            if best.full_exact and not candidate.full_exact:
                continue
            if candidate.answer_key != best.answer_key:
                return SearchResult(candidates, False, "有相似题的答案不同，请核对题干和选项。")
        if best.full_exact:
            return SearchResult(candidates, True, "题干和选项精确命中")
        return SearchResult(candidates, True, "题干精确命中" if best.exact else "模糊命中")
