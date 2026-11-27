"""Branded image cards (Instagram, Facebook) and short videos (TikTok), drawn with Pillow and ffmpeg."""
from __future__ import annotations

import io
import subprocess
import tempfile
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

FONTS = Path(__file__).resolve().parent.parent / "brand" / "fonts"
BG, SURFACE, INK, MUTED, LINE = "#111a2a", "#182233", "#eaf1ff", "#9aa6bc", "#26314a"
SCALE = ["#e67c73", "#f6b26b", "#ffd966", "#a9ca7a", "#57bb8a"]   # tough -> great, same as the site


def _font(name: str, size: int) -> ImageFont.FreeTypeFont:
    return ImageFont.truetype(str(FONTS / name), size)


def _hex(c: str) -> tuple[int, int, int]:
    return tuple(int(c[i:i + 2], 16) for i in (1, 3, 5))


def tone_color(t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t)) * (len(SCALE) - 1)
    i = min(int(t), len(SCALE) - 2)
    a, b, f = _hex(SCALE[i]), _hex(SCALE[i + 1]), t - i
    return tuple(round(a[k] + (b[k] - a[k]) * f) for k in range(3))


def _fit(draw: ImageDraw.ImageDraw, text: str, font_name: str, size: int, max_w: int, min_size: int = 28):
    while size > min_size:
        f = _font(font_name, size)
        if draw.textlength(text, font=f) <= max_w:
            return f
        size -= 2
    return _font(font_name, min_size)


def _wrap(draw, text: str, font, max_w: int) -> list[str]:
    lines, cur = [], ""
    for word in text.split():
        trial = (cur + " " + word).strip()
        if draw.textlength(trial, font=font) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = word
    return lines + ([cur] if cur else [])


def render_card(card: dict, eyebrow: str, size: tuple[int, int] = (1080, 1350)) -> bytes:
    W, H = size
    pad = 72
    img = Image.new("RGB", size, BG)
    d = ImageDraw.Draw(img)

    # Scale band across the top, like the site header.
    for x in range(W):
        d.line([(x, 0), (x, 14)], fill=tone_color(x / (W - 1)))

    y = 70 + (H - 1350) // 3
    word = _font("BarlowCondensed-ExtraBold.ttf", 52)
    x = pad
    for i, ch in enumerate("THE SPORTS MATTRESS"):     # wordmark in scale colors, left to right
        d.text((x, y), ch, font=word, fill=tone_color(i / 18))
        x += d.textlength(ch, font=word)
    y += 96
    d.text((pad, y), eyebrow.upper(), font=_font("BarlowCondensed-Bold.ttf", 34), fill=SCALE[4])
    y += 52

    head_font = _font("BarlowCondensed-ExtraBold.ttf", 104)
    for line in _wrap(d, card["headline"].upper(), head_font, W - 2 * pad)[:3]:
        d.text((pad, y), line, font=head_font, fill=INK)
        y += 104
    y += 26
    sub_font = _font("Figtree-Medium.ttf", 36)
    for line in _wrap(d, card["subhead"], sub_font, W - 2 * pad)[:2]:
        d.text((pad, y), line, font=sub_font, fill=MUTED)
        y += 50
    y += 34

    rows = card["rows"][:6]
    footer_h = 130
    row_h = min(118, (H - y - footer_h - 20) // max(len(rows), 1))
    for r in rows:
        d.rounded_rectangle([pad, y, W - pad, y + row_h - 16], radius=18, fill=SURFACE, outline=LINE, width=2)
        cy = y + (row_h - 16) / 2
        d.rounded_rectangle([pad + 22, cy - 22, pad + 66, cy + 22], radius=10, fill=tone_color(float(r.get("tone", 0.5))))
        val_font = _fit(d, r["value"], "BarlowCondensed-ExtraBold.ttf", 52, 330)
        vw = d.textlength(r["value"], font=val_font)
        d.text((W - pad - 28 - vw, cy), r["value"], font=val_font, fill=INK, anchor="lm")
        lab_font = _fit(d, r["label"], "Figtree-Bold.ttf", 38, int(W - 2 * pad - 130 - vw - 40), 24)
        d.text((pad + 90, cy), r["label"], font=lab_font, fill=INK, anchor="lm")
        y += row_h

    d.line([(pad, H - footer_h), (W - pad, H - footer_h)], fill=LINE, width=2)
    d.text((pad, H - footer_h / 2), "sportsmattress.io", font=_font("BarlowCondensed-Bold.ttf", 46), fill=INK, anchor="lm")
    tag = "Matchups you can sleep on."
    tf = _font("Figtree-Medium.ttf", 30)
    d.text((W - pad - d.textlength(tag, font=tf), H - footer_h / 2), tag, font=tf, fill=MUTED, anchor="lm")

    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_cover(headline: str, eyebrow: str, size: tuple[int, int] = (1200, 630)) -> bytes:
    """Blog cover / share image (1200x630): wordmark, eyebrow, big headline, scale band."""
    W, H = size
    pad = 72
    img = Image.new("RGB", size, BG)
    d = ImageDraw.Draw(img)
    for x in range(W):
        d.line([(x, 0), (x, 14)], fill=tone_color(x / (W - 1)))
        d.line([(x, H - 14), (x, H)], fill=tone_color(x / (W - 1)))
    word = _font("BarlowCondensed-ExtraBold.ttf", 44)
    x, y = pad, 58
    for i, ch in enumerate("THE SPORTS MATTRESS"):
        d.text((x, y), ch, font=word, fill=tone_color(i / 18))
        x += d.textlength(ch, font=word)
    d.text((pad, 126), eyebrow.upper(), font=_font("BarlowCondensed-Bold.ttf", 34), fill=SCALE[4])
    size_h = 118
    while size_h > 60:
        f = _font("BarlowCondensed-ExtraBold.ttf", size_h)
        lines = _wrap(d, headline.upper(), f, W - 2 * pad)
        if len(lines) <= 3 and 180 + len(lines) * size_h <= H - 110:
            break
        size_h -= 6
    y = 184
    for line in lines[:3]:
        d.text((pad, y), line, font=f, fill=INK)
        y += size_h
    d.text((pad, H - 70), "sportsmattress.io", font=_font("BarlowCondensed-Bold.ttf", 40), fill=MUTED, anchor="lm")
    buf = io.BytesIO()
    img.save(buf, "PNG", optimize=True)
    return buf.getvalue()


def render_video(card: dict, eyebrow: str, seconds: int = 8) -> bytes:
    """A 1080x1920 MP4 of the card with a slow zoom (TikTok wants vertical video)."""
    png = render_card(card, eyebrow, size=(1080, 1920))
    with tempfile.TemporaryDirectory() as tmp:
        src, out = Path(tmp) / "card.png", Path(tmp) / "card.mp4"
        src.write_bytes(png)
        frames = seconds * 30
        subprocess.run([
            "ffmpeg", "-y", "-loglevel", "error", "-loop", "1", "-i", str(src),
            "-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-vf", f"scale=2160:-1,zoompan=z='min(zoom+0.0006,1.06)':d={frames}:s=1080x1920:fps=30",
            "-t", str(seconds), "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest",
            "-movflags", "+faststart", str(out)], check=True)
        return out.read_bytes()
