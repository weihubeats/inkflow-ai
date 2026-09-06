"""热点搜集：按来源目录采集热点条目 → LLM 生成中文说明 → 可一键转生成任务。

来源目录与抓取器见 :mod:`app.services.trending_sources`；本模块负责采集编排、
状态跟踪、入库、AI 摘要与转任务。
"""
import json
import logging
import re
import threading
from datetime import datetime

from sqlmodel import col, select

from inkflow.core.utils import truncate, utcnow
from inkflow.db import get_session
from inkflow.models import AppSetting, TrendingItem
from inkflow.services.llm import get_llm_provider, load_json_from_llm
from inkflow.services.runtime_config import get_runtime_config_typed
from inkflow.services.trending_sources import fetch_source, find_source, get_sources

logger = logging.getLogger(__name__)

# 每个来源一条收集状态：{source_key: {active/date/stage/method/error/updated_at}}
_states: dict[str, dict] = {}
_states_lock = threading.Lock()


def trending_date() -> str:
    """今日热榜对应的本地日期（榜单按天变化）。"""
    return datetime.now().strftime("%Y-%m-%d")


_COLLECT_STATE_KEY = "trending_collect_state"


def _load_persisted_times() -> dict[str, str]:
    """上次采集完成时间（来源 -> ISO 时间），持久化在 app_settings，重启不丢。"""
    session = get_session()
    try:
        row = session.get(AppSetting, _COLLECT_STATE_KEY)
        if not row or not row.value:
            return {}
        data = json.loads(row.value)
        return data if isinstance(data, dict) else {}
    except (ValueError, OSError):
        return {}
    finally:
        session.close()


def _persist_collect_time(source_key: str) -> None:
    session = get_session()
    try:
        row = session.get(AppSetting, _COLLECT_STATE_KEY)
        data = {}
        if row and row.value:
            try:
                data = json.loads(row.value)
            except ValueError:
                data = {}
        data[source_key] = utcnow().isoformat()
        if row is None:
            row = AppSetting(key=_COLLECT_STATE_KEY, value=json.dumps(data, ensure_ascii=False))
        else:
            row.value = json.dumps(data, ensure_ascii=False)
        session.add(row)
        session.commit()
    finally:
        session.close()


def collect_states() -> dict[str, dict]:
    """内存运行状态 + 持久化的上次采集时间合并。"""
    persisted = _load_persisted_times()
    with _states_lock:
        merged = {k: dict(v) for k, v in _states.items()}
    for key, at in persisted.items():
        state = merged.setdefault(key, {
            "active": False, "date": "", "stage": "", "method": "", "error": None, "updated_at": None,
        })
        state["last_collect_at"] = at
    return merged


def _set_state(source_key: str, **kwargs) -> None:
    with _states_lock:
        state = _states.setdefault(source_key, {
            "active": False, "date": "", "stage": "", "method": "", "error": None, "updated_at": None,
        })
        state.update(kwargs)
        state["updated_at"] = utcnow()


# ---------------------------------------------------------------------------
# AI 摘要
# ---------------------------------------------------------------------------

def _summary_material(item: TrendingItem) -> str:
    desc = (item.description or "").strip()
    return desc[:500] if desc else "（无描述）"


def summarize_items(items: list[TrendingItem]) -> dict[int, str]:
    """一次 LLM 调用为所有条目生成中文说明，返回 {item_id: summary}。"""
    if not items:
        return {}
    lines = [
        f"- {i}. {item.title}：{_summary_material(item)}"
        for i, item in enumerate(items, start=1)
    ]
    prompt = (
        "以下是今天热点榜上的条目列表。请为每个条目写一段 1-3 句的中文说明，"
        "讲清楚它是什么、解决什么问题、有什么亮点或为什么值得关注，风格像技术博主向读者推荐。"
        "说明文字里不要出现英文双引号，需要引用时用「」。\n\n"
        + "\n".join(lines)
        + "\n\n请输出严格的 JSON，不要输出其他任何文字：\n"
        + '{"items": [{"rank": 1, "summary": "中文说明"}]}\n'
        + "每个条目都必须有对应条目，rank 必须与上面列表的编号完全一致。"
    )
    llm = get_llm_provider()
    raw = llm.complete({
        "task": "trending_summary",
        "prompt": prompt,
        "temperature": 0.3,
        "max_tokens": 8000,
        "expect_json": True,
    })
    try:
        data = load_json_from_llm(raw)
    except ValueError:
        # 模型输出的 summary 里可能带未转义的英文引号导致整体解析失败；
        # 退化为逐条正则提取，能救回多少条是多少条
        data = _lenient_summary_items(raw)
    result: dict[int, str] = {}
    for entry in data.get("items") or []:
        try:
            rank = int(entry.get("rank"))
        except (TypeError, ValueError):
            continue
        summary = (entry.get("summary") or "").strip()
        if summary and 1 <= rank <= len(items):
            result[items[rank - 1].id] = summary
    return result


_SUMMARY_PAIR_RE = re.compile(r'"rank"\s*:\s*(\d+)\s*,\s*"summary"\s*:\s*"(.*?)"(?=\s*[},])', re.S)


def _lenient_summary_items(text: str) -> dict:
    """从坏掉的 summary JSON 里逐条提取（summary 含未转义引号时 json.loads 会整体失败）。"""
    items = [{"rank": int(m.group(1)), "summary": m.group(2).strip()}
             for m in _SUMMARY_PAIR_RE.finditer(text)]
    return {"items": items}


# ---------------------------------------------------------------------------
# 采集编排
# ---------------------------------------------------------------------------

def collect_trending(source_key: str) -> str:
    """后台线程开始采集指定来源；已在采集时直接返回其日期。传 "__all__" 采集全部启用来源。"""
    if source_key == "__all__":
        keys = [s.key for s in get_sources() if s.enabled]
    else:
        source = find_source(source_key)
        if not source:
            raise ValueError(f"未知热点来源：{source_key}")
        keys = [source.key]
    for key in keys:
        state = collect_states().get(key, {})
        if state.get("active"):
            continue
        date = trending_date()
        _set_state(key, active=True, date=date, stage="fetching", method="", error=None)
        threading.Thread(target=_run_collect, args=(key, date), daemon=True).start()
    return trending_date()


def _run_collect(source_key: str, date: str) -> None:
    try:
        source = find_source(source_key)
        if not source:
            _set_state(source_key, error=f"未知来源：{source_key}")
            return

        _set_state(source_key, stage="fetching")
        items = fetch_source(source)
        cfg = get_runtime_config_typed("fetch")
        limit = int(cfg["TRENDING_DAILY_LIMIT"])
        items = items[:limit]
        if not items:
            _set_state(source_key, error=f"未获取到「{source.name}」的条目，请稍后重试")
            return

        session = get_session()
        try:
            existing = {
                r.url for r in session.exec(
                    select(TrendingItem).where(TrendingItem.date == date, TrendingItem.source_key == source_key)
                ).all()
            }
            for i, item in enumerate(items, start=1):
                if item["url"] in existing:
                    continue
                session.add(TrendingItem(
                    date=date,
                    source_key=source_key,
                    rank=i,
                    title=item["title"][:300],
                    url=item["url"],
                    description=item.get("description"),
                    extra_json=item.get("extra") or {},
                ))
            session.commit()

            rows = session.exec(
                select(TrendingItem)
                .where(TrendingItem.date == date, TrendingItem.source_key == source_key)
                .order_by(col(TrendingItem.rank))
            ).all()
            pending = [r for r in rows if not r.ai_summary]
            if pending:
                _set_state(source_key, stage="summarizing")
                summaries = summarize_items(pending)
                for r in pending:
                    if r.id in summaries:
                        r.ai_summary = summaries[r.id]
                        session.add(r)
                session.commit()
        finally:
            session.close()

        _set_state(source_key, stage="done", method=source.type)
        logger.info("Trending collect done for %s/%s: %d items", date, source_key, len(items))
    except Exception as e:
        logger.exception("Trending collect failed for %s/%s", date, source_key)
        _set_state(source_key, error=str(e))
    finally:
        # 先持久化再置 inactive，保证等待方看到 active=False 时时间已落库
        try:
            _persist_collect_time(source_key)
        except Exception:
            logger.debug("Persist collect time failed for %s", source_key, exc_info=True)
        _set_state(source_key, active=False)


# ---------------------------------------------------------------------------
# 查询与转任务
# ---------------------------------------------------------------------------

def list_sources() -> dict:
    """来源目录（含分类）+ 分类名映射。"""
    from inkflow.services.trending_sources import get_categories

    return {
        "categories": get_categories(),
        "sources": [
            {
                "key": s.key, "name": s.name, "type": s.type,
                "category": s.category, "params": s.params, "enabled": s.enabled,
            }
            for s in get_sources()
        ],
    }


def list_items(source_key: str, date: str | None = None, limit: int = 100, offset: int = 0,
               kind: str | None = None) -> dict:
    """某来源某天（默认最近有数据的一天）的榜单（含总数，支持分页与内容类型筛选）。

    kind 过滤在 Python 侧做：单日单来源条目很少（去重后一般 <= 50），且能统一兼容
    extra 里没有 kind 的老数据（微信来源默认记为图文）。
    """
    from inkflow.services.trending_sources import WECHAT_KIND_IMAGE
    session = get_session()
    try:
        if not date:
            latest = session.exec(
                select(TrendingItem.date)
                .where(TrendingItem.source_key == source_key)
                .order_by(col(TrendingItem.date).desc())
                .limit(1)
            ).first()
            date = latest or trending_date()
        rows = session.exec(
            select(TrendingItem)
            .where(TrendingItem.source_key == source_key, TrendingItem.date == date)
            .order_by(col(TrendingItem.rank))
        ).all()

        def kind_of(r: TrendingItem) -> str | None:
            k = (r.extra_json or {}).get("kind")
            if k:
                return str(k)
            # 老数据兼容：微信来源历史条目全是公众号图文链接
            source = find_source(source_key)
            if source is not None and source.type == "wechat_hot":
                return WECHAT_KIND_IMAGE
            return None

        kind_counts: dict[str, int] = {}
        for r in rows:
            k = kind_of(r)
            if k:
                kind_counts[k] = kind_counts.get(k, 0) + 1
        if kind:
            rows = [r for r in rows if kind_of(r) == kind]
        total = len(rows)
        return {"date": date, "items": rows[offset:offset + limit], "total": total,
                "kind_counts": kind_counts}
    finally:
        session.close()


def item_to_job(item_id: int) -> int:
    """把热点条目转成一篇生成任务（创作模式，描述与 AI 摘要作为写作要求）。"""
    from inkflow.services.jobs import create_job
    from inkflow.services.trending_sources import WECHAT_KIND_LABELS

    session = get_session()
    try:
        item = session.get(TrendingItem, item_id)
        if not item:
            raise ValueError(f"热点条目 {item_id} 不存在")
        sources = {s["key"]: s["name"] for s in list_sources()["sources"]}
        source_name = sources.get(item.source_key, item.source_key)
        kind = (item.extra_json or {}).get("kind")
        kind_label = WECHAT_KIND_LABELS.get(str(kind), "文章") if kind else "文章"
        extra_hint = ""
        if str(kind) == "video":
            extra_hint = ("注意：这是一条视频内容，链接通常抓不到正文；"
                          "任务创建后若抓取失败，请在重试弹窗里粘贴视频口播文案/简介后再生成。")
        job_id = create_job(
            url=item.url,
            generation_mode="creative",
            user_requirements=(
                f"这是一篇来自「{source_name}」热点榜的{kind_label}素材。条目：{truncate(item.title, 200)}。"
                f"条目说明：{item.description or '（无）'}。"
                f"AI 摘要：{item.ai_summary or ''}。"
                f"要求：写一篇公众号文章，讲清楚它是什么、为什么值得关注、有什么亮点，如适用再给出上手方法。"
                f"{extra_hint}"
            ),
        )
        return job_id
    finally:
        session.close()
