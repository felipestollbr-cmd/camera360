"""Tela do receptor Wi-Fi: câmera -> pasta monitorada (Fotop).

Dois modos:
  * Nikon (pasta do Wireless Transmitter Utility): Z6II e outras sem FTP.
  * FTP da câmera: Canon/Sony/Nikon Z8-Z9/Fuji com envio FTP embutido.

A lógica de recebimento fica em wifi_transfer.py; aqui só há a interface.
Os eventos chegam das threads de recebimento por uma fila e a tela os
consome com after(), porque o Tkinter não pode ser tocado fora da thread
principal.
"""

from __future__ import annotations

import json
import os
import queue
import socket
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox

from PIL import Image, ImageTk

import theme
import widgets
import wifi_transfer as wt

APP_NAME = "Envio Wi-Fi"
CONFIG_PATH = Path(os.environ.get("APPDATA", Path.home())) / "EnvioWiFi" / "config.json"
DEFAULT_WATCH = Path.home() / "Pictures" / "Wireless Transmitter Utility"

KIND_LABEL = {
    "foto": ("Enviada para a pasta", theme.SUCCESS),
    "raw": ("RAW guardado", "#7dd3fc"),
    "repetido": ("Repetida, ignorada", "#a1a1aa"),
    "ignorado": ("Ignorado (não é foto)", "#a1a1aa"),
    "incompleto": ("Chegou incompleta, descartada", theme.DANGER),
}


def local_ips() -> list[str]:
    """IPs desta máquina na rede local (para configurar o FTP na câmera)."""
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))
        ips.add(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    import ipaddress
    # Só endereços de rede local: VPN/IP público não servem para a câmera.
    return sorted(ip for ip in ips
                  if ipaddress.ip_address(ip).is_private
                  and not ip.startswith(("127.", "169.254.")))


def load_config() -> dict:
    cfg = {
        "mode": "nikon",
        "watch": str(DEFAULT_WATCH),
        "dest": "",
        "keep_raw": True,
        "raw_dest": "",
        "prefix": "",
        "ftp_port": 21,
        "ftp_user": "camera",
        "ftp_password": "fotos",
    }
    try:
        cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        pass
    return cfg


def save_config(cfg: dict):
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    CONFIG_PATH.write_text(json.dumps(cfg, indent=2, ensure_ascii=False), encoding="utf-8")


class App:
    THUMB = (330, 220)

    def __init__(self, root: tk.Tk):
        self.root = root
        self.cfg = load_config()
        self.events: queue.Queue = queue.Queue()
        self.sink: wt.PhotoSink | None = None
        self.receiver = None
        self.started_at = 0.0
        self._thumb_photo = None

        root.title(APP_NAME)
        root.configure(bg=theme.BG_ROOT)
        root.geometry("1100x820")
        root.minsize(960, 760)
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.v_mode = tk.StringVar(value=self.cfg["mode"])
        self.v_watch = tk.StringVar(value=self.cfg["watch"])
        self.v_dest = tk.StringVar(value=self.cfg["dest"])
        self.v_keep_raw = tk.BooleanVar(value=self.cfg["keep_raw"])
        self.v_raw = tk.StringVar(value=self.cfg["raw_dest"])
        self.v_prefix = tk.StringVar(value=self.cfg["prefix"])
        self.v_port = tk.StringVar(value=str(self.cfg["ftp_port"]))
        self.v_user = tk.StringVar(value=self.cfg["ftp_user"])
        self.v_pass = tk.StringVar(value=self.cfg["ftp_password"])

        self._build()
        self._refresh_mode()
        self._poll()

    # ------------------------------------------------------------------ layout
    def _build(self):
        top = tk.Frame(self.root, bg=theme.BG_ROOT)
        top.pack(fill=tk.X, padx=22, pady=(18, 4))
        tk.Label(top, text=APP_NAME, font=theme.font(20, "black"), fg=theme.FG_TEXT,
                 bg=theme.BG_ROOT).pack(side=tk.LEFT)
        tk.Label(top, text="  câmera → pasta monitorada, em tempo real", font=theme.font(11),
                 fg=theme.FG_MUTED, bg=theme.BG_ROOT).pack(side=tk.LEFT, pady=(8, 0))
        self.status = widgets.Pill(top, "Parado", dot_color="#a1a1aa", bg=theme.BG_CARD)
        self.status.pack(side=tk.RIGHT)

        body = tk.Frame(self.root, bg=theme.BG_ROOT)
        body.pack(fill=tk.BOTH, expand=True, padx=12, pady=(0, 12))
        body.columnconfigure(0, weight=5, uniform="c")
        body.columnconfigure(1, weight=6, uniform="c")
        body.rowconfigure(0, weight=1)

        left = tk.Frame(body, bg=theme.BG_ROOT)
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(body, bg=theme.BG_ROOT)
        right.grid(row=0, column=1, sticky="nsew")

        self._build_settings(left)
        self._build_monitor(right)

    def _label(self, parent, text, muted=False, size=10, weight="normal"):
        return tk.Label(parent, text=text, font=theme.font(size, weight), anchor="w",
                        fg=theme.FG_MUTED if muted else theme.FG_TEXT, bg=theme.BG_CARD)

    def _entry(self, parent, var, width=None, show=None):
        e = tk.Entry(parent, textvariable=var, font=theme.font(10), bg=theme.GHOST_BG,
                     fg=theme.FG_TEXT, insertbackground=theme.FG_TEXT, relief=tk.FLAT,
                     highlightthickness=1, highlightbackground=theme.BORDER,
                     highlightcolor=theme.ACCENT, show=show,
                     disabledbackground=theme.BG_PANEL, disabledforeground=theme.FG_MUTED,
                     readonlybackground=theme.BG_PANEL)
        if width:
            e.config(width=width)
        return e

    def _folder_row(self, parent, title, var, hint=None):
        frame = tk.Frame(parent, bg=theme.BG_CARD)
        self._label(frame, title, weight="semibold").pack(fill=tk.X)
        row = tk.Frame(frame, bg=theme.BG_CARD)
        row.pack(fill=tk.X, pady=(3, 0))
        self._entry(row, var).pack(side=tk.LEFT, fill=tk.X, expand=True, ipady=5)
        btn = widgets.PillButton(row, "Escolher", icon="folder", width=110, height=32,
                                 bg=theme.BG_CARD, command=lambda: self._pick(var, title))
        btn.pack(side=tk.LEFT, padx=(8, 0))
        if hint:
            self._label(frame, hint, muted=True, size=9).pack(fill=tk.X, pady=(2, 0))
        frame._button = btn
        return frame

    def _pick(self, var, title):
        start = var.get() if var.get() and Path(var.get()).is_dir() else str(Path.home())
        chosen = filedialog.askdirectory(title=title, initialdir=start, parent=self.root)
        if chosen:
            var.set(os.path.normpath(chosen))

    def _build_settings(self, parent):
        card = widgets.Card(parent, expand=True)
        card.pack(fill=tk.BOTH, expand=True)
        c = card.content

        self._label(c, "Como a câmera envia", size=12, weight="bold").pack(fill=tk.X)
        modes = tk.Frame(c, bg=theme.BG_CARD)
        modes.pack(fill=tk.X, pady=(6, 10))
        self.btn_nikon = widgets.PillButton(modes, "Nikon (utilitário)", icon="camera", width=190,
                                            height=34, bg=theme.BG_CARD,
                                            command=lambda: self._set_mode("nikon"))
        self.btn_nikon.pack(side=tk.LEFT)
        self.btn_ftp = widgets.PillButton(modes, "FTP da câmera", icon="link", width=170,
                                          height=34, bg=theme.BG_CARD,
                                          command=lambda: self._set_mode("ftp"))
        self.btn_ftp.pack(side=tk.LEFT, padx=(8, 0))

        self.mode_slot = tk.Frame(c, bg=theme.BG_CARD)
        self.mode_slot.pack(fill=tk.X)

        # Modo Nikon
        self.nikon_box = self._folder_row(
            self.mode_slot, "Pasta do Wireless Transmitter Utility", self.v_watch,
            "Na câmera: Conectar ao PC → Opções → Envio automático: Ligado.")

        # Modo FTP
        self.ftp_box = tk.Frame(self.mode_slot, bg=theme.BG_CARD)
        self._label(self.ftp_box, "Configure isto no FTP da câmera", weight="semibold").pack(fill=tk.X)
        grid = tk.Frame(self.ftp_box, bg=theme.BG_CARD)
        grid.pack(fill=tk.X, pady=(4, 0))
        ips = local_ips()
        self._label(grid, "Servidor (IP deste PC)", muted=True, size=9).grid(row=0, column=0, sticky="w")
        self.ip_label = tk.Label(grid, text=", ".join(ips) or "sem rede", font=theme.font(12, "bold"),
                                 fg=theme.ACCENT, bg=theme.BG_CARD, anchor="w")
        self.ip_label.grid(row=1, column=0, columnspan=3, sticky="w", pady=(0, 6))
        for col, (title, var, show) in enumerate((("Porta", self.v_port, None),
                                                  ("Usuário", self.v_user, None),
                                                  ("Senha", self.v_pass, None))):
            self._label(grid, title, muted=True, size=9).grid(row=2, column=col, sticky="w", padx=(0, 8))
            self._entry(grid, var, width=12 if col else 6, show=show).grid(
                row=3, column=col, sticky="w", padx=(0, 8), ipady=4)
        self._label(self.ftp_box, "Modo passivo ligado. O PC e a câmera precisam estar na mesma rede.",
                    muted=True, size=9).pack(fill=tk.X, pady=(4, 0))

        tk.Frame(c, bg=theme.BORDER, height=1).pack(fill=tk.X, pady=14)

        self.dest_box = self._folder_row(c, "Pasta monitorada da Fotop (recebe só JPEG)", self.v_dest)
        self.dest_box.pack(fill=tk.X)

        raw = tk.Frame(c, bg=theme.BG_CARD)
        raw.pack(fill=tk.X, pady=(12, 0))
        self.chk_raw = tk.Checkbutton(raw, text="Guardar os RAW numa pasta separada",
                                      variable=self.v_keep_raw, command=self._refresh_raw,
                                      font=theme.font(10, "semibold"), fg=theme.FG_TEXT,
                                      bg=theme.BG_CARD, activebackground=theme.BG_CARD,
                                      activeforeground=theme.FG_TEXT, selectcolor=theme.GHOST_BG,
                                      anchor="w", bd=0, highlightthickness=0)
        self.chk_raw.pack(fill=tk.X)
        self.raw_box = self._folder_row(raw, "Pasta dos RAW", self.v_raw)
        self.raw_box.pack(fill=tk.X, pady=(4, 0))

        pre = tk.Frame(c, bg=theme.BG_CARD)
        pre.pack(fill=tk.X, pady=(12, 0))
        self._label(pre, "Prefixo no nome (opcional)", weight="semibold").pack(fill=tk.X)
        self.prefix_entry = self._entry(pre, self.v_prefix)
        self.prefix_entry.pack(fill=tk.X, ipady=5, pady=(3, 0))
        self._label(pre, "Ex.: corrida-sp_  →  corrida-sp_DSC_0001.JPG", muted=True, size=9).pack(fill=tk.X)

        bottom = tk.Frame(c, bg=theme.BG_CARD)
        bottom.pack(side=tk.BOTTOM, fill=tk.X, pady=(14, 0))
        self.btn_start = widgets.PillButton(bottom, "Começar a receber", icon="play",
                                            variant="primary", width=260, height=46,
                                            font=theme.font(12, "bold"), bg=theme.BG_CARD,
                                            command=self.toggle)
        self.btn_start.pack()
        self._refresh_raw()

    def _build_monitor(self, parent):
        counters = tk.Frame(parent, bg=theme.BG_ROOT)
        counters.pack(fill=tk.X)
        self.counter_labels = {}
        for i, (key, title, color) in enumerate((
                ("delivered", "Enviadas", theme.SUCCESS),
                ("raw_kept", "RAW salvos", "#7dd3fc"),
                ("skipped", "Ignorados", theme.FG_MUTED),
                ("errors", "Com erro", theme.DANGER))):
            counters.columnconfigure(i, weight=1, uniform="k")
            card = widgets.Card(counters, padx=12, pady=8)
            card.grid(row=0, column=i, sticky="nsew")
            num = tk.Label(card.content, text="0", font=theme.font(24, "black"), fg=color,
                           bg=theme.BG_CARD, anchor="w")
            num.pack(fill=tk.X)
            tk.Label(card.content, text=title, font=theme.font(9), fg=theme.FG_MUTED,
                     bg=theme.BG_CARD, anchor="w").pack(fill=tk.X)
            self.counter_labels[key] = num

        last = widgets.Card(parent)
        last.pack(fill=tk.X)
        lc = last.content
        head = tk.Frame(lc, bg=theme.BG_CARD)
        head.pack(fill=tk.X)
        self._label(head, "Última foto", size=12, weight="bold").pack(side=tk.LEFT)
        self.rate_label = self._label(head, "", muted=True, size=9)
        self.rate_label.pack(side=tk.RIGHT)
        frame = tk.Frame(lc, bg=theme.BG_PANEL, width=self.THUMB[0], height=self.THUMB[1])
        frame.pack(pady=(8, 4))
        frame.pack_propagate(False)
        self.thumb = tk.Label(frame, bg=theme.BG_PANEL, text="Nenhuma foto ainda",
                              fg=theme.FG_MUTED, font=theme.font(10))
        self.thumb.pack(fill=tk.BOTH, expand=True)
        self.last_name = self._label(lc, "", muted=True, size=9)
        self.last_name.pack(fill=tk.X)

        log_card = widgets.Card(parent, expand=True)
        log_card.pack(fill=tk.BOTH, expand=True)
        self._label(log_card.content, "Atividade", size=12, weight="bold").pack(fill=tk.X)
        self.log = tk.Text(log_card.content, bg=theme.BG_CARD, fg=theme.FG_TEXT, relief=tk.FLAT,
                           font=("Consolas", 9), height=8, wrap="none", state=tk.DISABLED,
                           highlightthickness=0, cursor="arrow")
        self.log.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        self.log.tag_configure("time", foreground=theme.FG_MUTED)
        for kind, (_, color) in KIND_LABEL.items():
            self.log.tag_configure(kind, foreground=color)
        self.log.tag_configure("info", foreground=theme.FG_MUTED)

    # ------------------------------------------------------------------- modo
    def _set_mode(self, mode):
        if self.receiver is not None:
            return
        self.v_mode.set(mode)
        self._refresh_mode()

    def _refresh_mode(self):
        nikon = self.v_mode.get() == "nikon"
        self.btn_nikon.set_variant("ghost-active" if nikon else "ghost")
        self.btn_ftp.set_variant("ghost" if nikon else "ghost-active")
        self.nikon_box.pack_forget()
        self.ftp_box.pack_forget()
        (self.nikon_box if nikon else self.ftp_box).pack(fill=tk.X)

    def _refresh_raw(self):
        if self.v_keep_raw.get():
            self.raw_box.pack(fill=tk.X, pady=(4, 0))
        else:
            self.raw_box.pack_forget()

    # ---------------------------------------------------------- iniciar/parar
    def toggle(self):
        if self.receiver is None:
            self.start()
        else:
            self.stop()

    def _validate(self) -> str | None:
        dest = self.v_dest.get().strip()
        if not dest:
            return "Escolha a pasta monitorada da Fotop."
        if self.v_keep_raw.get() and not self.v_raw.get().strip():
            return "Escolha a pasta dos RAW (ou desmarque a opção)."
        if self.v_mode.get() == "nikon":
            watch = self.v_watch.get().strip()
            if not watch:
                return "Escolha a pasta do Wireless Transmitter Utility."
            if os.path.normcase(os.path.abspath(watch)) == os.path.normcase(os.path.abspath(dest)):
                return "A pasta do utilitário e a pasta da Fotop precisam ser diferentes."
        else:
            if not self.v_port.get().isdigit():
                return "A porta do FTP precisa ser um número."
            if not self.v_user.get() or not self.v_pass.get():
                return "Preencha usuário e senha do FTP."
        return None

    def start(self):
        problem = self._validate()
        if problem:
            messagebox.showwarning(APP_NAME, problem, parent=self.root)
            return
        self._save()
        raw = Path(self.v_raw.get().strip()) if self.v_keep_raw.get() else None
        try:
            self.sink = wt.PhotoSink(Path(self.v_dest.get().strip()), raw,
                                     prefix=self.v_prefix.get().strip(),
                                     on_event=lambda k, p: self.events.put((k, p)))
            if self.v_mode.get() == "nikon":
                self.receiver = wt.FolderWatcher(self.sink, Path(self.v_watch.get().strip()))
                info = f"Vigiando {self.v_watch.get().strip()}"
            else:
                self.receiver = wt.FtpReceiver(self.sink, self.v_user.get(), self.v_pass.get(),
                                               int(self.v_port.get()))
                info = f"FTP pronto na porta {self.receiver.port} ({', '.join(local_ips())})"
            self.receiver.start()
        except OSError as exc:
            self.receiver = None
            msg = str(exc)
            if self.v_mode.get() == "ftp":
                msg += "\n\nA porta pode estar em uso por outro programa. Tente outra (ex.: 2121)."
            messagebox.showerror(APP_NAME, f"Não foi possível começar:\n{msg}", parent=self.root)
            return
        self.started_at = time.monotonic()
        self._add_log("info", info)
        self.status.set_text("Recebendo", dot_color=theme.SUCCESS)
        self.btn_start.set_text("Parar")
        self.btn_start.set_variant("danger")
        self._lock_settings(True)
        self._refresh_counters()

    def stop(self):
        if self.receiver is not None:
            self.receiver.stop()
            self.receiver = None
        self._add_log("info", "Parado")
        self.status.set_text("Parado", dot_color="#a1a1aa")
        self.btn_start.set_text("Começar a receber")
        self.btn_start.set_variant("primary")
        self._lock_settings(False)

    def _lock_settings(self, locked):
        state = "disabled" if locked else "normal"
        for box in (self.nikon_box, self.dest_box, self.raw_box):
            box._button.set_state(state)
        for w in self._all_entries(self.root):
            w.config(state=state)
        self.chk_raw.config(state=state)
        for b in (self.btn_nikon, self.btn_ftp):
            b.set_state(state)

    def _all_entries(self, widget):
        for child in widget.winfo_children():
            if isinstance(child, tk.Entry):
                yield child
            yield from self._all_entries(child)

    def _save(self):
        self.cfg.update(mode=self.v_mode.get(), watch=self.v_watch.get().strip(),
                        dest=self.v_dest.get().strip(), keep_raw=self.v_keep_raw.get(),
                        raw_dest=self.v_raw.get().strip(), prefix=self.v_prefix.get().strip(),
                        ftp_port=int(self.v_port.get() or 21), ftp_user=self.v_user.get(),
                        ftp_password=self.v_pass.get())
        try:
            save_config(self.cfg)
        except OSError:
            pass

    # ---------------------------------------------------------------- eventos
    def _poll(self):
        latest_photo = None
        try:
            while True:
                kind, path = self.events.get_nowait()
                label, _ = KIND_LABEL.get(kind, (kind, None))
                self._add_log(kind, f"{label}: {Path(path).name}")
                if kind == "foto":
                    latest_photo = Path(path)
        except queue.Empty:
            pass
        if latest_photo is not None:
            self._show_thumb(latest_photo)
        if self.sink is not None:
            self._refresh_counters()
        self.root.after(250, self._poll)

    def _refresh_counters(self):
        st = self.sink.stats
        for key, lbl in self.counter_labels.items():
            lbl.config(text=str(getattr(st, key)))
        if self.receiver is not None and st.delivered:
            minutes = (time.monotonic() - self.started_at) / 60
            if minutes >= 1:
                self.rate_label.config(text=f"{st.delivered / minutes:.1f} fotos/min")

    def _show_thumb(self, path: Path):
        try:
            with Image.open(path) as img:
                img.draft("RGB", self.THUMB)  # decodifica já reduzido (rápido em JPEG grande)
                img = img.convert("RGB")
                try:
                    from PIL import ImageOps
                    img = ImageOps.exif_transpose(img)
                except Exception:
                    pass
                img.thumbnail(self.THUMB)
                self._thumb_photo = ImageTk.PhotoImage(img, master=self.root)
            self.thumb.config(image=self._thumb_photo, text="")
        except Exception:
            self.thumb.config(image="", text="(sem prévia)")
        self.last_name.config(text=f"{path.name}  ·  {time.strftime('%H:%M:%S')}")

    def _add_log(self, tag, text):
        self.log.config(state=tk.NORMAL)
        self.log.insert("1.0", f"{text}\n", tag)
        self.log.insert("1.0", time.strftime("%H:%M:%S  "), "time")
        if int(self.log.index("end-1c").split(".")[0]) > 300:
            self.log.delete("301.0", "end")
        self.log.config(state=tk.DISABLED)

    def on_close(self):
        if self.receiver is not None:
            if not messagebox.askyesno(APP_NAME, "Parar de receber fotos e fechar?",
                                       parent=self.root):
                return
            self.stop()
        self._save()
        self.root.destroy()


def main():
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
