#!/usr/bin/env python3
"""Build small, local SVG analytics from public GitHub repository metadata."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

USERNAME = "EmanoelCavalcante"
ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "assets" / "stats"
PALETTE = {
    "dark": {"bg": "#0b1220", "panel": "#0e1a29", "line": "#24445b", "text": "#eff7fc", "muted": "#94acbd", "accent": "#54d6ff", "track": "#1d3041"},
    "light": {"bg": "#f4f8fb", "panel": "#ffffff", "line": "#c8d8e3", "text": "#102332", "muted": "#516d80", "accent": "#087da5", "track": "#dce8ef"},
}


def get_json(url: str, token: str | None) -> object:
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "profile-stats-generator"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=25) as response:
        return json.load(response)


def fetch_data() -> tuple[list[dict], dict[str, int]]:
    token = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    repos: list[dict] = []
    page = 1
    while True:
        query = urllib.parse.urlencode({"per_page": 100, "page": page, "type": "owner"})
        batch = get_json(f"https://api.github.com/users/{USERNAME}/repos?{query}", token)
        if not isinstance(batch, list):
            raise ValueError("Resposta inesperada da API do GitHub ao listar repositórios")
        repos.extend(repo for repo in batch if not repo.get("fork", False))
        if len(batch) < 100:
            break
        page += 1

    languages: dict[str, int] = {}
    for repo in repos:
        if repo.get("archived"):
            continue
        url = repo.get("languages_url")
        if not url:
            continue
        data = get_json(url, token)
        if isinstance(data, dict):
            for name, size in data.items():
                languages[name] = languages.get(name, 0) + int(size)
    return repos, languages


def escape(value: str) -> str:
    return value.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")


def render(theme: str, repo_count: int, stars: int, languages: dict[str, int]) -> str:
    c = PALETTE[theme]
    top = sorted(languages.items(), key=lambda item: item[1], reverse=True)[:6]
    total = sum(languages.values()) or 1
    width, height = 960, 390
    left, gap = 24, 14
    card_w = (width - left * 2 - gap) / 2
    cards = []
    for index, (label, value, icon) in enumerate((
        ("REPOSITÓRIOS PÚBLICOS", repo_count, "01"),
        ("ESTRELAS RECEBIDAS", stars, "02"),
    )):
        x = left + index * (card_w + gap)
        cards.append(
            f'<rect x="{x}" y="58" width="{card_w}" height="94" rx="12" fill="{c["panel"]}" stroke="{c["line"]}"/>'
            f'<text x="{x + 18}" y="84" font-family="monospace" font-size="10" letter-spacing="1.2" fill="{c["muted"]}">{label}</text>'
            f'<text x="{x + 18}" y="130" font-family="Arial,sans-serif" font-size="32" font-weight="700" fill="{c["text"]}">{value}</text>'
            f'<text x="{x + card_w - 18}" y="130" text-anchor="end" font-family="monospace" font-size="11" fill="{c["accent"]}">{icon}</text>'
        )
    rows = []
    y = 211
    for name, size in top:
        ratio = size / total
        bar_width = 900 * ratio
        rows.append(
            f'<text x="30" y="{y}" font-family="monospace" font-size="12" fill="{c["text"]}">{escape(name)}</text>'
            f'<text x="930" y="{y}" text-anchor="end" font-family="monospace" font-size="11" fill="{c["muted"]}">{ratio * 100:.1f}%</text>'
            f'<rect x="30" y="{y + 9}" width="900" height="5" rx="2.5" fill="{c["track"]}"/>'
            f'<rect x="30" y="{y + 9}" width="{bar_width:.1f}" height="5" rx="2.5" fill="{c["accent"]}"/>'
        )
        y += 27
    if not rows:
        rows.append(f'<text x="30" y="211" font-family="monospace" font-size="12" fill="{c["muted"]}">Dados de linguagens indisponíveis nesta atualização.</text>')
    return f'''<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" role="img" aria-labelledby="title desc">
<title id="title">GitHub Analytics de {USERNAME}</title><desc id="desc">Painel com o total de repositórios públicos próprios, estrelas recebidas e distribuição de linguagens por bytes reportados nos repositórios públicos não arquivados.</desc>
<rect width="{width}" height="{height}" rx="16" fill="{c["bg"]}" stroke="{c["line"]}"/>
<text x="24" y="34" font-family="Arial,sans-serif" font-size="18" font-weight="700" fill="{c["text"]}">GitHub Analytics</text>
<text x="936" y="33" text-anchor="end" font-family="monospace" font-size="10" letter-spacing="1" fill="{c["muted"]}">DADOS PÚBLICOS · ATUALIZAÇÃO SEMANAL</text>
{''.join(cards)}
<text x="30" y="184" font-family="monospace" font-size="10" fill="{c["muted"]}" letter-spacing="1.2">LINGUAGENS · PARTICIPAÇÃO POR BYTES DE CÓDIGO</text>
{''.join(rows)}
<text x="30" y="370" font-family="monospace" font-size="9" fill="{c["muted"]}">Gerado pelo GitHub Actions a partir da API pública do GitHub. Repositórios arquivados não entram na distribuição de linguagens.</text></svg>'''


def main() -> None:
    repos, languages = fetch_data()
    stars = sum(int(repo.get("stargazers_count", 0)) for repo in repos)
    OUT.mkdir(parents=True, exist_ok=True)
    for theme in PALETTE:
        (OUT / f"profile-{theme}.svg").write_text(render(theme, len(repos), stars, languages), encoding="utf-8")


if __name__ == "__main__":
    try:
        main()
    except (urllib.error.URLError, TimeoutError, ValueError, KeyError) as error:
        raise SystemExit(f"Não foi possível atualizar as estatísticas públicas: {error}") from error
