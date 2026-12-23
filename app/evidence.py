"""证据层：把生成文本对回原文的具体句子。

分句、原文句库、词面召回、引文校验。事件追踪、句级核查、追问共用这一层，
避免三套切分和三套引用格式。

这里不调用模型，纯本地；模型只做最后的「这句有没有依据」判断。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html import unescape

from .pipeline.vectors import TfidfSpace, cosine, tokens

# 引号内的句号不切，避免把一句引语拆成几段
_OPEN = set("「『“‘（(")
_CLOSE = set("」』”’）)")
_END = set("。！？!?…\n")
_NUMBER = re.compile(r"\d+(?:\.\d+)?%?")
_NORMALIZE = re.compile(r"[\s“”‘’「」『』\"'，。！？、；：,.;:!?—–\-()（）]")
_TAG = re.compile(r"<[^>]+>")
_SPACE = re.compile(r"\s+")


@dataclass(frozen=True)
class Sentence:
    text: str
    start: int
    end: int


@dataclass(frozen=True)
class SourceSentence:
    article_id: int
    source: str
    title: str
    url: str
    ordinal: int
    text: str


@dataclass(frozen=True)
class Hit:
    score: float
    sentence: SourceSentence


def strip_html(text: str) -> str:
    """RSS 摘要里常混着 <div> 和 entity，先清掉再分句。"""
    return _SPACE.sub(" ", unescape(_TAG.sub(" ", text or ""))).strip()


def split_sentences(text: str) -> list[Sentence]:
    """按中文句末标点切句，返回带原文偏移量的句子。

    引号、括号内的标点不切；连续标点和收尾引号并进同一句。
    """
    if not text:
        return []

    out: list[Sentence] = []
    depth = 0
    pending = False
    start = 0
    index = 0
    length = len(text)

    def flush(end: int) -> None:
        nonlocal start
        raw = text[start:end]
        stripped = raw.strip()
        if stripped:
            lead = len(raw) - len(raw.lstrip())
            left = start + lead
            out.append(Sentence(stripped, left, left + len(stripped)))
        start = end

    while index < length:
        char = text[index]

        if char in _CLOSE:
            depth = max(0, depth - 1)
            if depth == 0 and pending:
                # 引号里的句子已经结束，收尾引号算这一句的结尾
                end = index + 1
                while end < length and text[end] in _CLOSE:
                    end += 1
                flush(end)
                index = end
                pending = False
                continue
        elif char in _OPEN:
            depth += 1
        elif char in _END:
            if depth == 0:
                end = index + 1
                while end < length and text[end] in _END:
                    end += 1
                while end < length and text[end] in _CLOSE:
                    end += 1
                flush(end)
                index = end
                continue
            pending = True

        index += 1

    flush(length)
    return out


def index_articles(rows: list[tuple[object, str]]) -> list[SourceSentence]:
    """把 (Article, 来源名) 列表切成句子库。article 只需要 id/title/url/content。"""
    index: list[SourceSentence] = []
    for article, source in rows:
        content = strip_html(getattr(article, "content", "") or "")
        for ordinal, sentence in enumerate(split_sentences(content), start=1):
            index.append(
                SourceSentence(
                    article_id=int(getattr(article, "id")),
                    source=source,
                    title=getattr(article, "title", ""),
                    url=getattr(article, "url", ""),
                    ordinal=ordinal,
                    text=sentence.text,
                )
            )
    return index


def _numbers(text: str) -> set[str]:
    return {m.group(0) for m in _NUMBER.finditer(text)}


def _search_tokens(text: str) -> list[str]:
    return tokens(text) + sorted(_numbers(text))


class SentenceIndex:
    """在一个事件的原文句子上建一次 TF-IDF，之后反复查。"""

    def __init__(self, sentences: list[SourceSentence]):
        self.sentences = sentences
        documents = [_search_tokens(s.text) for s in sentences]
        self.space = TfidfSpace(documents)
        self.vectors = [self.space.vector(s.text) for s in sentences]

    def __len__(self) -> int:
        return len(self.sentences)

    def search(self, query: str, *, top_k: int = 8, per_article: int = 4) -> list[Hit]:
        """词面召回。数字命中加权，每篇最多取 per_article 句。"""
        if not query or not self.sentences:
            return []
        vector = self.space.vector(query)
        query_numbers = _numbers(query)
        scored: list[Hit] = []
        for sentence, vec in zip(self.sentences, self.vectors, strict=True):
            score = cosine(vector, vec)
            if query_numbers:
                hits = len(query_numbers & _numbers(sentence.text))
                score += min(0.15 * hits, 0.3)
            if score <= 0:
                continue
            scored.append(Hit(score, sentence))

        scored.sort(key=lambda hit: -hit.score)
        picked: list[Hit] = []
        counts: dict[int, int] = {}
        for hit in scored:
            used = counts.get(hit.sentence.article_id, 0)
            if used >= per_article:
                continue
            counts[hit.sentence.article_id] = used + 1
            picked.append(hit)
            if len(picked) >= top_k:
                break
        return picked


def normalize_quote(text: str) -> str:
    return _NORMALIZE.sub("", text or "")


def validate_quote(quote: str, article_text: str) -> bool:
    """引文去掉标点和空白后，必须是原文子串。用来挡模型编造原话。"""
    left = normalize_quote(quote)
    right = normalize_quote(article_text)
    return len(left) >= 4 and left in right
