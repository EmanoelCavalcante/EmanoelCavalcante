#!/usr/bin/env python3
"""Build privacy-safe GitHub analytics SVGs from the GraphQL API."""

from __future__ import annotations

import json
import os
import re
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree

USERNAME = "EmanoelCavalcante"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "stats"
GRAPHQL_URL = "https://api.github.com/graphql"
PALETTE = {
    "dark": {"bg": "#0b1220", "panel": "#101a27", "line": "#24384b", "text": "#eff7fc", "muted": "#94acbd", "accent": "#54d6ff", "track": "#1b2a38", "grid": "#24384b"},
    "light": {"bg": "#f4f8fb", "panel": "#ffffff", "line": "#c8d8e3", "text": "#102332", "muted": "#516d80", "accent": "#087da5", "track": "#dce8ef", "grid": "#dce8ef"},
}

# Official GitHub Linguist colors for common languages. Unknown languages remain
# visible in the legend with a neutral color instead of receiving a false one.
LANGUAGE_COLORS = {
    "C": "#555555", "C#": "#178600", "C++": "#f34b7d", "CSS": "#663399",
    "Dart": "#00B4AB", "Dockerfile": "#384d54", "Go": "#00ADD8", "HTML": "#e34c26",
    "Java": "#b07219", "JavaScript": "#f1e05a", "Jupyter Notebook": "#DA5B0B",
    "Kotlin": "#A97BFF", "Makefile": "#427819", "PHP": "#4F5D95", "Python": "#3572A5",
    "Ruby": "#701516", "Rust": "#dea584", "Scala": "#c22d40", "Shell": "#89e051",
    "SQL": "#e38c00", "Swift": "#F05138", "TypeScript": "#3178c6", "Vue": "#41b883",
}
NEUTRAL_LANGUAGE = "#8293a3"

METRICS = (
    ("Commits", "commits", "12 meses", "commit"),
    ("Contribuições", "contributions", "12 meses", "spark"),
    ("Pull requests abertos", "pull_requests", "12 meses", "pull"),
    ("Issues abertas", "issues", "12 meses", "issue"),
    ("Estrelas", "stars", "total público", "star"),
    ("Repositórios", "repositories", "total público", "repo"),
    ("Streak atual", "current_streak", "dias · 12 meses", "fire"),
    ("Maior streak", "longest_streak", "dias · 12 meses", "trophy"),
)

CONTRIBUTIONS_QUERY = """
query ProfileContributions($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      totalCommitContributions
      totalIssueContributions
      totalPullRequestContributions
      contributionCalendar {
        totalContributions
        weeks { contributionDays { date contributionCount } }
      }
    }
  }
}
"""

REPOSITORIES_QUERY = """
query PublicRepositories($login: String!, $after: String) {
  user(login: $login) {
    repositories(ownerAffiliations: [OWNER], privacy: PUBLIC,
                 first: 100, after: $after) {
      totalCount
      pageInfo { hasNextPage endCursor }
      nodes {
        isArchived
        stargazerCount
        languages(first: 100) { edges { size node { name color } } }
      }
    }
  }
}
"""


def graphql(query: str, variables: dict[str, Any], token: str) -> dict[str, Any]:
    body = json.dumps({"query": query, "variables": variables}).encode("utf-8")
    request = urllib.request.Request(
        GRAPHQL_URL,
        data=body,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "User-Agent": "github-profile-analytics",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=40) as response:
            payload = json.load(response)
    except urllib.error.HTTPError as error:
        detail = error.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"GitHub GraphQL respondeu HTTP {error.code}: {detail[:500]}") from error
    except (urllib.error.URLError, TimeoutError) as error:
        raise RuntimeError(f"Falha ao consultar GitHub GraphQL: {error}") from error
    if payload.get("errors"):
        messages = "; ".join(item.get("message", "erro GraphQL") for item in payload["errors"])
        raise RuntimeError(f"GitHub GraphQL: {messages}")
    data = payload.get("data")
    if not isinstance(data, dict):
        raise RuntimeError("Resposta GraphQL sem o campo data.")
    return data


def streaks(days: list[dict[str, Any]], today: date) -> tuple[int, int]:
    counts = {date.fromisoformat(day["date"]): int(day["contributionCount"]) for day in days}
    active = {day for day, count in counts.items() if count > 0}
    longest = current = run = 0
    previous: date | None = None
    for day in sorted(counts):
        if day in active and (previous is None or day == previous + timedelta(days=1)):
            run += 1
        elif day in active:
            run = 1
        else:
            run = 0
        longest = max(longest, run)
        previous = day

    anchor = today if today in active else today - timedelta(days=1)
    while anchor in active:
        current += 1
        anchor -= timedelta(days=1)
    return current, longest


def fetch_data(token: str, today: date | None = None) -> dict[str, Any]:
    today = today or datetime.now(timezone.utc).date()
    try:
        start = today.replace(year=today.year - 1)
    except ValueError:  # February 29 → February 28 in the preceding year.
        start = today.replace(year=today.year - 1, day=28)
    from_time = datetime.combine(start, time.min, timezone.utc).isoformat().replace("+00:00", "Z")
    to_time = datetime.combine(today, time.max, timezone.utc).isoformat().replace("+00:00", "Z")
    contributions = graphql(
        CONTRIBUTIONS_QUERY,
        {"login": USERNAME, "from": from_time, "to": to_time},
        token,
    )["user"]["contributionsCollection"]
    calendar = contributions["contributionCalendar"]
    days = [
        day for week in calendar["weeks"] for day in week["contributionDays"]
        if start <= date.fromisoformat(day["date"]) <= today
    ]
    current_streak, longest_streak = streaks(days, today)

    repos: list[dict[str, Any]] = []
    after: str | None = None
    while True:
        connection = graphql(
            REPOSITORIES_QUERY,
            {"login": USERNAME, "after": after},
            token,
        )["user"]["repositories"]
        repos.extend(connection["nodes"])
        if not connection["pageInfo"]["hasNextPage"]:
            repository_count = int(connection["totalCount"])
            break
        after = connection["pageInfo"]["endCursor"]

    language_sizes: dict[str, int] = defaultdict(int)
    language_colors: dict[str, str] = {}
    for repo in repos:
        if not repo["isArchived"]:
            for edge in repo["languages"]["edges"]:
                language = edge["node"]["name"]
                language_sizes[language] += int(edge["size"])
                color = edge["node"].get("color")
                if isinstance(color, str) and re.fullmatch(r"#[0-9A-Fa-f]{6}", color):
                    language_colors[language] = color

    monthly: dict[str, int] = defaultdict(int)
    for day in days:
        month = day["date"][:7]
        monthly[month] += int(day["contributionCount"])

    return {
        "range_start": start.isoformat(),
        "range_end": today.isoformat(),
        "commits": int(contributions["totalCommitContributions"]),
        "contributions": int(calendar["totalContributions"]),
        "pull_requests": int(contributions["totalPullRequestContributions"]),
        "issues": int(contributions["totalIssueContributions"]),
        "stars": sum(int(repo["stargazerCount"]) for repo in repos),
        "repositories": repository_count,
        "current_streak": current_streak,
        "longest_streak": longest_streak,
        "days": days,
        "monthly": dict(monthly),
        "languages": dict(language_sizes),
        "language_colors": language_colors,
        "private_aggregates_enabled": bool(os.environ.get("PROFILE_STATS_TOKEN")),
    }


def escape(value: object) -> str:
    return (str(value).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;"))


def icon(name: str, x: float, y: float, color: str) -> str:
    paths = {
        "commit": '<path d="M8 12h8"/><circle cx="5" cy="12" r="2"/><circle cx="19" cy="12" r="2"/>',
        "spark": '<path d="m12 3 1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3Z"/><path d="m19 15 .8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15Z"/>',
        "pull": '<circle cx="7" cy="6" r="2"/><circle cx="17" cy="18" r="2"/><path d="M7 8v10M17 8a4 4 0 0 0-4-4h-1m5 8v4"/>',
        "issue": '<circle cx="12" cy="12" r="9"/><path d="M9.6 9a2.5 2.5 0 1 1 4.3 1.7c-1.1 1-1.9 1.2-1.9 2.8M12 17h.01"/>',
        "star": '<path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2-5.6-3-5.6 3 1.1-6.2L3 9.6l6.2-.9L12 3Z"/>',
        "repo": '<path d="m12 3 8 4.5v9L12 21l-8-4.5v-9L12 3Z"/><path d="m4 7.5 8 4.6 8-4.6M12 12v9"/>',
        "fire": '<path d="M12 22a7 7 0 0 0 7-7c0-3.2-2.2-5.5-5-8 .2 2-1 3.1-2 3.8C12 7 10 4.5 7 2c.5 4-1 6-2 8a7 7 0 0 0 7 12Z"/><path d="M12 22a3 3 0 0 0 3-3c0-1.3-.9-2.3-2.2-3.8-.1 1.2-.8 1.8-1.5 2.2-.1-1.4-.8-2.4-2-3.6.1 2-.3 2.7-.3 4.2a3 3 0 0 0 3 4Z"/>',
        "trophy": '<path d="M8 21h8m-4-4v4M7 4h10v5a5 5 0 0 1-10 0V4ZM7 7H4v2a4 4 0 0 0 4 4m9-6h3v2a4 4 0 0 1-4 4"/>',
    }
    return f'<g transform="translate({x} {y})" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{paths[name]}</g>'


def render_languages(data: dict[str, int], colors: dict[str, str], c: dict[str, str]) -> tuple[str, str]:
    top = sorted(data.items(), key=lambda item: item[1], reverse=True)[:8]
    total = sum(data.values())
    if not top or total <= 0:
        return (
            f'<text x="30" y="323" font-family="Arial,sans-serif" font-size="12" fill="{c["muted"]}">Indisponível nesta atualização</text>',
            f'<text x="30" y="354" font-family="Arial,sans-serif" font-size="10" fill="{c["muted"]}">Linguagens indisponíveis</text>',
        )
    rest = total - sum(size for _, size in top)
    segments = [(name, size) for name, size in top]
    if rest:
        segments.append(("Outras", rest))
    x, bar_y, bar_w = 30.0, 300, 900.0
    bars: list[str] = []
    for name, size in segments:
        ratio = size / total
        segment_width = bar_w * ratio
        color = colors.get(name, LANGUAGE_COLORS.get(name, NEUTRAL_LANGUAGE))
        bars.append(f'<rect x="{x:.2f}" y="{bar_y}" width="{segment_width:.2f}" height="12" fill="{color}"><title>{escape(name)} · {ratio * 100:.1f}%</title></rect>')
        x += segment_width
    legend: list[str] = []
    for index, (name, size) in enumerate(segments):
        col, row = index % 4, index // 4
        lx, ly = 30 + col * 228, 333 + row * 21
        color = colors.get(name, LANGUAGE_COLORS.get(name, NEUTRAL_LANGUAGE))
        legend.append(
            f'<rect x="{lx}" y="{ly - 9}" width="8" height="8" rx="2" fill="{color}"/>'
            f'<text x="{lx + 14}" y="{ly}" font-family="Arial,sans-serif" font-size="10" fill="{c["text"]}">{escape(name)} · {size / total * 100:.1f}%</text>'
        )
    return "".join(bars), "".join(legend)


def render_activity(monthly: dict[str, int], c: dict[str, str], range_end: str) -> str:
    end = date.fromisoformat(range_end)
    first = end.replace(day=1)
    months: list[date] = []
    cursor = first
    for _ in range(11):
        cursor = (cursor - timedelta(days=1)).replace(day=1)
        months.append(cursor)
    months.reverse()
    months.append(first)
    values = [int(monthly.get(month.strftime("%Y-%m"), 0)) for month in months]
    maximum = max(values, default=0) or 1
    x0, y0, chart_w, chart_h = 36, 448, 888, 90
    step = chart_w / 12
    bars = [f'<line x1="{x0}" y1="{y0 + chart_h}" x2="{x0 + chart_w}" y2="{y0 + chart_h}" stroke="{c["grid"]}"/>']
    for index, (month, value) in enumerate(zip(months, values)):
        height = max(2, chart_h * value / maximum) if value else 2
        x = x0 + index * step + 12
        y = y0 + chart_h - height
        bars.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="35" height="{height:.1f}" rx="4" fill="{c["accent"]}" opacity="{0.45 + 0.55 * value / maximum if value else 0.18:.2f}"><title>{month.strftime("%B %Y")}: {value} contribuições</title></rect>')
        label = ("Jan", "Fev", "Mar", "Abr", "Mai", "Jun", "Jul", "Ago", "Set", "Out", "Nov", "Dez")[month.month - 1]
        bars.append(f'<text x="{x + 17.5:.1f}" y="{y0 + chart_h + 20}" text-anchor="middle" font-family="Arial,sans-serif" font-size="9" fill="{c["muted"]}">{label}</text>')
    return "".join(bars)


def render(theme: str, data: dict[str, Any] | None) -> str:
    c = PALETTE[theme]
    stats = data or {}
    now = stats.get("range_end", "—")
    start = stats.get("range_start", "—")
    start_label = date.fromisoformat(start).strftime("%d/%m/%Y") if start != "—" else "—"
    end_label = date.fromisoformat(now).strftime("%d/%m/%Y") if now != "—" else "—"

    cards: list[str] = []
    card_w, card_h, gap_x, gap_y = 216, 76, 12, 10
    for index, (label, key, period, icon_name) in enumerate(METRICS):
        col, row = index % 4, index // 4
        x, y = 24 + col * (card_w + gap_x), 66 + row * (card_h + gap_y)
        value = escape(stats.get(key, "—"))
        cards.append(
            f'<rect x="{x}" y="{y}" width="{card_w}" height="{card_h}" rx="11" fill="{c["panel"]}" stroke="{c["line"]}"/>'
            f'{icon(icon_name, x + 14, y + 13, c["accent"])}'
            f'<text x="{x + 48}" y="{y + 27}" font-family="Arial,sans-serif" font-size="11" font-weight="600" fill="{c["text"]}">{label}</text>'
            f'<text x="{x + 48}" y="{y + 57}" font-family="Arial,sans-serif" font-size="24" font-weight="700" fill="{c["text"]}">{value}</text>'
            f'<text x="{x + card_w - 10}" y="{y + 58}" text-anchor="end" font-family="Arial,sans-serif" font-size="8" fill="{c["muted"]}">{period}</text>'
        )

    language_bar, language_legend = render_languages(stats.get("languages", {}), stats.get("language_colors", {}), c)
    activity = render_activity(stats.get("monthly", {}), c, now) if now != "—" else (
        f'<text x="36" y="480" font-family="Arial,sans-serif" font-size="12" fill="{c["muted"]}">Indisponível nesta atualização</text>'
    )
    private_note = " · token agregado configurado" if stats.get("private_aggregates_enabled") else " · apenas dados públicos"
    activity_note = f"{start_label} — {end_label} · contribuições por mês{private_note}"
    description = "Cards de métricas do GitHub, streaks, linguagens por cor e gráfico mensal de contribuições nos últimos doze meses."
    if not data:
        description = "Estatísticas aguardando uma execução autenticada do workflow de atualização."
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 960 590" role="img" aria-labelledby="title desc">
<title id="title">GitHub Analytics · {USERNAME}</title><desc id="desc">{description}</desc>
<rect width="960" height="590" rx="16" fill="{c["bg"]}" stroke="{c["line"]}"/>
<text x="24" y="35" font-family="Arial,sans-serif" font-size="20" font-weight="700" fill="{c["text"]}">GitHub Analytics</text>
<text x="936" y="34" text-anchor="end" font-family="Arial,sans-serif" font-size="10" fill="{c["muted"]}">ÚLTIMOS 12 MESES · {start_label} — {end_label}</text>
{''.join(cards)}
<text x="24" y="253" font-family="Arial,sans-serif" font-size="13" font-weight="700" fill="{c["text"]}">Linguagens</text>
<text x="936" y="253" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="{c["muted"]}">repositórios públicos próprios · cores GitHub Linguist</text>
<rect x="30" y="300" width="900" height="12" rx="6" fill="{c["track"]}"/>{language_bar}
{language_legend}
<text x="24" y="423" font-family="Arial,sans-serif" font-size="13" font-weight="700" fill="{c["text"]}">Atividade</text>
<text x="936" y="423" text-anchor="end" font-family="Arial,sans-serif" font-size="9" fill="{c["muted"]}">{escape(activity_note)}</text>
{activity}
<text x="24" y="574" font-family="Arial,sans-serif" font-size="9" fill="{c["muted"]}">Gerado via GitHub GraphQL · sem nomes nem detalhes de repositórios privados</text>
</svg>'''


def write_svgs(data: dict[str, Any] | None) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    for theme in PALETTE:
        content = render(theme, data)
        ElementTree.fromstring(content)
        (OUT / f"profile-{theme}.svg").write_text(content, encoding="utf-8")


def main() -> None:
    token = os.environ.get("PROFILE_STATS_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not token:
        raise RuntimeError("Defina GITHUB_TOKEN ou PROFILE_STATS_TOKEN para consultar a API GraphQL.")
    data = fetch_data(token)
    write_svgs(data)


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, KeyError, ValueError, TypeError) as error:
        raise SystemExit(f"Não foi possível atualizar o GitHub Analytics: {error}") from error
