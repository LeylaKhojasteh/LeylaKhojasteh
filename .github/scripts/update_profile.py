"""Refresh Leyla's GitHub activity visuals from the public contribution calendar."""

from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta, timezone
from html import escape
import json
import os
from pathlib import Path
import sys
from urllib.parse import quote
from urllib.request import Request, urlopen

from PIL import Image, ImageDraw, ImageFont

API = "https://api.github.com"
ROOT = Path(__file__).resolve().parents[2]
ASSETS = ROOT / "assets"
STATS_OUTPUT = ASSETS / "github-stats.svg"
HEATMAP_OUTPUT = ASSETS / "contribution-heatmap.gif"
STREAK_OUTPUT = ASSETS / "contribution-streak.svg"
DAY = timedelta(days=1)
COLORS = {
    "Python": "#8db9ff", "TypeScript": "#5e9ffc", "CSS": "#bd9bfa",
    "HTML": "#f0a37a", "JavaScript": "#f7d88e", "MQL4": "#a7e2bb",
    "MQL5": "#f3a5dc", "Other": "#7183a3",
}
ACCENTS = ["#92b9ff", "#f0a5d5", "#a9e3ed", "#bdb2fa", "#f7c28c"]
QUERY = """
query ProfileCalendar($login: String!, $from: DateTime!, $to: DateTime!) {
  user(login: $login) {
    contributionsCollection(from: $from, to: $to) {
      contributionCalendar { weeks { contributionDays { date contributionCount } } }
    }
  }
}
"""


def github(path, token=None, body=None):
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "Leyla-GitHub-Profile"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    payload = None
    if body is not None:
        payload = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    with urlopen(Request(API + path, data=payload, headers=headers), timeout=30) as reply:
        return json.load(reply)


def get_calendar(login, token):
    end_date = datetime.now(timezone.utc).date()
    start_date = end_date - 364 * DAY
    start = datetime.combine(start_date, datetime.min.time(), timezone.utc)
    end = datetime.combine(end_date, datetime.max.time(), timezone.utc)
    result = github("/graphql", token, {
        "query": QUERY,
        "variables": {"login": login, "from": start.isoformat(), "to": end.isoformat()},
    })
    if result.get("errors") or not result.get("data", {}).get("user"):
        raise RuntimeError(f"GitHub could not return the contribution calendar: {result.get('errors')}")
    weeks = result["data"]["user"]["contributionsCollection"]["contributionCalendar"]["weeks"]
    calendar = {
        item["date"]: int(item["contributionCount"])
        for week in weeks for item in week["contributionDays"]
        if start_date.isoformat() <= item["date"] <= end_date.isoformat()
    }
    # Keep every day in the rolling 365-day window, including zero-contribution days.
    return {
        (start_date + offset * DAY).isoformat(): calendar.get((start_date + offset * DAY).isoformat(), 0)
        for offset in range(365)
    }


def get_languages(login, token):
    repositories = []
    page = 1
    while True:
        batch = github(f"/users/{quote(login)}/repos?type=owner&per_page=100&page={page}", token)
        repositories.extend(batch)
        if len(batch) < 100:
            break
        page += 1

    def languages(repo):
        return github(f"/repos/{quote(login)}/{quote(repo['name'])}/languages", token)

    eligible = [repo for repo in repositories if not repo["fork"]]
    result = Counter()
    with ThreadPoolExecutor(max_workers=4) as executor:
        for counts in executor.map(languages, eligible):
            result.update(counts)
    return len(repositories), dict(result)


def summarize(counts):
    calendar = {date.fromisoformat(day): int(count) for day, count in counts.items()}
    if not calendar:
        raise ValueError("No contribution dates available")
    start, end = min(calendar), max(calendar)
    longest = chain = 0
    for offset in range((end - start).days + 1):
        chain = chain + 1 if calendar.get(start + offset * DAY, 0) else 0
        longest = max(longest, chain)

    # GitHub's current streak convention treats an inactive current day as still in progress.
    current = 0
    latest = end if calendar[end] else end - DAY
    while calendar.get(latest, 0):
        current += 1
        latest -= DAY
    return sum(calendar.values()), sum(value > 0 for value in calendar.values()), max(calendar.values()), current, longest, end


def font(size, bold=False):
    path = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def heat_level(count, maximum):
    if count <= 0:
        return "#1a2942"
    ratio = count / max(1, maximum)
    if ratio <= 0.20:
        return "#0e4429"
    if ratio <= 0.45:
        return "#006d32"
    if ratio <= 0.72:
        return "#26a641"
    return "#39d353"


def render_heatmap(counts):
    calendar = {date.fromisoformat(day): int(count) for day, count in counts.items()}
    end_date = max(calendar)
    start_date = end_date - 364 * DAY
    first_sunday = start_date - timedelta(days=(start_date.weekday() + 1) % 7)
    last_saturday = end_date + timedelta(days=(5 - end_date.weekday()) % 7)
    weeks = (last_saturday - first_sunday).days // 7 + 1

    width, height = 900, 188
    cell, gap = 10, 4
    step = cell + gap
    left, top = 88, 62
    grid_width = weeks * step - gap
    max_count = max(calendar.values(), default=0)
    days = []
    for col in range(weeks):
        for row in range(7):
            current = first_sunday + col * 7 * DAY + row * DAY
            if start_date <= current <= end_date:
                count = calendar.get(current, 0)
                days.append((col, row, count, heat_level(count, max_count)))

    months = []
    seen = set()
    for col in range(weeks):
        current = first_sunday + col * 7 * DAY
        for row in range(7):
            day = current + row * DAY
            if day.month not in seen and start_date <= day <= end_date:
                months.append((col, day.strftime("%b")))
                seen.add(day.month)
                break

    def base_frame():
        image = Image.new("RGB", (width, height), "#101a2d")
        draw = ImageDraw.Draw(image)
        # A subtle navy gradient gives the heatmap the same visual language as the header.
        for y in range(height):
            t = y / max(1, height - 1)
            c1, c2 = (16, 26, 45), (22, 29, 52)
            color = tuple(round(c1[i] * (1 - t) + c2[i] * t) for i in range(3))
            draw.line((0, y, width, y), fill=color)
        draw.rounded_rectangle((1, 1, width - 2, height - 2), radius=13, outline="#3a4562", width=1)
        draw.text((24, 18), "CONTRIBUTION ACTIVITY", font=font(14, True), fill="#f2eaff")
        draw.text((width - 210, 20), "LAST 365 DAYS · UTC", font=font(10), fill="#aebbd7")
        draw.text((24, 70), "Mon", font=font(9), fill="#9ba9c6")
        draw.text((24, 96), "Wed", font=font(9), fill="#9ba9c6")
        draw.text((24, 122), "Fri", font=font(9), fill="#9ba9c6")
        for col, label in months:
            x = left + col * step
            if x < width - 36:
                draw.text((x, 43), label, font=font(9), fill="#aebbd7")
        # Empty days remain visible as quiet navy cells; active days fly into these positions.
        for col, row, count, color in days:
            x, y = left + col * step, top + row * step
            draw.rounded_rectangle((x, y, x + cell, y + cell), radius=2, fill="#1a2942")
        return image

    active = [(c, r, count, color) for c, r, count, color in days if count > 0]
    frame_count = 42
    frames = []
    durations = []
    for frame_index in range(frame_count):
        image = base_frame()
        draw = ImageDraw.Draw(image)
        for col, row, count, color in active:
            # Columns arrive in a left-to-right wave. Every tile starts beyond the nearest edge.
            start_frame = int((col / max(1, weeks - 1)) * 17 + (row % 3) * 0.5)
            travel_frames = 10
            progress = (frame_index - start_frame) / travel_frames
            if progress <= 0:
                continue
            target_x = left + col * step
            target_y = top + row * step
            if progress >= 1:
                x, y = target_x, target_y
            else:
                eased = 1 - (1 - min(1, progress)) ** 3
                origin_x = -cell - 8 if col < weeks / 2 else width + 8
                origin_y = target_y + (12 if row % 2 == 0 else -12)
                x = round(origin_x + (target_x - origin_x) * eased)
                y = round(origin_y + (target_y - origin_y) * eased)
            draw.rounded_rectangle((x, y, x + cell, y + cell), radius=2, fill=color)
            if progress < 1:
                draw.rounded_rectangle((x - 1, y - 1, x + cell + 1, y + cell + 1), radius=3, outline="#b5f6d2", width=1)
        frames.append(image)
        durations.append(70)

    # The finished graph holds on screen; the animation plays once rather than looping forever.
    frames.append(base_frame())
    final_draw = ImageDraw.Draw(frames[-1])
    for col, row, count, color in active:
        x, y = left + col * step, top + row * step
        final_draw.rounded_rectangle((x, y, x + cell, y + cell), radius=2, fill=color)
    final_draw.text((left, 164), "Less", font=font(9), fill="#aebbd7")
    for index, color in enumerate(["#1a2942", "#0e4429", "#006d32", "#26a641", "#39d353"]):
        x = left + 35 + index * 17
        final_draw.rounded_rectangle((x, 164, x + 10, 174), radius=2, fill=color)
    final_draw.text((left + 132, 164), "More", font=font(9), fill="#aebbd7")
    durations.append(2200)
    frames[0].save(
        HEATMAP_OUTPUT, save_all=True, append_images=frames[1:], duration=durations,
        disposal=2, optimize=True,
    )


def render_streak(counts):
    total, active, busiest, current, longest, end = summarize(counts)
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="900" height="190" viewBox="0 0 900 190" role="img" aria-labelledby="title desc">
<title id="title">Leyla's GitHub contribution streak</title>
<desc id="desc">{total} contributions, current streak {current} days, longest streak {longest} days, through {end.isoformat()} UTC.</desc>
<defs><linearGradient id="bg" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#111c32"/><stop offset="1" stop-color="#211b3c"/></linearGradient><linearGradient id="pink" x1="0" y1="0" x2="1" y2="1"><stop stop-color="#f3a6d7"/><stop offset="1" stop-color="#9bc8ff"/></linearGradient></defs>
<style>text{{font-family:system-ui,-apple-system,Segoe UI,sans-serif}}.heading{{fill:#f4efff;font-size:17px;font-weight:650}}.value{{fill:#f5f2ff;font-size:34px;font-weight:750}}.accent{{fill:url(#pink)}}.label{{fill:#bdc9e2;font-size:13px}}.note{{fill:#8493b2;font-size:10px}}</style>
<rect x="1" y="1" width="898" height="188" rx="16" fill="url(#bg)" stroke="#414663"/>
<text x="26" y="31" class="heading">Contribution Streak</text>
<path d="M300 49v111M600 49v111" stroke="#414663"/>
<text x="150" y="101" text-anchor="middle" class="value">{total:,}</text>
<text x="150" y="129" text-anchor="middle" class="label">Total Contributions</text>
<circle cx="450" cy="92" r="47" fill="none" stroke="#3b4260" stroke-width="6"/>
<circle cx="450" cy="92" r="47" fill="none" stroke="url(#pink)" stroke-width="6" stroke-linecap="round" stroke-dasharray="{min(295, max(0, current / max(1, longest) * 295)):.1f} 296" transform="rotate(-90 450 92)"/>
<text x="450" y="101" text-anchor="middle" class="value accent">{current}</text>
<text x="450" y="159" text-anchor="middle" class="label">Current Streak · Days</text>
<text x="750" y="101" text-anchor="middle" class="value">{longest}</text>
<text x="750" y="129" text-anchor="middle" class="label">Longest Streak · Days</text>
<text x="26" y="176" class="note">GitHub contribution calendar · Updated {end.isoformat()} UTC</text>
</svg>'''
    STREAK_OUTPUT.write_text(svg, encoding="utf-8")


def chart(calendar, repo_count, languages):
    contributions, active, busiest, current, longest, end = summarize(calendar)
    total_bytes = sum(languages.values())
    ranked = sorted((item for item in languages.items() if item[1] > 0), key=lambda item: (-item[1], item[0]))
    top = ranked if len(ranked) <= 8 else ranked[:7]
    remainder = total_bytes - sum(count for _, count in top)
    if remainder:
        top.append(("Other", remainder))

    def text(x, y, value, style="label"):
        return f'<text x="{x}" y="{y}" class="{style}">{escape(str(value))}</text>'

    svg = [
        '<svg xmlns="http://www.w3.org/2000/svg" width="840" height="366" viewBox="0 0 840 366" role="img" aria-labelledby="title description">',
        '<title id="title">GitHub activity overview and most-used languages</title>',
        f'<desc id="description">{contributions:,} contributions, {active:,} active days, '
        f'{repo_count:,} public repositories, busiest day {busiest} contributions.</desc>',
        '<defs><linearGradient id="background" x2="1" y2="1" gradientUnits="objectBoundingBox">'
        '<stop stop-color="#14213c"/><stop offset="1" stop-color="#19182f"/></linearGradient>'
        '<clipPath id="language-bar"><rect x="24" y="215" width="792" height="9" rx="4.5"/></clipPath></defs>',
        '<style>text{font-family:system-ui,-apple-system,Segoe UI,sans-serif}'
        '.title{fill:#f4f1ff;font-size:19px;font-weight:650}'
        '.value{fill:#c4d6ff;font-size:27px;font-weight:700;font-variant-numeric:tabular-nums}'
        '.label{fill:#dde4f7;font-size:13px}'
        '.small{fill:#aebbd7;font-size:11px}'
        '.lang{fill:#e2e8fc;font-size:12px;font-weight:550}</style>',
        '<g fill="url(#background)" stroke="#494364">'
        '<rect x=".5" y=".5" width="839" height="136" rx="15"/>'
        '<rect x=".5" y="148.5" width="839" height="195" rx="15"/></g>',
        '<path d="M215 61v53m199-53v53m195-53v53" stroke="#424364"/>',
        text(24, 35, "Activity Overview", "title"), text(686, 33, "Past 365 days · UTC", "small"),
        text(24, 183, "Most Used Languages", "title"),
        text(24, 201, "Code bytes in public, non-fork repositories", "small"),
    ]
    for x, value, label in [(24, repo_count, "Public repositories"), (239, active, "Active days"),
                            (438, busiest, "Busiest day"), (633, contributions, "Contributions")]:
        svg.extend([text(x, 87, f"{value:,}", "value"), text(x, 109, label)])
    if top and total_bytes:
        x = 24.0
        svg.append('<g clip-path="url(#language-bar)">')
        for index, (language, count) in enumerate(top):
            width = 792 * count / total_bytes
            color = COLORS.get(language, ACCENTS[index % len(ACCENTS)])
            svg.append(f'<rect x="{x:.3f}" y="215" width="{width:.3f}" height="9" fill="{color}"/>')
            x += width
        svg.append("</g>")
        for index, (language, count) in enumerate(top):
            x = 24 + index // 4 * 410
            y = 250 + index % 4 * 22
            color = COLORS.get(language, ACCENTS[index % len(ACCENTS)])
            svg.extend([f'<circle cx="{x + 4}" cy="{y - 4}" r="3.5" fill="{color}"/>',
                        text(x + 14, y, f"{language}  {100 * count / total_bytes:.1f}%", "lang")])
    else:
        svg.append(text(24, 250, "No language data available"))
    svg.append(text(2, 361, f"Source: GitHub · {end.isoformat()} UTC", "small"))
    return "\n".join(svg + ["</svg>", ""])


if __name__ == "__main__":
    ASSETS.mkdir(parents=True, exist_ok=True)
    if len(sys.argv) == 2:
        snapshot = json.loads(Path(sys.argv[1]).read_text())
        calendar = snapshot["calendar"]
        repo_count = snapshot["repositories"]
        languages = snapshot["languages"]
    else:
        token = os.environ.get("GH_TOKEN")
        login = os.environ.get("PROFILE_LOGIN", "LeylaKhojasteh")
        if not token:
            raise RuntimeError("GH_TOKEN is required. Set it to the workflow's GITHUB_TOKEN.")
        calendar = get_calendar(login, token)
        repo_count, languages = get_languages(login, token)

    render_heatmap(calendar)
    render_streak(calendar)
    STATS_OUTPUT.write_text(chart(calendar, repo_count, languages), encoding="utf-8")
    print(f"Updated contribution heatmap, streak card and language stats for {PROFILE_LOGIN if 'PROFILE_LOGIN' in globals() else os.environ.get('PROFILE_LOGIN', 'LeylaKhojasteh')}.")
