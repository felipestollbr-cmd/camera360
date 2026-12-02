"""
Versão de teste: sem licença, o operador pode usar o programa inteiro, mas
tudo o que sai (tirinha, vídeo 360°, mosaico e guia em PDF) leva marca d'água.
Ao ativar uma licença, a marca d'água deixa de ser aplicada.
"""
import functools
import os
import subprocess
import tempfile

from PIL import Image, ImageDraw

import product
import theme
from ffmpeg_utils import find_ffmpeg


def label():
    return f"VERSÃO DE TESTE · {product.current()['name']}"


@functools.lru_cache(maxsize=8)
def overlay(width, height):
    """Camada RGBA do tamanho da mídia: texto repetido na diagonal e faixa no rodapé."""
    width, height = int(width), int(height)
    text = label()
    size = max(14, int(min(width, height) * 0.045))
    font = theme.pil_font(size, "black")
    probe = ImageDraw.Draw(Image.new("L", (1, 1)))
    text_w = int(probe.textlength(text, font=font)) + size * 3

    # faixa diagonal grande, depois girada e recortada no centro
    side = int((width ** 2 + height ** 2) ** 0.5) + text_w
    tile = Image.new("RGBA", (side, side), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    step_y = size * 4
    for row, y in enumerate(range(0, side, step_y)):
        offset = (row % 2) * text_w // 2
        for x in range(-text_w + offset, side, text_w):
            draw.text((x + 2, y + 2), text, font=font, fill=(0, 0, 0, 70))
            draw.text((x, y), text, font=font, fill=(255, 255, 255, 105))
    tile = tile.rotate(28, resample=Image.BICUBIC)
    left, top = (side - width) // 2, (side - height) // 2
    layer = tile.crop((left, top, left + width, top + height))

    band_h = max(24, int(height * 0.07))
    band = Image.new("RGBA", (width, band_h), (20, 12, 40, 200))
    band_draw = ImageDraw.Draw(band)
    # a frase completa se couber; senão só o selo, com a fonte reduzida até caber
    band_text, band_size = f"{text} · compre a licença para remover", int(band_h * 0.46)
    while band_draw.textlength(band_text, font=theme.pil_font(band_size, "bold")) > width * 0.94:
        if " · compre" in band_text:
            band_text = text
        elif band_size > 8:
            band_size -= 1
        else:
            break
    band_draw.text((width / 2, band_h / 2), band_text, font=theme.pil_font(band_size, "bold"),
                   fill=(255, 255, 255, 255), anchor="mm")
    layer.alpha_composite(band, (0, height - band_h))
    return layer


def watermark_image(image):
    """Cópia RGB da imagem com a marca d'água."""
    base = image.convert("RGBA")
    base.alpha_composite(overlay(*base.size))
    return base.convert("RGB")


def watermark_video(path):
    """Aplica a marca d'água no vídeo (no mesmo arquivo). Mantém o áudio."""
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise RuntimeError("ffmpeg não encontrado para aplicar a marca d'água")
    from video_processor import probe_dimensions
    width, height = probe_dimensions(path)
    work = tempfile.mkdtemp(prefix="festabooth_teste_")
    png = os.path.join(work, "marca.png")
    out = os.path.join(work, "saida" + os.path.splitext(path)[1])
    try:
        overlay(width, height).save(png)
        result = subprocess.run([
            ffmpeg, "-y", "-loglevel", "error", "-i", path, "-i", png,
            "-filter_complex", "[0:v][1:v]overlay=0:0,format=yuv420p[v]",
            "-map", "[v]", "-map", "0:a?", "-c:v", "libx264", "-preset", "veryfast", "-crf", "20",
            "-c:a", "copy", "-movflags", "+faststart", out,
        ], capture_output=True)
        if result.returncode != 0:
            raise RuntimeError(result.stderr.decode(errors="replace")[-400:])
        os.replace(out, path)
        return path
    finally:
        for name in (png, out):
            if os.path.exists(name):
                os.remove(name)
        os.rmdir(work)
