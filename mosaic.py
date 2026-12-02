"""
PixelBloco: transforma uma foto num mosaico de peças 1x1 de blocos de montar.

  - paleta de peças editável pelo operador, com estoque opcional por cor
    (`mosaic_palette.json`); a conversão só usa cores ligadas e respeita o estoque
  - recorte quadrado (aproximando no rosto, quando encontra um), realce de
    contraste e conversão por distância de cor perceptual (Lab), com
    pontilhado (Floyd-Steinberg) opcional
  - prévia desenhada com "pinos" e guia de montagem em PDF (capa com lista de
    cores e quantidades, mapa das seções e uma página por seção de 16x16)

Não depende do Tkinter - dá pra testar sozinho.
"""
import datetime
import json
import os
from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageDraw

import product
import theme

PALETTE_PATH = "mosaic_palette.json"
SIZES = (32, 48, 64, 96)        # lado do mosaico em peças (múltiplos de 16)
SECTION = 16                    # lado de cada seção do guia
STUD_CM = 0.8                   # largura de uma peça 1x1

# Cores comuns de peças 1x1 (valores aproximados; o operador ajusta/desliga).
DEFAULT_PALETTE = [
    ("preto", "Preto", "#161616"),
    ("branco", "Branco", "#f4f4f4"),
    ("cinza-claro", "Cinza claro", "#a0a5a9"),
    ("cinza-escuro", "Cinza escuro", "#646767"),
    ("vermelho", "Vermelho", "#c91a09"),
    ("vermelho-escuro", "Vermelho escuro", "#720e0f"),
    ("azul", "Azul", "#0055bf"),
    ("azul-escuro", "Azul escuro", "#0a3463"),
    ("azul-claro", "Azul claro", "#5a93db"),
    ("amarelo", "Amarelo", "#f2cd37"),
    ("laranja", "Laranja", "#fe8a18"),
    ("verde", "Verde", "#237841"),
    ("verde-escuro", "Verde escuro", "#184632"),
    ("verde-limao", "Verde-limão", "#bbe90b"),
    ("marrom", "Marrom", "#582a12"),
    ("marrom-escuro", "Marrom escuro", "#352100"),
    ("bege", "Bege", "#e4cd9e"),
    ("bege-escuro", "Bege escuro", "#958a73"),
    ("pele-clara", "Pele clara", "#f6d7b3"),
    ("pele-media", "Pele média", "#d09168"),
    ("pele-escura", "Pele escura", "#aa7d55"),
    ("rosa", "Rosa", "#fc97ac"),
    ("rosa-escuro", "Rosa escuro", "#c870a0"),
    ("lilas", "Lilás", "#a06eb9"),
]

PRESETS = {
    "Colorido (todas)": [key for key, _n, _h in DEFAULT_PALETTE],
    "Retrato em cinza": ["preto", "cinza-escuro", "cinza-claro", "branco"],
    "Sépia": ["preto", "marrom-escuro", "marrom", "pele-escura", "bege-escuro", "bege", "branco"],
}


class MosaicError(Exception):
    pass


# --- paleta e estoque -------------------------------------------------------

def default_palette():
    return [{"id": key, "name": name, "hex": color, "enabled": True, "stock": None}
            for key, name, color in DEFAULT_PALETTE]


def load_palette(path=PALETTE_PATH):
    """Paleta salva (mesclada com a padrão, pra cores novas aparecerem)."""
    palette = default_palette()
    if not os.path.isfile(path):
        return palette
    try:
        with open(path, "r", encoding="utf-8") as f:
            saved = {item["id"]: item for item in json.load(f)}
    except Exception as e:
        print(f"Aviso: paleta do mosaico ilegível ({e}) - usando a padrão")
        return palette
    for item in palette:
        stored = saved.pop(item["id"], None)
        if stored:
            item.update({k: stored[k] for k in ("name", "hex", "enabled", "stock") if k in stored})
    palette.extend(saved.values())          # cores criadas pelo operador
    return palette


def save_palette(palette, path=PALETTE_PATH):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(palette, f, ensure_ascii=False, indent=2)


def usable_colors(palette):
    return [c for c in palette if c.get("enabled") and (c.get("stock") is None or c["stock"] > 0)]


def check_stock(size, palette):
    """Garante que dá pra montar um mosaico `size` x `size` com a paleta."""
    colors = usable_colors(palette)
    if len(colors) < 2:
        raise MosaicError("Ligue pelo menos 2 cores com estoque na paleta do mosaico.")
    total = size * size
    available = sum(total if c.get("stock") is None else min(c["stock"], total) for c in colors)
    if available < total:
        raise MosaicError(f"Estoque insuficiente: o mosaico {size}x{size} precisa de {total} peças "
                          f"e há {available} disponíveis.")
    return colors


def deduct_stock(palette, counts):
    """Baixa do estoque as peças usadas ({id: quantidade}); cores sem controle
    de estoque (None) não mudam."""
    for color in palette:
        if color.get("stock") is not None and color["id"] in counts:
            color["stock"] = max(0, color["stock"] - counts[color["id"]])
    return palette


# --- recorte e preparo da foto ------------------------------------------------

def _find_face(rgb):
    # detector de rosto do OpenCV (licença Apache 2.0), levado em assets/ porque o OpenCV
    # do MSYS2 não expõe cv2.data
    cascade_path = product.resource_path("assets", "haarcascade_frontalface_default.xml")
    if not os.path.isfile(cascade_path):
        return None
    detector = cv2.CascadeClassifier(cascade_path)
    scale = 640.0 / max(rgb.shape[:2])
    small = cv2.resize(rgb, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA) if scale < 1 else rgb
    scale = min(scale, 1.0)
    gray = cv2.equalizeHist(cv2.cvtColor(small, cv2.COLOR_RGB2GRAY))
    faces = detector.detectMultiScale(gray, scaleFactor=1.15, minNeighbors=5, minSize=(60, 60))
    if len(faces) == 0:
        return None
    x, y, w, h = max(faces, key=lambda f: f[2] * f[3])
    return x / scale, y / scale, w / scale, h / scale


def crop_square(image, face_zoom=True, fraction=0.92):
    """Recorte quadrado da foto. Com `face_zoom` e um rosto detectado, enquadra o
    rosto (com ombros); senão usa o quadrado central (o mesmo do guia na tela)."""
    rgb = np.asarray(image.convert("RGB"))
    h, w = rgb.shape[:2]
    side = int(min(w, h) * fraction)
    cx, cy = w / 2.0, h / 2.0
    if face_zoom:
        face = _find_face(rgb)
        if face:
            fx, fy, fw, fh = face
            side = int(min(min(w, h), max(fw, fh) * 1.9))
            cx, cy = fx + fw / 2.0, fy + fh / 2.0 + fh * 0.12
    x0 = int(min(max(0, cx - side / 2.0), w - side))
    y0 = int(min(max(0, cy - side / 2.0), h - side))
    return image.convert("RGB").crop((x0, y0, x0 + side, y0 + side))


def _prepare(square, size):
    """Realça contraste local e cor e reduz pro tamanho do mosaico."""
    big = np.asarray(square.resize((size * 6, size * 6), Image.LANCZOS))
    lab = cv2.cvtColor(big, cv2.COLOR_RGB2LAB)
    clahe = cv2.createCLAHE(clipLimit=1.6, tileGridSize=(6, 6))
    lab[..., 0] = clahe.apply(lab[..., 0])
    boosted = cv2.cvtColor(lab, cv2.COLOR_LAB2RGB)
    hsv = cv2.cvtColor(boosted, cv2.COLOR_RGB2HSV).astype(np.float32)
    hsv[..., 1] = np.clip(hsv[..., 1] * 1.08, 0, 255)
    boosted = cv2.cvtColor(hsv.astype(np.uint8), cv2.COLOR_HSV2RGB)
    blur = cv2.GaussianBlur(boosted, (0, 0), 3)
    sharp = cv2.addWeighted(boosted, 1.45, blur, -0.45, 0)
    return cv2.resize(sharp, (size, size), interpolation=cv2.INTER_AREA)


def _to_lab(rgb_array):
    arr = rgb_array.astype(np.float32).reshape(-1, 1, 3) / 255.0
    return cv2.cvtColor(arr, cv2.COLOR_RGB2LAB).reshape(-1, 3)


# --- conversão -------------------------------------------------------------------

def _assign_with_stock(distances, stock):
    """Cada ponto recebe a melhor cor ainda disponível; quem mais "perde" se
    ficar sem a primeira opção escolhe antes."""
    ranked = np.argsort(distances, axis=1)
    if distances.shape[1] > 1:
        best = np.take_along_axis(distances, ranked[:, :2], axis=1)
        order = np.argsort(-(best[:, 1] - best[:, 0]))
    else:
        order = np.arange(len(distances))
    remaining = stock.copy()
    result = np.full(len(distances), -1, dtype=np.int32)
    for pixel in order:
        for color in ranked[pixel]:
            if remaining[color] > 0:
                result[pixel] = color
                remaining[color] -= 1
                break
    return result


def _dither(pixels_lab, palette_lab, stock, size, strength=0.75):
    """Floyd-Steinberg (em Lab, serpentina) respeitando o estoque."""
    work = pixels_lab.reshape(size, size, 3).astype(np.float32).copy()
    remaining = stock.copy()
    result = np.zeros((size, size), dtype=np.int32)
    for y in range(size):
        forward = y % 2 == 0
        for x in (range(size) if forward else range(size - 1, -1, -1)):
            old = work[y, x]
            dist = np.sum((palette_lab - old) ** 2, axis=1)
            dist[remaining <= 0] = np.inf
            choice = int(np.argmin(dist))
            remaining[choice] -= 1
            result[y, x] = choice
            error = np.clip(old - palette_lab[choice], -30, 30) * strength
            step = 1 if forward else -1
            for dx, dy, weight in ((step, 0, 7 / 16), (-step, 1, 3 / 16), (0, 1, 5 / 16), (step, 1, 1 / 16)):
                nx, ny = x + dx, y + dy
                if 0 <= nx < size and 0 <= ny < size:
                    work[ny, nx] += error * weight
    return result.reshape(-1)


@dataclass
class Mosaic:
    size: int
    grid: np.ndarray          # (size, size) de índices em `colors`
    colors: list              # cores usadas, na ordem da numeração do guia
    source: Image.Image       # recorte quadrado da foto

    @property
    def counts(self):
        """{id da cor: quantidade de peças}."""
        values, totals = np.unique(self.grid, return_counts=True)
        return {self.colors[v]["id"]: int(t) for v, t in zip(values, totals)}

    @property
    def total(self):
        return self.size * self.size

    @property
    def side_cm(self):
        return self.size * STUD_CM


def convert(image, size=48, palette=None, dithering=False, face_zoom=True):
    """Converte uma imagem PIL num `Mosaic` usando a paleta (só cores ligadas e
    com estoque)."""
    if size not in SIZES:
        raise MosaicError(f"Tamanho de mosaico inválido: {size}")
    colors = check_stock(size, palette or default_palette())
    total = size * size
    stock = np.array([total if c.get("stock") is None else min(c["stock"], total) for c in colors], dtype=np.int64)
    square = crop_square(image, face_zoom=face_zoom)
    pixels = _to_lab(_prepare(square, size))
    palette_rgb = np.array([theme.hex_to_rgb(c["hex"]) for c in colors], dtype=np.uint8)
    palette_lab = _to_lab(palette_rgb)
    if dithering:
        flat = _dither(pixels, palette_lab, stock, size)
    else:
        distances = np.sum((pixels[:, None, :] - palette_lab[None, :, :]) ** 2, axis=2)
        flat = np.argmin(distances, axis=1)
        if np.any(np.bincount(flat, minlength=len(colors)) > stock):
            flat = _assign_with_stock(distances, stock)
    # numera só as cores usadas, na ordem da paleta
    used = np.unique(flat)
    remap = np.zeros(len(colors), dtype=np.int32)
    remap[used] = np.arange(len(used))
    return Mosaic(size=size, grid=remap[flat].reshape(size, size),
                  colors=[colors[i] for i in used], source=square)


# --- prévia com pinos --------------------------------------------------------------

def _tile(color_hex, cell):
    """Uma peça 1x1 vista de cima (quadrado + pino com luz e sombra)."""
    ss = 4
    big = cell * ss
    img = Image.new("RGB", (big, big), color_hex)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, big - 1, big - 1], outline=theme.darken(color_hex, 0.28), width=max(1, ss))
    pad = big * 0.17
    d.ellipse([pad + ss * 1.5, pad + ss * 2.2, big - pad + ss * 1.5, big - pad + ss * 2.2],
              fill=theme.darken(color_hex, 0.30))
    d.ellipse([pad, pad, big - pad, big - pad], fill=theme.lighten(color_hex, 0.07),
              outline=theme.lighten(color_hex, 0.28), width=max(1, ss))
    return img.resize((cell, cell), Image.LANCZOS)


def render_preview(mosaic, pixels=960):
    cell = max(4, pixels // mosaic.size)
    img = Image.new("RGB", (cell * mosaic.size, cell * mosaic.size), "#000000")
    tiles = [_tile(c["hex"], cell) for c in mosaic.colors]
    for y in range(mosaic.size):
        for x in range(mosaic.size):
            img.paste(tiles[mosaic.grid[y, x]], (x * cell, y * cell))
    return img


# --- guia de montagem em PDF ---------------------------------------------------------

PAGE_W, PAGE_H, DPI = 1654, 2339, 200          # A4 a 200 dpi
MARGIN = 100
INK, MUTED, LINE = "#1a1330", "#6b6882", "#c9c6d8"


def _page(title, subtitle, accent):
    page = Image.new("RGB", (PAGE_W, PAGE_H), "white")
    d = ImageDraw.Draw(page)
    d.rectangle([0, 0, PAGE_W, 22], fill=accent)
    d.text((MARGIN, 70), title, font=theme.pil_font(62, "black"), fill=INK)
    d.text((MARGIN, 158), subtitle, font=theme.pil_font(30, "normal"), fill=MUTED)
    return page, d


def _text_on(color_hex):
    return "#ffffff" if theme.luminance(color_hex) < 0.5 else "#111111"


def _legend(d, mosaic, counts, x, y, width, columns=3, row_h=66):
    """Lista "número - cor - quantidade"; counts = {índice: quantidade}."""
    items = sorted(counts.items())
    col_w = width // columns
    rows = (len(items) + columns - 1) // columns
    for i, (index, amount) in enumerate(items):
        col, row = i // max(1, rows), i % max(1, rows)
        px, py = x + col * col_w, y + row * row_h
        color = mosaic.colors[index]
        d.ellipse([px, py, px + 52, py + 52], fill=color["hex"], outline="#333333", width=2)
        d.text((px + 26, py + 26), str(index + 1), font=theme.pil_font(24, "bold"),
               fill=_text_on(color["hex"]), anchor="mm")
        d.text((px + 68, py + 26), f"{color['name']}", font=theme.pil_font(25, "semibold"), fill=INK, anchor="lm")
        d.text((px + col_w - 40, py + 26), f"{amount}", font=theme.pil_font(27, "bold"), fill=INK, anchor="rm")
    return y + rows * row_h


def _section_name(row, col):
    return f"{chr(ord('A') + row)}{col + 1}"


def build_guide(mosaic, path, title="PixelBloco", event_name="", accent=None, watermark=None, pages_out=None):
    """Gera o PDF do guia de montagem e devolve o caminho."""
    accent = accent or theme.ACCENT
    sections = mosaic.size // SECTION
    total_pages = 2 + sections * sections
    stamp = datetime.datetime.now().strftime("%d/%m/%Y %H:%M")
    preview = render_preview(mosaic, 1200)
    all_counts = {i: int(np.sum(mosaic.grid == i)) for i in range(len(mosaic.colors))}
    pages = []

    # 1) capa: mosaico pronto, foto e lista de peças
    subtitle = " · ".join(filter(None, [event_name, stamp]))
    page, d = _page(f"{title} · Guia de montagem", subtitle, accent)
    art = preview.resize((1000, 1000), Image.LANCZOS)
    page.paste(art, (MARGIN, 230))
    photo = mosaic.source.resize((390, 390), Image.LANCZOS)
    side_x = MARGIN + 1000 + 50
    page.paste(photo, (side_x, 230))
    d.text((side_x, 635), "Foto original", font=theme.pil_font(24), fill=MUTED)
    facts = [("Tamanho", f"{mosaic.size} x {mosaic.size}"), ("Peças 1x1", f"{mosaic.total}"),
             ("Medida", f"{mosaic.side_cm:.0f} x {mosaic.side_cm:.0f} cm"), ("Cores", f"{len(mosaic.colors)}"),
             ("Seções", f"{sections * sections} de {SECTION}x{SECTION}")]
    fy = 720
    for label, value in facts:
        d.text((side_x, fy), label, font=theme.pil_font(24), fill=MUTED)
        d.text((side_x, fy + 30), value, font=theme.pil_font(36, "bold"), fill=INK)
        fy += 100
    d.text((MARGIN, 1280), "Peças por cor", font=theme.pil_font(38, "bold"), fill=INK)
    _legend(d, mosaic, all_counts, MARGIN, 1350, PAGE_W - 2 * MARGIN, columns=3,
            row_h=min(80, 860 // max(1, (len(all_counts) + 2) // 3)))
    pages.append(page)

    # 2) mapa das seções
    page, d = _page("Mapa das seções", "Monte uma seção de cada vez, na ordem A1, A2, A3...", accent)
    map_px = PAGE_W - 2 * MARGIN
    page.paste(preview.resize((map_px, map_px), Image.LANCZOS), (MARGIN, 260))
    cell = map_px / sections
    for row in range(sections):
        for col in range(sections):
            x0, y0 = MARGIN + col * cell, 260 + row * cell
            d.rectangle([x0, y0, x0 + cell, y0 + cell], outline="white", width=7)
            d.rounded_rectangle([x0 + cell / 2 - 62, y0 + cell / 2 - 40, x0 + cell / 2 + 62, y0 + cell / 2 + 40],
                                radius=40, fill=INK)
            d.text((x0 + cell / 2, y0 + cell / 2), _section_name(row, col), font=theme.pil_font(40, "bold"),
                   fill="white", anchor="mm")
    pages.append(page)

    # 3) uma página por seção
    page_number = 3
    grid_px = PAGE_W - 2 * MARGIN - 60
    cell = grid_px // SECTION
    grid_px = cell * SECTION
    number_font = theme.pil_font(int(cell * 0.40), "bold")
    for row in range(sections):
        for col in range(sections):
            name = _section_name(row, col)
            page, d = _page(f"Seção {name}", f"Linha {row + 1}, coluna {col + 1}  ·  página {page_number} de {total_pages}",
                            accent)
            # mini mapa
            mini = 150
            mx, my = PAGE_W - MARGIN - mini, 55
            page.paste(preview.resize((mini, mini), Image.LANCZOS), (mx, my))
            m = mini / sections
            d.rectangle([mx + col * m, my + row * m, mx + (col + 1) * m, my + (row + 1) * m],
                        outline="#ff0040", width=6)
            gx, gy = MARGIN + 60, 290
            block = mosaic.grid[row * SECTION:(row + 1) * SECTION, col * SECTION:(col + 1) * SECTION]
            for y in range(SECTION):
                d.text((gx - 24, gy + y * cell + cell / 2), str(y + 1), font=theme.pil_font(24), fill=MUTED,
                       anchor="mm")
                d.text((gx + y * cell + cell / 2, gy - 24), str(y + 1), font=theme.pil_font(24), fill=MUTED,
                       anchor="mm")
                for x in range(SECTION):
                    index = int(block[y, x])
                    color = mosaic.colors[index]["hex"]
                    x0, y0 = gx + x * cell, gy + y * cell
                    d.rectangle([x0, y0, x0 + cell, y0 + cell], outline=LINE, width=1)
                    d.ellipse([x0 + 5, y0 + 5, x0 + cell - 5, y0 + cell - 5], fill=color, outline="#444444")
                    d.text((x0 + cell / 2, y0 + cell / 2), str(index + 1), font=number_font,
                           fill=_text_on(color), anchor="mm")
            for k in range(0, SECTION + 1, 4):      # linhas-guia a cada 4 peças
                d.line([gx + k * cell, gy, gx + k * cell, gy + grid_px], fill=INK, width=3)
                d.line([gx, gy + k * cell, gx + grid_px, gy + k * cell], fill=INK, width=3)
            counts = {int(i): int(np.sum(block == i)) for i in np.unique(block)}
            top = gy + grid_px + 40
            d.text((MARGIN, top), "Peças desta seção", font=theme.pil_font(32, "bold"), fill=INK)
            available = PAGE_H - top - 130
            _legend(d, mosaic, counts, MARGIN, top + 60, PAGE_W - 2 * MARGIN, columns=3,
                    row_h=min(66, available // max(1, (len(counts) + 2) // 3)))
            pages.append(page)
            page_number += 1

    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    if watermark:                        # versão de teste: marca d'água em todas as páginas
        pages = [watermark(page) for page in pages]
    pages[0].save(path, "PDF", save_all=True, append_images=pages[1:], resolution=DPI)
    if pages_out is not None:            # pra imprimir sem precisar ler o PDF de volta
        pages_out.extend(pages)
    return path
