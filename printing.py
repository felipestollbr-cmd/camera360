"""
Impressão direta no Windows, sem janela de diálogo: manda a imagem pro driver
da impressora escolhida (impressoras de foto como DNP/Mitsubishi/Canon Selphy
ou qualquer outra), ajustada à área imprimível da folha configurada no driver.

Usa só a API do Windows (GDI/winspool via ctypes) e o Pillow (ImageWin).
"""
import ctypes
import subprocess
from ctypes import wintypes

from PIL import Image, ImageWin

HORZRES, VERTRES = 8, 10
PHYSICALWIDTH, PHYSICALHEIGHT = 110, 111
PHYSICALOFFSETX, PHYSICALOFFSETY = 112, 113


class PrintError(Exception):
    pass


class DOCINFOW(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_int), ("lpszDocName", wintypes.LPCWSTR),
                ("lpszOutput", wintypes.LPCWSTR), ("lpszDatatype", wintypes.LPCWSTR),
                ("fwType", wintypes.DWORD)]


def _winspool():
    return ctypes.WinDLL("winspool.drv")


def default_printer():
    size = wintypes.DWORD(0)
    _winspool().GetDefaultPrinterW(None, ctypes.byref(size))
    if not size.value:
        return ""
    buffer = ctypes.create_unicode_buffer(size.value)
    if not _winspool().GetDefaultPrinterW(buffer, ctypes.byref(size)):
        return ""
    return buffer.value


def list_printers():
    """Nomes das impressoras instaladas (a padrão primeiro)."""
    try:
        result = subprocess.run(
            ["powershell", "-NoProfile", "-NonInteractive", "-Command",
             "Get-Printer | Select-Object -ExpandProperty Name"],
            capture_output=True, text=True, timeout=20, stdin=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        names = [line.strip() for line in result.stdout.splitlines() if line.strip()]
    except Exception:
        names = []
    default = default_printer()
    if default:
        names = [default] + [n for n in names if n != default]
    return names


def _fit(image, page_w, page_h, mode):
    """Gira pra mesma orientação da folha e calcula onde desenhar: "fill"
    preenche cortando a sobra (sem bordas, típico de impressora de foto); "fit"
    cabe inteiro. A ampliação fica por conta do Windows (StretchDIBits), que é
    bem mais rápido que redimensionar em Python na resolução da impressora."""
    if (image.width > image.height) != (page_w > page_h) and image.width != image.height:
        image = image.rotate(90, expand=True)
    if mode == "fill":
        target = page_w / page_h
        if image.width / image.height > target:            # sobra dos lados
            new_w = round(image.height * target)
            left = (image.width - new_w) // 2
            image = image.crop((left, 0, left + new_w, image.height))
        else:                                               # sobra em cima/embaixo
            new_h = round(image.width / target)
            top = (image.height - new_h) // 2
            image = image.crop((0, top, image.width, top + new_h))
        return image, (0, 0, page_w, page_h)
    scale = min(page_w / image.width, page_h / image.height)
    w, h = round(image.width * scale), round(image.height * scale)
    x, y = (page_w - w) // 2, (page_h - h) // 2
    return image, (x, y, x + w, y + h)


def print_images(images, printer=None, copies=1, mode="fill", document="FestaBooth", output_file=None):
    """Imprime uma lista de imagens PIL (uma por página), `copies` vezes.
    `output_file` só serve pra impressoras que gravam em arquivo (testes com
    "Microsoft Print to PDF")."""
    printer = printer or default_printer()
    if not printer:
        raise PrintError("Nenhuma impressora configurada no Windows.")
    gdi32 = ctypes.WinDLL("gdi32")
    gdi32.CreateDCW.restype = wintypes.HDC
    gdi32.CreateDCW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.c_void_p]
    gdi32.StartDocW.argtypes = [wintypes.HDC, ctypes.POINTER(DOCINFOW)]
    for name in ("StartPage", "EndPage", "EndDoc", "AbortDoc", "DeleteDC"):
        getattr(gdi32, name).argtypes = [wintypes.HDC]
    gdi32.SetStretchBltMode.argtypes = [wintypes.HDC, ctypes.c_int]
    gdi32.GetDeviceCaps.argtypes = [wintypes.HDC, ctypes.c_int]

    hdc = gdi32.CreateDCW("WINSPOOL", printer, None, None)
    if not hdc:
        raise PrintError(f"Não foi possível abrir a impressora '{printer}'.")
    try:
        page_w, page_h = gdi32.GetDeviceCaps(hdc, HORZRES), gdi32.GetDeviceCaps(hdc, VERTRES)
        if page_w <= 0 or page_h <= 0:
            raise PrintError("A impressora não informou o tamanho do papel.")
        info = DOCINFOW(ctypes.sizeof(DOCINFOW), document, output_file, None, 0)
        if gdi32.StartDocW(hdc, ctypes.byref(info)) <= 0:
            raise PrintError(f"A impressora '{printer}' recusou o trabalho de impressão.")
        try:
            for _copy in range(max(1, int(copies))):
                for image in images:
                    fitted, rect = _fit(image.convert("RGB"), page_w, page_h, mode)
                    if gdi32.StartPage(hdc) <= 0:
                        raise PrintError("Falha ao iniciar a página.")
                    gdi32.SetStretchBltMode(hdc, 4)    # HALFTONE: ampliação suave
                    ImageWin.Dib(fitted).draw(hdc, rect, (0, 0, fitted.width, fitted.height))
                    if gdi32.EndPage(hdc) <= 0:
                        raise PrintError("Falha ao terminar a página.")
        except Exception:
            gdi32.AbortDoc(hdc)
            raise
        gdi32.EndDoc(hdc)
    finally:
        gdi32.DeleteDC(hdc)
    return printer
