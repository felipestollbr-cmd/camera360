"""
GIF animado (fotos em sequência) e boomerang (vídeo curto que vai e volta),
os dois modos extras da FotoCabine.
"""
import os
import subprocess
import tempfile

from PIL import Image

from ffmpeg_utils import find_ffmpeg

GIF_MAX_SIDE = 800       # GIF pesa muito: 800 px é nítido no celular e cabe no WhatsApp
VIDEO_MAX_SIDE = 1080


class AnimationError(Exception):
    pass


def _even(value):
    return max(2, int(value) // 2 * 2)


def make_gif(photos, path, frame_ms=500, watermark=None):
    """Monta o GIF em loop infinito com as fotos (todas no tamanho da primeira).
    `watermark` (opcional) é aplicada em cada quadro."""
    if len(photos) < 2:
        raise AnimationError("O GIF precisa de pelo menos 2 fotos.")
    first = photos[0].convert("RGB")
    scale = min(1.0, GIF_MAX_SIDE / max(first.size))
    size = (max(1, round(first.width * scale)), max(1, round(first.height * scale)))
    frames = []
    for photo in photos:
        frame = photo.convert("RGB").resize(size, Image.LANCZOS)
        if watermark:
            frame = watermark(frame)
        # paleta adaptativa por quadro: cores bem melhores que a paleta web padrão
        frames.append(frame.quantize(colors=255, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.FLOYDSTEINBERG))
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    frames[0].save(path, save_all=True, append_images=frames[1:], duration=int(frame_ms), loop=0,
                   optimize=False, disposal=1)
    return path


def _ffmpeg(args):
    ffmpeg = find_ffmpeg()
    if not ffmpeg:
        raise AnimationError("ffmpeg não encontrado")
    result = subprocess.run([ffmpeg, "-y", "-loglevel", "error"] + args, capture_output=True)
    if result.returncode != 0:
        raise AnimationError(result.stderr.decode(errors="replace")[-500:])


def make_boomerang(raw_path, path, seconds=2.0, speed=1.6, loops=3):
    """Pega os primeiros `seconds` do vídeo, toca pra frente e de trás pra
    frente, mais rápido (`speed`), e repete `loops` vezes. Sem áudio."""
    work = tempfile.mkdtemp(prefix="festabooth_boomerang_")
    cycle = os.path.join(work, "ciclo.mp4")
    try:
        scale = (f"scale='if(gt(iw,ih),min({VIDEO_MAX_SIDE},iw),-2)':'if(gt(iw,ih),-2,min({VIDEO_MAX_SIDE},ih))',"
                 "scale=trunc(iw/2)*2:trunc(ih/2)*2")
        graph = (f"[0:v]trim=duration={seconds:.2f},setpts=(PTS-STARTPTS)/{speed:.2f},{scale},split[f][b];"
                 "[b]reverse[r];[f][r]concat=n=2:v=1:a=0,format=yuv420p[v]")
        _ffmpeg(["-i", raw_path, "-filter_complex", graph, "-map", "[v]", "-an",
                 "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", cycle])
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        _ffmpeg(["-stream_loop", str(max(0, loops - 1)), "-i", cycle, "-c", "copy", "-movflags", "+faststart", path])
        return path
    finally:
        if os.path.exists(cycle):
            os.remove(cycle)
        os.rmdir(work)
