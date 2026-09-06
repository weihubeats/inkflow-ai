"""Mock LLM Provider：无需 API Key 的确定性输出，供开发与测试使用。"""
import json

from inkflow.services.llm.base import BaseLLMProvider, LLMRequest


class MockLLMProvider(BaseLLMProvider):
    def complete(self, request: LLMRequest) -> str:
        task = request.get("task", "")
        prompt = request.get("prompt", "")

        if task == "understand":
            return json.dumps({
                "summary": "这是一篇关于该素材的模拟摘要，用于测试和验证生成流程。",
                "key_points": ["第一个关键信息点", "第二个关键信息点", "第三个关键信息点"],
                "angles": [
                    {"name": "技术解读", "reason": "适合开发者读者，可以深入理解底层原理"},
                    {"name": "趋势观察", "reason": "适合公众号传播，讨论行业趋势"},
                    {"name": "实战指南", "reason": "可以转化为操作建议，实用性强"},
                ],
                "recommended_angle": "技术解读",
                "category": "tech_share",
            })

        if task == "outline":
            return json.dumps({
                "angle": "技术解读",
                "sections": [
                    {"id": "section-1", "title": "开头引入", "goal": "说明这件事为什么值得关注"},
                    {"id": "section-2", "title": "核心内容", "goal": "拆解主要信息"},
                    {"id": "section-3", "title": "关键亮点", "goal": "总结亮点"},
                    {"id": "section-4", "title": "对读者的启发", "goal": "给出可执行建议"},
                    {"id": "section-5", "title": "结尾总结", "goal": "收束全文"},
                ],
            })

        if task == "article":
            return ("## 开头引入\n\n这是整篇模拟文章的开头引入段落，用于测试整篇生成流程。\n\n"
                    "## 核心内容\n\n这是模拟文章的核心内容段落。\n\n"
                    "## 结尾总结\n\n这是模拟文章的结尾总结。项目地址：https://github.com/a/b")

        if task == "titles":
            titles = [
                {"text": f"模拟标题 {i + 1}",
                 "style": ["干货型", "资讯型", "悬念型", "专业型", "观点型", "实战型", "趋势型", "问题型", "总结型", "轻量爆款型"][i],
                 "score": round(8.5 - i * 0.15, 1)}
                for i in range(10)
            ]
            return json.dumps({"titles": titles})

        if task == "rewrite":
            return prompt[:200] if prompt else "这是改写后的模拟内容。"

        if task == "style_rules":
            return json.dumps({
                "rules": [
                    "开头不超过 120 字，尽快进入主题",
                    "标题避免过度震惊体",
                    "技术文章需要给出读者可执行建议",
                    "段落保持短小，适合移动端阅读",
                ]
            })

        if task == "style_import":
            return json.dumps({
                "articles": [
                    {
                        "title": "模拟文章",
                        "format": "小标题分节，开头直接抛出观点",
                        "paragraph": "短段落，每段 1-3 句",
                        "tone": "口语化，像朋友聊天，常用语气词",
                        "punctuation": "句尾一律不加句号，短句直接断行",
                    }
                ],
                "category": "tech_share",
                "style_rules": [
                    "句尾一律不加句号，短句直接断行",
                    "段落保持短小，每段不超过 80 字",
                    "多用口语词和语气词，像朋友聊天",
                    "小标题口语化，避免书面腔",
                    "开头直接抛出核心观点，不做铺垫",
                    "避免 AI 腔（首先、其次、总之）",
                    "适当使用加粗强调重点",
                    "结尾给读者明确建议",
                ],
            })

        if task == "classify":
            return json.dumps({
                "category": "tech_share",
                "reason": "这是模拟分类结果。",
            })

        if task == "deai":
            # 提取 prompt 里【文章初稿】之后的原文，返回加润色标记的版本，
            # 供测试断言「去 AI 味」这一步确实生效
            original = prompt.split("【文章初稿】")[-1].strip()
            return original.replace("## 开头引入", "## 开头引入（已去 AI 味）") if original else "模拟回复"

        if task == "trending_summary":
            import re

            ranks = re.findall(r"- (\d+)\. ", prompt)
            return json.dumps({
                "items": [
                    {"rank": int(r), "summary": f"模拟说明：第 {r} 条是今天值得关注的热点。"}
                    for r in ranks
                ]
            })

        return "模拟回复"
