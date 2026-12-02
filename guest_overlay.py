"""
Interface do convidado desenhada DENTRO do frame da câmera (Pillow), em vez de
widgets do Tkinter por cima do preview: o Tkinter não tem transparência, então
caixas sólidas escondem a imagem. Aqui o degradê escuro, os botões em pílula, o
número gigante da contagem (com anel de tempo), o flash do clique e a barra de
gravação são compostos no próprio quadro a cada atualização.

`compose(base, state, ctx)` recebe a imagem do preview (RGBA, já no tamanho da
tela) e devolve (imagem final, botões clicáveis). Os botões da tela inicial são
só retângulos desenhados: o app faz o "hit test" do toque (`hit_test`).

Tudo que é fixo (degradê, pílulas, ícones, anéis) vem de caches por tamanho; por
quadro só entram a composição e o texto.
"""
import functools
import math

import numpy as np
from PIL import Image, ImageDraw

import theme

# Estados que o app já usa (kiosk_app.STATE_*); strings, pra não importar o app.
IDLE, COUNTDOWN, CAPTURING, RECORDING = "idle", "countdown", "capturing", "recording"

WHITE = (255, 255, 255, 255)
SS = 4  # supersampling dos ícones/anéis


def _scale(w, h):
    """Fator de escala da interface: 1.0 em 1920x1080, nunca abaixo de 0.55."""
    return max(0.55, min(w / 1920.0, h / 1080.0))


def _paste(base, img, x, y):
    """alpha_composite com recorte (o destino pode sair da tela)."""
    x, y = int(x), int(y)
    w, h = img.size
    bw, bh = base.size
    sx, sy = max(0, -x), max(0, -y)
    ex, ey = min(w, bw - x), min(h, bh - y)
    if ex <= sx or ey <= sy:
        return
    base.alpha_composite(img.crop((sx, sy, ex, ey)), (x + sx, y + sy))


# --- peças em cache -------------------------------------------------------

@functools.lru_cache(maxsize=16)
def _scrim(w, h, frac, max_alpha):
    """Degradê preto transparente em cima -> opaco embaixo (o 'chão' do texto)."""
    ramp = max(2, int(h * frac))
    a = (np.linspace(0, 1, ramp, dtype=np.float32) ** 1.7) * max_alpha
    arr = np.zeros((ramp, w, 4), dtype=np.uint8)
    arr[..., 3] = a[:, None].astype(np.uint8)
    return Image.fromarray(arr, "RGBA")


@functools.lru_cache(maxsize=64)
def _pill(w, h, variant, boost):
    """Botão em pílula (sem texto). boost = clareamento (hover/pulso)."""
    if variant == "primary":
        fill, outline, ow = tuple(theme.lighten(c, boost) for c in theme.GRADIENT), None, 0
    elif variant == "secondary":
        fill, outline, ow = tuple(theme.lighten(c, boost) for c in (theme.ACCENT3, theme.ACCENT2)), None, 0
    else:  # ghost
        fill, outline, ow = theme.mix(theme.BG_CARD, "#ffffff", boost), theme.ACCENT, 3
    return theme.rounded_image(w, h, h // 2, fill, outline, ow)


@functools.lru_cache(maxsize=32)
def _icon(name, size, color):
    """Ícone simples (play / camera / video / star) em RGBA, com antialias."""
    big = size * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    c, r = big / 2, big * 0.42
    if name == "play":
        d.polygon([(c - r * 0.55, c - r * 0.9), (c - r * 0.55, c + r * 0.9), (c + r * 0.95, c)], fill=color)
    elif name == "camera":
        d.rounded_rectangle([c - r, c - r * 0.6, c + r, c + r * 0.8], radius=r * 0.18, fill=color)
        d.rectangle([c - r * 0.4, c - r * 1.0, c + r * 0.15, c - r * 0.55], fill=color)
        d.ellipse([c - r * 0.45, c - r * 0.2, c + r * 0.45, c + r * 0.7], fill=(0, 0, 0, 0))
        d.ellipse([c - r * 0.3, c - r * 0.05, c + r * 0.3, c + r * 0.55], fill=color)
    elif name == "video":
        d.rounded_rectangle([c - r, c - r * 0.65, c + r * 0.35, c + r * 0.65], radius=r * 0.15, fill=color)
        d.polygon([(c + r * 0.45, c - r * 0.3), (c + r * 1.05, c - r * 0.65),
                   (c + r * 1.05, c + r * 0.65), (c + r * 0.45, c + r * 0.3)], fill=color)
    elif name == "star":
        pts = []
        for i in range(10):
            a = math.radians(-90 + i * 36)
            rad = r * 1.1 if i % 2 == 0 else r * 0.5
            pts.append((c + math.cos(a) * rad, c + math.sin(a) * rad))
        d.polygon(pts, fill=color)
    return img.resize((size, size), Image.LANCZOS)


@functools.lru_cache(maxsize=160)
def _ring(diameter, progress_steps, step):
    """Disco escuro translúcido com anel de progresso (acentuado) e trilho.
    `step`/`progress_steps` = fração do anel que ainda resta (0..1)."""
    d = int(diameter)
    big = d * SS
    img = Image.new("RGBA", (big, big), (0, 0, 0, 0))
    g = ImageDraw.Draw(img)
    g.ellipse([0, 0, big - 1, big - 1], fill=(8, 6, 16, 150))
    w = int(big * 0.055)
    pad = w
    box = [pad, pad, big - 1 - pad, big - 1 - pad]
    g.ellipse(box, outline=(255, 255, 255, 55), width=w)
    remaining = step / float(progress_steps)
    if remaining > 0.004:
        r, gr, b = theme.hex_to_rgb(theme.ACCENT2)
        g.arc(box, start=-90, end=-90 + 360 * remaining, fill=(r, gr, b, 255), width=w)
    return img.resize((d, d), Image.LANCZOS)


def _text(layer_or_base, xy, text, font, fill=WHITE, anchor="mm", shadow=True):
    """Texto com sombra suave (legível sobre qualquer imagem)."""
    d = ImageDraw.Draw(layer_or_base)
    x, y = xy
    if shadow:
        off = max(2, int(font.size * 0.04))
        d.text((x + off, y + off * 1.4), text, font=font, fill=(0, 0, 0, 150), anchor=anchor)
    d.text((x, y), text, font=font, fill=fill, anchor=anchor)


def _draw_button(base, hit_list, key, label, icon, variant, cx, cy, bw, bh, boost, scale):
    pill = _pill(int(bw), int(bh), variant, boost)
    x, y = cx - bw / 2, cy - bh / 2
    _paste(base, pill, x, y)
    text_color = theme.TEXT_ON_ACCENT if variant == "primary" else "#ffffff"
    font = theme.pil_font(int(bh * 0.40), "bold")
    isize = int(bh * 0.46)
    text_w = ImageDraw.Draw(base).textlength(label, font=font)
    gap = bh * 0.22
    total = isize + gap + text_w
    sx = cx - total / 2
    if icon:
        _paste(base, _icon(icon, isize, text_color if variant != "ghost" else theme.ACCENT), sx, cy - isize / 2)
    ImageDraw.Draw(base).text((sx + isize + gap, cy), label, font=font, fill=text_color, anchor="lm")
    hit_list.append((key, (int(x), int(y), int(x + bw), int(y + bh))))


# --- estados --------------------------------------------------------------

def _draw_idle(base, ctx, hits):
    w, h = base.size
    s = _scale(w, h)
    scrim = _scrim(w, h, 0.42, 215)
    _paste(base, scrim, 0, h - scrim.height)

    buttons = ctx.get("buttons") or []
    bh, bw = 118 * s, 640 * s
    gap = 34 * s
    t = ctx.get("t", 0.0)
    pulse = round((math.sin(t * 3.2) + 1) / 2 * 0.2 / 0.04) * 0.04  # degraus -> reaproveita o cache
    cy_first = h - 90 * s - bh / 2 - (len(buttons) - 1) * (bh + gap)
    title_y = cy_first - bh / 2 - (150 if ctx.get("subtitle") else 95) * s
    _text(base, (w / 2, title_y), ctx.get("title") or "Toque para começar",
          theme.pil_font(int(76 * s), "black"))
    if ctx.get("subtitle"):
        _text(base, (w / 2, title_y + 70 * s), ctx["subtitle"], theme.pil_font(int(30 * s), "semibold"),
              fill=(255, 255, 255, 215))
    for i, btn in enumerate(buttons):
        cy = cy_first + i * (bh + gap)
        boost = pulse if i == 0 else 0.0
        _draw_button(base, hits, btn["key"], btn["label"], btn.get("icon"), btn.get("variant", "primary"),
                     w / 2, cy, bw, bh, boost, s)


def _draw_frame(base, rect):
    """Cantoneiras brancas marcando o quadrado que vira mosaico."""
    x0, y0, x1, y1 = rect
    arm = int((x1 - x0) * 0.12)
    thick = max(4, int((x1 - x0) * 0.012))
    d = ImageDraw.Draw(base)
    for cx, cy, sx, sy in ((x0, y0, 1, 1), (x1, y0, -1, 1), (x0, y1, 1, -1), (x1, y1, -1, -1)):
        for color, off in (((0, 0, 0, 140), 3), (WHITE, 0)):
            d.line([(cx + off, cy + off), (cx + sx * arm + off, cy + off)], fill=color, width=thick)
            d.line([(cx + off, cy + off), (cx + off, cy + sy * arm + off)], fill=color, width=thick)


def _draw_countdown(base, ctx, hits):
    w, h = base.size
    s = _scale(w, h)
    value = int(ctx.get("value", 0))
    frac = min(1.0, max(0.0, ctx.get("frac", 0.0)))   # quanto do segundo já passou
    framed = ctx.get("frame")
    if framed:
        _draw_frame(base, framed)
    # com enquadramento (mosaico), o contador vai pra baixo e não tapa o rosto
    diameter = int(min(w, h) * (0.24 if framed else 0.46))
    steps = 24
    step = int(round((1 - frac) * steps))
    ring = _ring(diameter, steps, step)
    cx, cy = w / 2, (h - diameter / 2 - 30 * s) if framed else h / 2
    _paste(base, ring, cx - diameter / 2, cy - diameter / 2)
    # o número "estoura" no começo de cada segundo (1.3x -> 1.0x em 0.25 s)
    pop = 1.0 + 0.3 * max(0.0, 1 - frac / 0.25)
    size = int(diameter * 0.62 * round(pop * 12) / 12)
    _text(base, (cx, cy - diameter * 0.02), str(value), theme.pil_font(size, "black"))
    caption = ctx.get("caption")
    if caption:
        font = theme.pil_font(int(46 * s), "bold")
        tw = ImageDraw.Draw(base).textlength(caption, font=font)
        pw, ph = int(tw + 90 * s), int(86 * s)
        pill = _pill(pw, ph, "ghost", 0.0)
        top = cy - diameter / 2 - ph - 34 * s
        _paste(base, pill, cx - pw / 2, top)
        ImageDraw.Draw(base).text((cx, top + ph / 2), caption, font=font, fill="#ffffff", anchor="mm")


def _draw_capture(base, ctx, hits):
    w, h = base.size
    s = _scale(w, h)
    since = ctx.get("since", 1.0)
    flash = max(0.0, 1.0 - since / 0.35)
    if flash > 0:
        base.alpha_composite(Image.new("RGBA", base.size, (255, 255, 255, int(235 * flash))))
    text = ctx.get("text") or "SORRIA!"
    star = _icon("star", int(110 * s), theme.ACCENT3)
    size = int(190 * s)
    measure = ImageDraw.Draw(base)
    while size > 40 and measure.textlength(text, font=theme.pil_font(size, "black")) > w * 0.70:
        size -= 6          # textos longos ("Foto 3 de 4  OK") encolhem pra caber
    font = theme.pil_font(size, "black")
    _text(base, (w / 2, h / 2), text, font)
    tw = ImageDraw.Draw(base).textlength(text, font=font)
    _paste(base, star, w / 2 - tw / 2 - 150 * s, h / 2 - 55 * s)
    _paste(base, star, w / 2 + tw / 2 + 40 * s, h / 2 - 55 * s)


def _draw_recording(base, ctx, hits):
    w, h = base.size
    s = _scale(w, h)
    total = max(0.1, ctx.get("total", 8.0))
    remaining = max(0.0, ctx.get("remaining", 0.0))
    t = ctx.get("t", 0.0)
    label = f"{ctx.get('label') or 'GIRANDO'}  {int(math.ceil(remaining)):02d}s"
    font = theme.pil_font(int(46 * s), "bold")
    d = ImageDraw.Draw(base)
    tw = d.textlength(label, font=font)
    ph = int(92 * s)
    pw = int(tw + 150 * s)
    top = 40 * s
    _paste(base, theme.rounded_image(pw, ph, ph // 2, theme.BG_CARD, theme.BORDER, 2), w / 2 - pw / 2, top)
    if int(t * 2) % 2 == 0:   # ponto REC piscando
        r = 15 * s
        dx, dy = w / 2 - pw / 2 + 52 * s, top + ph / 2
        d.ellipse([dx - r, dy - r, dx + r, dy + r], fill=theme.DANGER)
    d.text((w / 2 + 28 * s, top + ph / 2), label, font=font, fill="#ffffff", anchor="mm")
    # barra de tempo na base
    scrim = _scrim(w, h, 0.22, 190)
    _paste(base, scrim, 0, h - scrim.height)
    bar_w, bar_h = int(w * 0.62), max(10, int(22 * s))
    bx, by = w / 2 - bar_w / 2, h - 70 * s
    _paste(base, theme.rounded_image(bar_w, bar_h, bar_h // 2, theme.BG_CARD, theme.BORDER, 1), bx, by)
    fill_w = int(bar_w * (1 - remaining / total))
    if fill_w > bar_h:
        _paste(base, theme.rounded_image(fill_w, bar_h, bar_h // 2, theme.GRADIENT), bx, by)


def warm(w, h):
    """Pré-calcula as peças pesadas (anéis da contagem) pro tamanho da tela,
    pra o primeiro 3-2-1 não engasgar. Pode rodar em thread."""
    for fraction in (0.46, 0.24):
        for step in range(25):
            _ring(int(min(w, h) * fraction), 24, step)


_DRAWERS = {IDLE: _draw_idle, COUNTDOWN: _draw_countdown, CAPTURING: _draw_capture, RECORDING: _draw_recording}


def compose(base_rgb, state, ctx):
    """base_rgb: PIL RGB do preview já no tamanho da tela. Devolve
    (PIL RGBA com a interface por cima, [(chave, (x1,y1,x2,y2)), ...])."""
    base = base_rgb.convert("RGBA")
    hits = []
    drawer = _DRAWERS.get(state)
    if drawer:
        drawer(base, ctx, hits)
    return base, hits


def hit_test(hits, x, y):
    for key, (x1, y1, x2, y2) in hits:
        if x1 <= x <= x2 and y1 <= y <= y2:
            return key
    return None
