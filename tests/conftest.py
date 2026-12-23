"""测试环境在导入任何 app 模块之前先隔离数据库。

app/pipeline/__init__.py 会连带导入 app.db，只要有一个测试先 import 了
app.pipeline，后面再设置 ONEFOLD_DB 就晚了，会打到真实的 data/onefold.db。
所以统一放这里。
"""

from __future__ import annotations

import os
import tempfile

os.environ["ONEFOLD_DB"] = tempfile.mktemp(prefix="onefold-test-", suffix=".db")
os.environ["ONEFOLD_LLM_API_KEY"] = ""

import pytest  # noqa: E402
from sqlalchemy import delete  # noqa: E402
from sqlmodel import Session  # noqa: E402


@pytest.fixture(autouse=True)
def clean_database():
    """每个测试从空库开始，避免不同测试文件共用临时库时互相计数。"""
    from app.db import engine, init_db
    from app.models import (
        Article,
        ArticleEvent,
        AskLog,
        Digest,
        Entity,
        EvalPair,
        Event,
        EventEntity,
        EventUpdate,
        FetchLog,
        Source,
        StoryClaim,
        Topic,
        WeeklyDigest,
    )

    init_db()
    with Session(engine) as session:
        for model in (
            EventEntity,
            Entity,
            WeeklyDigest,
            StoryClaim,
            EventUpdate,
            AskLog,
            Digest,
            EvalPair,
            ArticleEvent,
            Article,
            Event,
            FetchLog,
            Source,
            Topic,
        ):
            session.exec(delete(model))
        session.commit()
    yield
