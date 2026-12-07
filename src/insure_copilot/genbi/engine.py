"""GenBI: 자연어 지표 질문 → (LLM이 지표·차원·기간 종류만 고름) → 템플릿 SQL → DuckDB 계산.

LLM에게 SQL을 직접 쓰게 하지 않는다(Text-to-SQL은 틀려도 그럴듯한 숫자를 낸다).
LLM은 metrics.yaml에 정의된 지표 key 중 하나를 고르는 일만 하고, 계산은 정의된 SQL이 한다.

이 파일의 세 가지 가드레일 (리뷰 D1~D3):
1. 기간: LLM은 "recent_3m" 같은 기간 종류만 고르고, 날짜는 period.py가 기준일로부터 계산한다.
2. 표본: 산출 대상(분모)이 기준(min_base, 기본 30건) 미만이면 경고와 95% 신뢰구간을 붙인다.
3. 권한: 설계사가 다른 설계사 실적·순위를 물으면 조용히 본인 값만 보여 주지 않고 "권한 없음"을 먼저 알린다.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from datetime import date
from functools import lru_cache
from pathlib import Path

import duckdb
import yaml

from insure_copilot.config import settings
from insure_copilot.genbi.period import DEFAULT_PERIOD, PERIOD_LABELS, Period, resolve_period
from insure_copilot.llm.gateway import LLMResult, complete_json

METRICS_PATH = Path(__file__).with_name("metrics.yaml")

DIMENSIONS = {
    "none": ("'전체'", ""),
    "branch": ("b.branch_name", "join dim_branch b on b.branch_id = a.branch_id"),
    "channel": ("a.channel", ""),
    "product": ("p.product_name", "join dim_product p on p.product_id = c.product_id"),
    "month": ("strftime(c.contract_date, '%Y-%m')", ""),
    "agent": ("a.agent_name || ' (' || a.agent_id || ')'", ""),
}
DIM_LABELS = {
    "none": "전체",
    "branch": "지점별",
    "channel": "채널별",
    "product": "상품별",
    "month": "월별",
    "agent": "설계사별",
}
SUBJECTS = ("self", "others", "ranking", "all")
AGENT_TOP_N = 10

SELECT_PROMPT = """보험사 지표 질문을 정해진 지표 카탈로그에 매핑하세요. SQL은 쓰지 마세요.

지표 카탈로그:
{catalog}

차원(group_by): none(전체 한 숫자) / branch(지점별) / channel(전속·GA) / product(상품별) / month(월별) / agent(설계사별)

기간(period)은 아래 중 하나만 고르세요. 날짜 계산은 시스템이 합니다.
{periods}
- custom: 질문에 구체적인 날짜·연월이 있을 때만. 이때만 start, end(YYYY-MM-DD)를 채우세요.
기간 언급이 없으면 recent_3m.

대상(subject):
- self: 내 실적·나의 값 ("내 유지율")
- others: 다른 특정 설계사·동료의 값 ("김OO 설계사 유지율", "A0002 실적")
- ranking: 설계사 간 순위·비교·1등·상위·하위
- all: 전사·지점·채널 등 집계 값

카탈로그에 없는 지표면 metric 을 null 로 두세요.
JSON으로만 답하세요:
{{"metric": "key 또는 null", "group_by": "none", "period": "recent_3m", "start": null, "end": null, "subject": "all"}}
"""

# LLM 호출이 실패해도 대표 질문은 처리되게 하는 키워드 대체 규칙 (라우터의 정규식 대체와 같은 생각)
METRIC_KEYWORDS = [
    ("retention_13", r"유지율"),
    ("training_completion_rate", r"이수율|보수\s*교육"),
    ("mis_selling_rate", r"불완전\s*판매"),
    ("withdrawal_rate", r"청약\s*철회|철회율"),
    ("new_contracts_per_agent", r"신계약"),
]
PERIOD_KEYWORDS = [
    ("recent_12m", r"최근\s*(12\s*개월|1\s*년|일\s*년)"),
    ("recent_6m", r"최근\s*(6|여섯)\s*개월|반기"),
    ("recent_3m", r"최근\s*(3|세)\s*개월"),
    ("last_quarter", r"지난\s*분기|전\s*분기"),
    ("this_quarter", r"이번\s*분기|금\s*분기"),
    ("last_year", r"작년|지난\s*해|전년"),
    ("this_year", r"올해|금년"),
]
# 설계사 권한에서 막아야 하는 질문 신호: 순위·남의 실적
RANKING_RE = re.compile(r"순위|랭킹|등수|몇\s*등|1\s*등|일등|상위|하위|top\s*\d*|베스트|꼴찌", re.I)
OTHERS_RE = re.compile(r"다른\s*설계사|동료|남의|타\s*설계사")


@lru_cache(maxsize=1)
def _catalog_file() -> dict:
    """metrics.yaml을 한 번만 읽어 두어 질문마다 파일을 다시 열지 않게 한다."""
    return yaml.safe_load(METRICS_PATH.read_text(encoding="utf-8"))


def load_metrics() -> dict:
    """지표 카탈로그(key → 정의·SQL)를 돌려줘 LLM 선택지와 계산 템플릿이 같은 출처를 쓰게 한다."""
    return _catalog_file()["metrics"]


def min_base_for(metric: dict) -> int:
    """지표별 표본 기준(없으면 파일 공통값 30)을 돌려줘 표본 부족 경고의 문턱으로 쓴다."""
    return int(metric.get("min_base") or _catalog_file().get("min_base") or 30)


@lru_cache(maxsize=1)
def _connect() -> duckdb.DuckDBPyConnection:
    """가상 데이터 마트(DuckDB)에 읽기 전용으로 연결하고, 파일이 없으면 고정 시드로 새로 만든다."""
    path = Path(settings.mart_path)
    if not path.exists():
        from insure_copilot.genbi.mart import build_mart

        build_mart(path)
    return duckdb.connect(str(path), read_only=True)


@dataclass
class MetricAnswer:
    """지표 계산 결과."""

    content: str
    llm: LLMResult | None
    meta: dict = field(default_factory=dict)
    ok: bool = True


def scope_for(profile: dict) -> tuple[str, str, bool]:
    """역할에 따라 SQL 권한 필터·범위 이름·설계사별 상세 허용 여부를 정해 행 단위 권한을 코드로 강제한다."""
    # 행 단위 권한: 설계사 = 본인 실적만 / 본사(법무·AX) = 전사 + 설계사별 상세 / 그 외 팀원 = 전사 집계(개인별 상세 불가)
    if profile.get("role") == "agent":
        code = re.sub(r"[^A-Za-z0-9]", "", profile.get("agent_code") or "A0001")
        return f"a.agent_id = '{code}'", "본인", False
    if profile.get("role") in ("legal", "ax_admin"):
        return "true", "전사", True
    return "true", "전사", False


def wilson_interval(rate_pct: float, n: int, z: float = 1.96) -> tuple[float, float]:
    """비율과 표본 수로 95% 신뢰구간을 계산해 작은 표본의 값이 얼마나 흔들릴 수 있는지 보여 준다."""
    # 윌슨 신뢰구간: 표본이 작거나 비율이 0%·100%에 붙어 있어도 0~100% 밖으로 나가지 않는 비율 구간
    if n <= 0:
        return 0.0, 100.0
    p = rate_pct / 100
    denom = 1 + z * z / n
    center = (p + z * z / (2 * n)) / denom
    half = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return max(0.0, center - half) * 100, min(1.0, center + half) * 100


def keyword_selection(question: str) -> dict:
    """LLM이 실패해도 대표 질문이 처리되도록 키워드로 지표·기간·차원을 고른다."""
    metric = next((k for k, pat in METRIC_KEYWORDS if re.search(pat, question)), None)
    period = next((k for k, pat in PERIOD_KEYWORDS if re.search(pat, question)), DEFAULT_PERIOD)
    group_by = "none"
    for key, pat in (
        ("branch", r"지점"),
        ("channel", r"채널"),
        ("product", r"상품"),
        ("month", r"월별"),
    ):
        if re.search(pat, question):
            group_by = key
    return {"metric": metric, "group_by": group_by, "period": period, "subject": "all"}


def select_metric(question: str) -> tuple[dict, LLMResult | None]:
    """LLM에게 지표·차원·기간 종류·대상만 고르게 하고, 실패하면 키워드 규칙으로 대신한다."""
    metrics = load_metrics()
    catalog = "\n".join(
        f"- {k}: {m['label']} — {m['definition']} (허용 차원: {', '.join(m['allowed_dims'])})"
        for k, m in metrics.items()
    )
    periods = "\n".join(f"- {k}: {v}" for k, v in PERIOD_LABELS.items())
    try:
        choice, result = complete_json(
            [
                {
                    "role": "system",
                    "content": SELECT_PROMPT.format(catalog=catalog, periods=periods),
                },
                {"role": "user", "content": question},
            ],
            trace_name="genbi_select",
            max_tokens=200,
        )
    except Exception:  # LLM 장애·한도 초과 → 키워드 규칙으로
        return {**keyword_selection(question), "fallback": "keyword"}, None
    if not choice:
        return {**keyword_selection(question), "fallback": "keyword"}, result
    return choice, result


def permission_notice(
    question: str, profile: dict, subject: str | None, group_by: str
) -> str | None:
    """권한 밖 대상(순위·다른 설계사)을 물었는지 감지해, 조용히 거르지 않고 "권한 없음"을 알릴 문구를 만든다."""
    role = profile.get("role")
    asks_ranking = subject == "ranking" or bool(RANKING_RE.search(question))
    own = profile.get("agent_code")
    other_codes = [c for c in re.findall(r"A\d{4}", question) if c != own]
    asks_others = subject == "others" or bool(OTHERS_RE.search(question)) or bool(other_codes)
    if role == "agent" and (asks_ranking or asks_others or group_by == "agent"):
        what = (
            "설계사 간 순위·비교" if asks_ranking or group_by == "agent" else "다른 설계사의 실적"
        )
        return (
            f"**권한 없음** · 설계사 권한으로는 {what}를 볼 수 없어요. "
            "아래는 **본인 실적**입니다. 지점·전사 비교가 필요하면 지점장이나 본사 영업지원팀에 요청해 주세요."
        )
    asks_people = group_by == "agent" or asks_others or (asks_ranking and "설계사" in question)
    if role not in ("legal", "ax_admin") and asks_people:
        return (
            "**권한 없음** · 설계사 개인별 실적과 순위는 본사(법무·AX) 권한에서만 볼 수 있어요. "
            "아래는 **전사 집계** 값입니다."
        )
    return None


def compute_metric(
    key: str,
    profile: dict,
    *,
    group_by: str = "none",
    period: str | None = None,
    start: str | None = None,
    end: str | None = None,
    subject: str | None = None,
    question: str = "",
    today: date | None = None,
    llm: LLMResult | None = None,
    selection: dict | None = None,
) -> MetricAnswer:
    """정해진 지표를 기간·차원·권한에 맞춰 정의된 SQL로 계산하고, 표본·권한·기간 안내를 붙여 답을 만든다."""
    metrics = load_metrics()
    if key not in metrics:
        names = ", ".join(m["label"] for m in metrics.values())
        return MetricAnswer(
            content=f"아직 정의되지 않은 지표예요. 지금 조회할 수 있는 지표는 **{names}** 입니다.",
            llm=llm,
            ok=False,
            meta={"selection": selection or {}},
        )

    metric = metrics[key]
    scope_sql, scope_label, can_drill = scope_for(profile)
    group_by = group_by if group_by in DIMENSIONS else "none"
    subject = subject if subject in SUBJECTS else None
    notice = permission_notice(question, profile, subject, group_by)
    notes: list[str] = []

    if group_by == "agent" and not can_drill:
        group_by = "none"  # 권한 안내(notice)가 이미 이유를 설명한다
    if group_by != "none" and group_by not in metric["allowed_dims"]:
        notes.append(
            f"'{DIM_LABELS.get(group_by, group_by)}' 구분은 이 지표에서 지원하지 않아 전체 값으로 보여 드려요."
        )
        group_by = "none"
    if profile.get("role") == "agent" and group_by in ("branch", "channel"):
        notes.append("설계사 권한에서는 본인 계약만 집계돼서 다른 지점·채널 값은 나오지 않아요.")

    per: Period = resolve_period(period, today=today, start=start, end=end)
    notes.extend(per.notes)
    dim, dim_join = DIMENSIONS[group_by]
    sql = metric["sql"].format(
        start=per.start.isoformat(),
        end=per.end.isoformat(),
        scope=scope_sql,
        dim=dim,
        dim_join=dim_join,
    )
    rows = _connect().execute(sql).fetchall()

    unit = metric["unit"]
    is_pct = unit == "percent"
    fmt = (lambda v: f"{v:.1f}%") if is_pct else (lambda v: f"{v:.2f}건")
    base_unit = "건" if metric["grain"].startswith("계약") else "명"
    min_base = min_base_for(metric)
    table = []
    for r in rows:
        value, base = round(float(r[1] or 0), 2), int(r[2] or 0)
        row = {"dim": r[0], "value": value, "base": base, "small": base < min_base}
        if is_pct and row["small"]:
            lo, hi = wilson_interval(value, base)
            row["ci"] = [round(lo, 1), round(hi, 1)]
        table.append(row)
    total_rows = len(table)
    if group_by == "agent" and total_rows > AGENT_TOP_N:
        # 설계사별은 300명이라 표가 너무 길다 → 값 기준 상위 N명만 (표본이 기준 이상인 사람 먼저)
        table = sorted(table, key=lambda r: (r["small"], -r["value"]))[:AGENT_TOP_N]
        notes.append(
            f"설계사 {total_rows:,}명 중 산출 대상이 충분한 사람을 먼저, 값이 높은 순으로 {AGENT_TOP_N}명만 보여 드려요."
        )
    small_rows = [r for r in table if r["small"]]

    head = f"**{metric['label']}** · {per.label} · {scope_label} 기준"
    if not table or all(r["base"] == 0 for r in table):
        body = "해당 기간에 계산할 데이터가 없어요. 아래에서 기간을 넓혀 보세요."
    elif group_by == "none":
        r = table[0]
        body = f"## {fmt(r['value'])}\n\n산출 대상 {r['base']:,}{base_unit}"
    else:
        lines = "\n".join(
            f"| {r['dim']} | {fmt(r['value'])} | {r['base']:,}{' ⚠️' if r['small'] else ''} |"
            for r in table
        )
        head = f"**{metric['label']}** · {per.label} · {scope_label} · {DIM_LABELS[group_by]}"
        body = f"| 구분 | 값 | 산출 대상 |\n| --- | --- | --- |\n{lines}"

    parts = []
    if notice:
        parts.append(f"> 🔒 {notice}")
    parts += [head, body]
    if small_rows and table and any(r["base"] > 0 for r in table):
        if group_by == "none":
            r = small_rows[0]
            ci = (
                f" 95% 신뢰구간으로 보면 약 {r['ci'][0]:.0f}% ~ {r['ci'][1]:.0f}% 사이예요."
                if "ci" in r
                else ""
            )
            parts.append(
                f"⚠️ **표본 부족** · 산출 대상이 {r['base']}{base_unit}뿐이라(기준 {min_base}{base_unit}) "
                f"1~2{base_unit} 차이로도 값이 크게 흔들려요.{ci} 기간을 넓히면 더 믿을 만한 값이 나와요."
            )
        else:
            parts.append(
                f"⚠️ **표본 부족** · ⚠️ 표시 행은 산출 대상이 {min_base}{base_unit} 미만이라 "
                "참고용으로만 보세요."
            )
    content = "\n\n".join(parts)
    if notes:
        content += "\n\n" + "\n".join(f"ℹ️ {n}" for n in notes)

    return MetricAnswer(
        content=content,
        llm=llm,
        meta={
            "metric": key,
            "label": metric["label"],
            "definition": metric["definition"],
            "owner": metric.get("owner"),
            "unit": unit,
            "group_by": group_by,
            "period": {
                "key": per.key,
                "start": per.start.isoformat(),
                "end": per.end.isoformat(),
                "label": per.label,
            },
            "period_options": [{"key": k, "label": v} for k, v in PERIOD_LABELS.items()],
            "scope": scope_label,
            "subject": subject,
            "permission_denied": bool(notice),
            "min_base": min_base,
            "small_sample": bool(small_rows),
            "rows": table,
            "sql": sql.strip(),
            "selection": json.loads(json.dumps(selection or {}, ensure_ascii=False, default=str)),
        },
    )


def answer_metric(question: str, profile: dict, today: date | None = None) -> MetricAnswer:
    """자연어 지표 질문을 LLM 선택 → 코드 계산 순서로 처리해, 숫자는 항상 정의된 SQL에서만 나오게 한다."""
    choice, result = select_metric(question)
    return compute_metric(
        choice.get("metric") or "",
        profile,
        group_by=choice.get("group_by") or "none",
        period=choice.get("period"),
        start=choice.get("start"),
        end=choice.get("end"),
        subject=choice.get("subject"),
        question=question,
        today=today,
        llm=result,
        selection=choice,
    )
