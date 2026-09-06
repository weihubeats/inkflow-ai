"""运行时可编辑配置的读写与合并。

配置注册表在 :mod:`app.core.config`（``SETTING_SPECS``）。生效值 =
数据库 ``app_settings`` 覆盖值，缺省回退 .env（Settings 字段）默认值。
保存即生效，无需重启。
"""
from pathlib import Path
from typing import Any

from sqlmodel import select

from inkflow.core.config import SETTING_SPECS, env_default, mask_secret, setting_spec
from inkflow.db import get_session
from inkflow.models import AppSetting

_VALID_KEYS = {s.key for s in SETTING_SPECS}
_SECRET_KEYS = {s.key for s in SETTING_SPECS if s.type == "secret"}


def get_overrides() -> dict[str, str]:
    """数据库里已保存的覆盖值。"""
    session = get_session()
    try:
        rows = session.exec(select(AppSetting)).all()
        return {r.key: r.value for r in rows if r.key in _VALID_KEYS}
    finally:
        session.close()


def get_runtime_config(group: str | None = None) -> dict[str, str]:
    """当前生效配置（字符串形态）：覆盖值优先，否则 .env 默认值。"""
    overrides = get_overrides()
    result: dict[str, str] = {}
    for spec in SETTING_SPECS:
        if group and spec.group != group:
            continue
        override = overrides.get(spec.key, "")
        result[spec.key] = override if override != "" else env_default(spec.key)
    return result


def get_runtime_config_typed(group: str | None = None) -> dict[str, Any]:
    """按 spec 类型转换后的生效配置（int/float/bool/Path）。"""
    result: dict[str, Any] = {}
    for spec in SETTING_SPECS:
        if group and spec.group != group:
            continue
        result[spec.key] = _coerce(spec.key, get_runtime_config(group)[spec.key])
    return result


def _coerce(key: str, value: str) -> Any:
    spec = setting_spec(key)
    if not spec:
        return value
    if spec.type == "int":
        try:
            return int(value)
        except (TypeError, ValueError):
            return int(env_default(key) or 0)
    if spec.type == "float":
        try:
            return float(value)
        except (TypeError, ValueError):
            return float(env_default(key) or 0.0)
    if spec.type == "bool":
        return str(value).strip().lower() in ("1", "true", "yes", "on")
    if spec.type == "path":
        p = Path(value)
        return p if p.is_absolute() else Path(__file__).resolve().parents[2] / p
    return value


def set_runtime_config(values: dict[str, str]) -> None:
    """批量保存覆盖值。普通键传空字符串=清除覆盖（回退 .env 默认值）；
    secret 键的空串语义（不动已保存的 Key）由 API 层处理。"""
    from inkflow.core.utils import utcnow

    session = get_session()
    try:
        for key, value in values.items():
            if key not in _VALID_KEYS:
                continue
            row = session.get(AppSetting, key)
            if value == "":
                if row is not None:
                    session.delete(row)
                continue
            if row is None:
                row = AppSetting(key=key, value=value)
            else:
                row.value = value
            row.updated_at = utcnow()
            session.add(row)
        session.commit()
    finally:
        session.close()


def clear_runtime_config(group: str | None = None) -> int:
    """清除覆盖（可按组），恢复 .env 默认值。返回清除条数。"""
    session = get_session()
    try:
        rows = session.exec(select(AppSetting)).all()
        cleared = 0
        for row in rows:
            if row.key not in _VALID_KEYS:
                continue
            if group and setting_spec(row.key).group != group:
                continue
            session.delete(row)
            cleared += 1
        session.commit()
        return cleared
    finally:
        session.close()


def masked_view(config: dict[str, str] | None = None) -> dict:
    """给前端的配置视图：secret 只回掩码与是否已配置，其余原样。"""
    config = config if config is not None else get_runtime_config()
    view: dict[str, Any] = {}
    for spec in SETTING_SPECS:
        value = config.get(spec.key, "")
        if spec.type == "secret":
            view[spec.key] = {"masked": mask_secret(value), "configured": bool(value)}
        else:
            view[spec.key] = value
    return view


def is_secret(key: str) -> bool:
    return key in _SECRET_KEYS
