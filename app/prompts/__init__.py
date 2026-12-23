"""提示词模板。

写作风格不写死在代码里，放在 app/prompts/*.md，改文风只要改文件或者
用 ONEFOLD_PROMPT_DIR 指向你自己的目录，不用重启后端（每次生成时读取）。
"""

from __future__ import annotations

import os
from pathlib import Path

DEFAULT_DIR = Path(__file__).resolve().parent
PROMPT_DIR = Path(os.getenv("ONEFOLD_PROMPT_DIR", DEFAULT_DIR))


def load(name: str) -> str:
    path = PROMPT_DIR / f"{name}.md"
    if not path.exists():
        raise FileNotFoundError(f"提示词不存在：{path}")
    return path.read_text(encoding="utf-8").strip()
