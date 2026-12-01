"""Recebe fotos da câmera por Wi-Fi e entrega numa pasta monitorada (ex.: Fotop).

Duas formas de a câmera mandar as fotos:

* FTP (recomendado): a câmera tem envio FTP embutido (Canon R5/R6/R3/R1,
  Nikon Z8/Z9/Z6III, Sony A1/A7 IV/A9/A7R V, Fuji X-H2 etc.). Este programa
  roda o servidor FTP; a câmera envia cada foto assim que é feita.
* PTP/IP (experimental): para câmeras sem FTP, o gphoto2 conecta na câmera
  pela rede e baixa cada arquivo novo assim que ela avisa.

Nos dois casos o arquivo chega primeiro numa pasta de preparo escondida e só é
movido (os.replace, atômico no mesmo disco) para a pasta monitorada quando está
completo. Assim o uploader da Fotop nunca pega uma foto pela metade.

* Pasta de entrada (Nikon Z6II e afins, sem FTP embutido): o Wireless
  Transmitter Utility da Nikon grava as fotos numa pasta; vigiamos essa pasta.

Uso:
    python wifi_transfer.py --dest D:\\Fotop\\Monitorada --raw-dest D:\\Fotos\\RAW
    python wifi_transfer.py --watch "%USERPROFILE%\\Pictures\\Wireless Transmitter Utility" --dest ...
    python wifi_transfer.py --ptpip 192.168.1.20 --dest ...
"""

from __future__ import annotations

import argparse
import logging
import os
import re
import shutil
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

log = logging.getLogger("wifi_transfer")

JPEG_EXTS = {".jpg", ".jpeg"}
RAW_EXTS = {".cr2", ".cr3", ".nef", ".nrw", ".arw", ".raf", ".orf", ".rw2",
            ".dng", ".iiq", ".srw", ".pef"}
STAGING_DIRNAME = ".recebendo"


@dataclass
class TransferStats:
    received: int = 0
    delivered: int = 0
    raw_kept: int = 0
    skipped: int = 0
    errors: int = 0
    last_file: str = ""


@dataclass
class PhotoSink:
    """Decide o destino de cada arquivo e o entrega de forma atômica.

    dest:      pasta monitorada pela Fotop (recebe só JPEG).
    raw_dest:  onde guardar os RAW (None = descarta RAW).
    prefix:    prefixo opcional no nome (ex.: "corrida-sp_").
    """

    dest: Path
    raw_dest: Path | None = None
    prefix: str = ""
    on_event: Callable[[str, Path], None] | None = None
    stats: TransferStats = field(default_factory=TransferStats)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def __post_init__(self):
        self.dest = Path(self.dest)
        self.dest.mkdir(parents=True, exist_ok=True)
        if self.raw_dest is not None:
            self.raw_dest = Path(self.raw_dest)
            self.raw_dest.mkdir(parents=True, exist_ok=True)

    def staging_dir(self) -> Path:
        """Pasta de preparo no mesmo disco da pasta final (o move fica atômico).

        Fica FORA da pasta monitorada, para o uploader não varrer arquivos
        incompletos mesmo que olhe subpastas."""
        d = self.dest.parent / f"{self.dest.name}{STAGING_DIRNAME}"
        d.mkdir(parents=True, exist_ok=True)
        return d

    def ingest(self, staged: Path, original_name: str | None = None) -> Path | None:
        """Move um arquivo completo da pasta de preparo para o destino certo."""
        staged = Path(staged)
        name = _safe_name(original_name or staged.name)
        ext = Path(name).suffix.lower()
        with self._lock:
            self.stats.received += 1
            if ext in JPEG_EXTS:
                target_dir, kind = self.dest, "foto"
            elif ext in RAW_EXTS and self.raw_dest is not None:
                target_dir, kind = self.raw_dest, "raw"
            else:
                staged.unlink(missing_ok=True)
                self.stats.skipped += 1
                self._emit("ignorado", Path(name))
                return None

            if kind == "foto" and not _jpeg_complete(staged):
                # Wi-Fi caiu no meio: o FTP às vezes entrega isso como "concluído".
                staged.unlink(missing_ok=True)
                self.stats.errors += 1
                self._emit("incompleto", Path(name))
                return None

            target = target_dir / f"{self.prefix}{name}"
            size = staged.stat().st_size
            if target.exists() and target.stat().st_size == size:
                # Câmeras reenviam a mesma foto ao reconectar: não duplica.
                staged.unlink(missing_ok=True)
                self.stats.skipped += 1
                self._emit("repetido", target)
                return target
            target = _unique(target)
            try:
                os.replace(staged, target)
            except OSError:
                # Discos diferentes: copia para um temporário no destino e troca.
                tmp = target.with_name(target.name + ".part")
                shutil.copy2(staged, tmp)
                os.replace(tmp, target)
                staged.unlink(missing_ok=True)

            if kind == "foto":
                self.stats.delivered += 1
            else:
                self.stats.raw_kept += 1
            self.stats.last_file = target.name
            self._emit(kind, target)
            return target

    def _emit(self, kind: str, path: Path):
        log.info("%s: %s", kind, path)
        if self.on_event:
            try:
                self.on_event(kind, path)
            except Exception:
                log.exception("callback on_event falhou")


def _safe_name(name: str) -> str:
    name = Path(name.replace("\\", "/")).name
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name) or "foto.jpg"


def _jpeg_complete(path: Path) -> bool:
    """JPEG completo começa com FFD8 e termina com o marcador FFD9 (EOI).

    Algumas câmeras deixam bytes de preenchimento depois do EOI, por isso
    procuramos o marcador no último 1 KB em vez de exigir que seja o fim exato.
    """
    try:
        size = path.stat().st_size
        with open(path, "rb") as fh:
            if fh.read(2) != b"\xff\xd8":
                return False
            fh.seek(max(0, size - 1024))
            return b"\xff\xd9" in fh.read()
    except OSError:
        return False


def _unique(path: Path) -> Path:
    if not path.exists():
        return path
    stem, ext = path.stem, path.suffix
    n = 2
    while True:
        cand = path.with_name(f"{stem}_{n}{ext}")
        if not cand.exists():
            return cand
        n += 1


# --------------------------------------------------------------------------- FTP

class FtpReceiver:
    """Servidor FTP que a câmera usa como destino de envio."""

    def __init__(self, sink: PhotoSink, user: str = "camera", password: str = "fotos",
                 port: int = 21, passive_ports: range = range(60000, 60100)):
        from pyftpdlib.authorizers import DummyAuthorizer
        from pyftpdlib.handlers import FTPHandler
        from pyftpdlib.servers import ThreadedFTPServer

        self.sink = sink
        staging = sink.staging_dir()
        # Limpa sobras de uma sessão interrompida.
        for leftover in staging.rglob("*"):
            if leftover.is_file():
                leftover.unlink(missing_ok=True)

        authorizer = DummyAuthorizer()
        # e=entrar, l=listar, r=ler, a=append, d=apagar, f=renomear, m=criar pasta, w=gravar
        authorizer.add_user(user, password, str(staging), perm="elradfmw")

        receiver = self

        class Handler(FTPHandler):
            def on_file_received(self, file):
                receiver._received(Path(file))

            def ftp_RNTO(self, path):
                # Algumas câmeras enviam com nome temporário e renomeiam no fim.
                result = super().ftp_RNTO(path)
                if Path(path).is_file():
                    receiver._received(Path(path))
                return result

            def on_incomplete_file_received(self, file):
                log.warning("envio interrompido, descartando %s", file)
                Path(file).unlink(missing_ok=True)
                receiver.sink.stats.errors += 1

            def on_connect(self):
                log.info("câmera conectada: %s", self.remote_ip)

            def on_disconnect(self):
                log.info("câmera desconectada: %s", self.remote_ip)
                receiver._clean_staging()

        Handler.authorizer = authorizer
        Handler.passive_ports = passive_ports
        Handler.banner = "Pronto para receber fotos."
        Handler.timeout = 600
        self.server = ThreadedFTPServer(("0.0.0.0", port), Handler)
        self.port = self.server.address[1]
        self._thread: threading.Thread | None = None

    def _clean_staging(self):
        """Ao desconectar, descarta o que sobrou (vídeos, temporários sem RNTO)."""
        for leftover in self.sink.staging_dir().rglob("*"):
            if leftover.is_file():
                log.info("ignorado: %s", leftover.name)
                leftover.unlink(missing_ok=True)
                self.sink.stats.skipped += 1

    def _received(self, path: Path):
        # Nome temporário (.tmp etc.): espera o RNTO com o nome final.
        if path.suffix.lower() not in JPEG_EXTS | RAW_EXTS:
            return
        # Câmeras criam subpastas (ex.: /DCIM/100CANON); achatamos tudo.
        self.sink.ingest(path)

    def start(self):
        self._thread = threading.Thread(target=self.server.serve_forever,
                                        kwargs={"handle_exit": False}, daemon=True)
        self._thread.start()
        log.info("FTP ouvindo na porta %s", self.port)

    def stop(self):
        self.server.close_all()


# ------------------------------------------------------------- pasta de entrada

class FolderWatcher:
    """Vigia uma pasta onde outro programa grava as fotos e repassa as completas.

    Caso da Nikon Z6II (e outras Nikon com Wi-Fi embutido sem FTP): a câmera
    usa "Conectar ao PC" + "Envio automático" e o Wireless Transmitter Utility
    da Nikon grava cada foto numa pasta. Nós vigiamos essa pasta e só movemos
    o arquivo quando o tamanho parou de mudar (o utilitário terminou de gravar).
    """

    def __init__(self, sink: PhotoSink, source: Path, settle_s: float = 1.5,
                 poll_s: float = 0.5):
        self.sink = sink
        self.source = Path(source)
        self.source.mkdir(parents=True, exist_ok=True)
        self.settle_s = settle_s
        self.poll_s = poll_s
        self._seen: dict[Path, tuple[int, int, float]] = {}  # tamanho, mtime, desde
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()
        log.info("vigiando %s", self.source)

    def stop(self):
        self._stop.set()

    def _run(self):
        while not self._stop.is_set():
            try:
                self.scan_once()
            except Exception:
                log.exception("falha ao varrer %s", self.source)
            self._stop.wait(self.poll_s)

    def scan_once(self, now: float | None = None):
        now = time.monotonic() if now is None else now
        present = set()
        for path in self.source.rglob("*"):
            if not path.is_file() or path.suffix.lower() not in JPEG_EXTS | RAW_EXTS:
                continue
            present.add(path)
            try:
                st = path.stat()
            except OSError:
                continue
            sig = (st.st_size, st.st_mtime_ns)
            prev = self._seen.get(path)
            if prev is None or prev[:2] != sig:
                self._seen[path] = (*sig, now)
                continue
            if now - prev[2] < self.settle_s:
                continue
            staged = self.sink.staging_dir() / f"{time.time_ns()}_{_safe_name(path.name)}"
            try:
                os.replace(path, staged)
            except OSError:
                # Ainda aberto pelo utilitário (Windows trava arquivo aberto).
                self._seen[path] = (*sig, now)
                continue
            self._seen.pop(path, None)
            self.sink.ingest(staged, original_name=path.name)
        for gone in set(self._seen) - present:
            self._seen.pop(gone, None)


# ------------------------------------------------------------------------ PTP/IP

class PtpIpReceiver:
    """Conecta na câmera por PTP/IP (gphoto2) e baixa cada foto nova.

    Experimental: Canon e Nikon pedem pareamento na primeira conexão (a câmera
    mostra o pedido; aceite na tela dela). Reconecta sozinho se a rede cair.
    """

    def __init__(self, sink: PhotoSink, host: str):
        self.sink = sink
        self.host = host
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.connected = False

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()

    def _open(self):
        import camera_controller  # noqa: F401  (registra DLLs/CAMLIBS do gphoto2)
        import gphoto2 as gp

        ctx = gp.Context()
        cam = gp.Camera()
        ports = gp.PortInfoList()
        ports.load()
        idx = ports.lookup_path(f"ptpip:{self.host}")
        cam.set_port_info(ports[idx])
        abilities = gp.CameraAbilitiesList()
        abilities.load(ctx)
        cam.set_abilities(abilities[abilities.lookup_model("PTP/IP Camera")])
        cam.init(ctx)
        return gp, ctx, cam

    def _run(self):
        backoff = 2
        while not self._stop.is_set():
            try:
                gp, ctx, cam = self._open()
            except Exception as exc:
                self.connected = False
                log.warning("PTP/IP %s indisponível (%s); tentando de novo em %ss",
                            self.host, exc, backoff)
                self._stop.wait(backoff)
                backoff = min(backoff * 2, 30)
                continue
            self.connected = True
            backoff = 2
            log.info("PTP/IP conectado em %s", self.host)
            try:
                while not self._stop.is_set():
                    evtype, data = cam.wait_for_event(1000, ctx)
                    if evtype == gp.GP_EVENT_FILE_ADDED:
                        self._download(gp, ctx, cam, data.folder, data.name)
            except Exception as exc:
                log.warning("PTP/IP caiu: %s", exc)
            finally:
                self.connected = False
                try:
                    cam.exit(ctx)
                except Exception:
                    pass

    def _download(self, gp, ctx, cam, folder: str, name: str):
        staged = self.sink.staging_dir() / f"{time.time_ns()}_{_safe_name(name)}"
        try:
            f = cam.file_get(folder, name, gp.GP_FILE_TYPE_NORMAL, ctx)
            f.save(str(staged))
            self.sink.ingest(staged, original_name=name)
        except Exception:
            log.exception("falha ao baixar %s/%s", folder, name)
            self.sink.stats.errors += 1
            staged.unlink(missing_ok=True)


# --------------------------------------------------------------------------- CLI

def main(argv=None):
    p = argparse.ArgumentParser(description="Recebe fotos da câmera por Wi-Fi.")
    p.add_argument("--dest", required=True, help="pasta monitorada (JPEG)")
    p.add_argument("--raw-dest", help="pasta para guardar RAW (padrão: descarta)")
    p.add_argument("--prefix", default="", help="prefixo no nome dos arquivos")
    p.add_argument("--ptpip", metavar="IP", help="usar PTP/IP com a câmera neste IP")
    p.add_argument("--watch", metavar="PASTA",
                   help="vigiar a pasta do Nikon Wireless Transmitter Utility")
    p.add_argument("--port", type=int, default=21)
    p.add_argument("--user", default="camera")
    p.add_argument("--password", default="fotos")
    args = p.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s",
                        datefmt="%H:%M:%S")
    sink = PhotoSink(Path(args.dest), Path(args.raw_dest) if args.raw_dest else None,
                     prefix=args.prefix)
    if args.watch:
        rx = FolderWatcher(sink, Path(args.watch))
    elif args.ptpip:
        rx = PtpIpReceiver(sink, args.ptpip)
    else:
        rx = FtpReceiver(sink, args.user, args.password, args.port)
    rx.start()
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        rx.stop()


if __name__ == "__main__":
    main()
