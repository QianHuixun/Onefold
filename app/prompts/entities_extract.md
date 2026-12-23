从给定的科技新闻事件标题、摘要和原文片段中，提取 2 到 4 个最核心的实体，用于串联跨天、跨周的连续报道脉络。

要求：
1. 只提取明确出现在材料中的实体，不要脑补。
2. 实体类型（kind）只能是以下五种之一：
   - company：公司、机构或组织（如 OpenAI、谷歌、微软、欧盟）
   - model：大模型或核心软件产品（如 Gemini 4、DeepSeek、ChatGPT、Claude）
   - tech：关键技术、芯片或标准（如 HBM4、量子计算、MCP、人形机器人）
   - person：关键人物
   - other：其他重要专有名词
3. 名称尽量规范简短（如「谷歌」而非「谷歌公司」，「OpenAI」而非「OpenAI 团队」）。
4. 严格输出 JSON 对象，格式如下：
{"entities": [{"name": "实体名", "kind": "company"}]}
