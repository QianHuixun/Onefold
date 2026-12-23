"""证据层：分句、召回、引文校验。不碰数据库，也不调模型。"""

from __future__ import annotations

from types import SimpleNamespace

from app.evidence import (
    SentenceIndex,
    index_articles,
    normalize_quote,
    split_sentences,
    validate_quote,
)


def test_split_keeps_quote_together():
    text = "他说，「今天不发了，明天再说。」随后公司删掉了公告。股价跌了 4%。"
    sentences = split_sentences(text)
    assert [s.text for s in sentences] == [
        "他说，「今天不发了，明天再说。」",
        "随后公司删掉了公告。",
        "股价跌了 4%。",
    ]


def test_split_offsets_point_back_to_source():
    text = "第一句。第二句！\n\n第三句？"
    for sentence in split_sentences(text):
        assert text[sentence.start : sentence.end] == sentence.text


def test_split_ignores_empty_and_whitespace():
    assert split_sentences("   ") == []
    assert [s.text for s in split_sentences(" 你好。 \n\n 再见。")] == ["你好。", "再见。"]


def _article(article_id: int, content: str, title: str = "标题") -> SimpleNamespace:
    return SimpleNamespace(
        id=article_id,
        title=title,
        url=f"https://example.com/{article_id}",
        content=content,
    )


def test_index_and_retrieve_evidence():
    rows = [
        (
            _article(
                1,
                "英伟达董事会宣布启动独立调查。调查针对黄仁勋与一名女子的关系。",
            ),
            "钛媒体",
        ),
        (
            _article(
                2,
                "英伟达称目前没有理由认为机密已经泄露。公司股价两日跌了 4%。",
            ),
            "cnBeta",
        ),
    ]
    sentences = index_articles(rows)
    assert len(sentences) == 4
    index = SentenceIndex(sentences)

    hits = index.search("谁宣布启动独立调查？", top_k=3)
    assert hits
    assert hits[0].sentence.article_id == 1
    assert "独立调查" in hits[0].sentence.text


def test_retrieve_prefers_number_match():
    rows = [
        (_article(1, "公司说价格是 1999 元。"), "甲"),
        (_article(2, "公司说价格是 2999 元。"), "乙"),
    ]
    index = SentenceIndex(index_articles(rows))
    hits = index.search("2999 元那台多少钱？", top_k=2)
    assert hits[0].sentence.article_id == 2


def test_retrieve_caps_per_article():
    rows = [
        (
            _article(
                1,
                "第一句讲英伟达。第二句讲英伟达。第三句讲英伟达。第四句讲英伟达。第五句讲英伟达。",
            ),
            "甲",
        ),
        (_article(2, "另一家也讲英伟达。"), "乙"),
    ]
    index = SentenceIndex(index_articles(rows))
    hits = index.search("英伟达", top_k=8, per_article=2)
    assert sum(1 for h in hits if h.sentence.article_id == 1) <= 2


def test_validate_quote_rejects_invented_text():
    article = "黄仁勋在信中说，「我对妻子不忠。我的行为伤害了她和我们的孩子。」"
    assert validate_quote("我对妻子不忠", article)
    assert validate_quote("“我对妻子不忠。”", article)
    assert not validate_quote("我对这件事感到抱歉", article)
    assert not validate_quote("短", article)


def test_normalize_quote_ignores_punctuation():
    assert normalize_quote("「甲，乙。」") == "甲乙"
