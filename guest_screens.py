"""
Telas "cheias" do convidado (não sobrepostas ao preview da câmera): ativação da
licença, processamento, prévia e QR code. Todas sobre o fundo festivo da marca
(`widgets.FestiveBackground`), com cartões, botões em pílula e animações leves
por `after()`. A interface por cima do preview da câmera fica em
`guest_overlay.py`.
"""
import math
import os
import random
import time
import tkinter as tk

from PIL import Image, ImageTk

import product
import theme
from widgets import FestiveBackground, PillButton


class _Screen(FestiveBackground):
    """Tela com fundo festivo que refaz o layout quando muda de tamanho."""

    def __init__(self, parent, confetti=False):
        super().__init__(parent, static_confetti=confetti)
        self._photos = []          # referências (o Tk descarta imagens sem dono)
        self.bind("<Configure>", self._on_configure, add="+")

    def _on_configure(self, event):
        if event.width < 64 or event.height < 64:
            return
        self.delete("ui")
        self._photos = []
        self.layout(event.width, event.height)

    def layout(self, w, h):
        raise NotImplementedError

    def _image(self, pil_image, x, y, anchor="center", tag="ui"):
        photo = ImageTk.PhotoImage(pil_image, master=self)
        self._photos.append(photo)
        return self.create_image(x, y, image=photo, anchor=anchor, tags=tag)

    def _card(self, cx, cy, w, h, fill=None):
        self._image(theme.card_image(int(w) + 28, int(h) + 28, 26, 14, fill=fill), cx, cy)


# --- ativação da licença -----------------------------------------------------

class ActivationScreen(_Screen):
    def __init__(self, parent, brand_name, on_activate, on_trial=None):
        super().__init__(parent)
        self.brand_name = brand_name
        self.on_activate = on_activate
        self.trial_button = None
        if on_trial:
            self.trial_button = PillButton(self, "Testar grátis", command=on_trial, icon="play", variant="ghost",
                                           width=320, height=52, font=theme.font(13, "bold"), bg=theme.BG_CARD)
        self._status = "Verificando licença..."
        self._hwid = ""
        self._form_visible = False
        self.entry = tk.Entry(self, font=theme.font(20, "bold"), justify="center", relief="flat",
                              bg=theme.BG_PANEL, fg=theme.FG_TEXT, insertbackground=theme.FG_TEXT,
                              highlightthickness=2, highlightbackground=theme.BORDER,
                              highlightcolor=theme.ACCENT, width=26)
        self.entry.bind("<Return>", lambda e: self.on_activate())
        self.button = PillButton(self, "Ativar", command=self.on_activate, icon="check", variant="primary",
                                 width=320, height=64, font=theme.font(15, "bold"), bg=theme.BG_CARD)

    def layout(self, w, h):
        cw, ch = min(700, w - 60), min(740 if self.trial_button else 640, h - 40)
        cx, cy = w / 2, h / 2
        self._card(cx, cy, cw, ch)
        top = cy - ch / 2
        icon = product.icon_png()
        if icon:
            img = Image.open(icon).convert("RGBA").resize((104, 104), Image.LANCZOS)
            self._image(img, cx, top + 104)
        self.create_text(cx, top + 194, text=self.brand_name, fill=theme.FG_TEXT,
                         font=theme.font(32, "black"), tags="ui")
        self.create_text(cx, top + 250, text=self._status, fill=theme.FG_MUTED, width=cw - 100,
                         font=theme.font(14), justify="center", anchor="n", tags=("ui", "status"))
        self.create_text(cx, top + ch - 34, text=self._hwid, fill=theme.FG_MUTED,
                         font=theme.font(10), tags=("ui", "hwid"))
        self.create_text(cx - 190, top + 340, text="Chave de licença", fill=theme.FG_MUTED, anchor="w",
                         font=theme.font(11, "semibold"), tags=("ui", "formlabel"))
        self._form_win = self.create_window(cx, top + 382, window=self.entry, tags="ui")
        self._btn_win = self.create_window(cx, top + 476, window=self.button, tags="ui")
        self._trial_win = None
        if self.trial_button:
            self._trial_win = self.create_window(cx, top + 560, window=self.trial_button, tags="ui")
            self.create_text(cx, top + 610, text="Tudo funciona, com marca d'água nas fotos, vídeos e guias.",
                             fill=theme.FG_MUTED, font=theme.font(10), tags=("ui", "formlabel"))
        self._apply_form_visibility()

    def _apply_form_visibility(self):
        state = "normal" if self._form_visible else "hidden"
        for win in (getattr(self, "_form_win", None), getattr(self, "_btn_win", None),
                    getattr(self, "_trial_win", None)):
            if win is not None:
                self.itemconfigure(win, state=state)
        self.itemconfigure("formlabel", state=state)

    def set_status(self, text):
        self._status = text
        self.itemconfigure("status", text=text)

    def set_hwid(self, text):
        self._hwid = text
        self.itemconfigure("hwid", text=text)

    def show_form(self, visible):
        self._form_visible = visible
        self._apply_form_visibility()
        if visible:
            self.entry.focus_set()

    def get_key(self):
        return self.entry.get().strip()

    def set_key(self, text):
        self.entry.delete(0, tk.END)
        self.entry.insert(0, text)


# --- processamento --------------------------------------------------------------

class ProcessingScreen(_Screen):
    """Animação enquanto o vídeo/tirinha é preparado: mensagens que se
    alternam, bolinhas saltitantes, barra deslizante e confete."""

    VIDEO_MESSAGES = ("Preparando a mágica...", "Aplicando a câmera lenta...",
                      "Colocando a trilha sonora...", "Quase pronto...")
    STRIP_MESSAGES = ("Montando a sua tirinha...", "Ajustando as cores...",
                      "Dando o toque final...", "Quase pronto...")

    MOSAIC_MESSAGES = ("Escolhendo as peças...", "Montando o seu retrato...",
                       "Separando as cores...", "Quase pronto...")
    GUIDE_MESSAGES = ("Preparando o guia de montagem...", "Contando as peças...", "Quase pronto...")
    GIF_MESSAGES = ("Montando o seu GIF...", "Juntando as fotos...", "Quase pronto...")
    BOOMERANG_MESSAGES = ("Montando o seu boomerang...", "Indo e voltando...", "Quase pronto...")

    def __init__(self, parent):
        super().__init__(parent)
        self._job = None
        self._messages = self.VIDEO_MESSAGES
        self._started = 0.0
        self._bar_photo = None

    def start(self, kind="video"):
        self._messages = {"strip": self.STRIP_MESSAGES, "mosaic": self.MOSAIC_MESSAGES,
                          "guide": self.GUIDE_MESSAGES, "gif": self.GIF_MESSAGES,
                          "boomerang": self.BOOMERANG_MESSAGES}.get(kind, self.VIDEO_MESSAGES)
        self._started = time.time()
        self.stop()
        self.start_confetti(26)
        self._animate()

    def stop(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self.stop_confetti()

    def layout(self, w, h):
        self._cx, self._cy = w / 2, h * 0.46
        self.create_text(self._cx, self._cy - 30, text=self._messages[0], fill=theme.FG_TEXT,
                         font=theme.font(46, "black"), tags=("ui", "msg"))
        self.create_text(self._cx, self._cy + 40, text="Isso leva só alguns segundos", fill=theme.FG_MUTED,
                         font=theme.font(17, "semibold"), tags="ui")
        self._dots = []
        colors = (theme.ACCENT, theme.ACCENT2, theme.ACCENT3)
        for i, color in enumerate(colors):
            x = self._cx + (i - 1) * 54
            dot = self.create_oval(x - 14, self._cy + 120, x + 14, self._cy + 148, fill=color, outline="",
                                   tags="ui")
            self._dots.append((dot, x))
        self._bar_w, self._bar_h = 460, 12
        self._bar_x, self._bar_y = self._cx - self._bar_w / 2, self._cy + 200
        self._track = ImageTk.PhotoImage(theme.rounded_image(self._bar_w, self._bar_h, self._bar_h // 2,
                                                             theme.BG_CARD, theme.BORDER, 1), master=self)
        self._photos.append(self._track)
        self.create_image(self._bar_x, self._bar_y, anchor="nw", image=self._track, tags="ui")

    def _animate(self):
        t = time.time() - self._started
        if hasattr(self, "_dots"):
            for i, (dot, x) in enumerate(self._dots):
                dy = -abs(math.sin(t * 4.2 - i * 0.7)) * 26
                self.coords(dot, x - 14, self._cy + 120 + dy, x + 14, self._cy + 148 + dy)
            self.itemconfigure("msg", text=self._messages[int(t / 2.4) % len(self._messages)])
            self._draw_bar((t * 0.55) % 1.0)
        self._job = self.after(40, self._animate)

    def _draw_bar(self, phase):
        self.delete("barfill")
        chunk = 170
        left = phase * (self._bar_w + chunk) - chunk
        x1, x2 = max(0, left), min(self._bar_w, left + chunk)
        if x2 - x1 < 6:
            return
        img = theme.gradient_image(int(x2 - x1), self._bar_h, theme.GRADIENT, "h")
        self._bar_photo = ImageTk.PhotoImage(img, master=self)
        self.create_image(self._bar_x + x1, self._bar_y, anchor="nw", image=self._bar_photo, tags="barfill")


# --- prévia (Gostou?) ---------------------------------------------------------------

class PreviewScreen(_Screen):
    """Mostra o vídeo/foto final numa moldura com degradê e pergunta
    "Gostou?" com Refazer / Continuar. `video_label` recebe os quadros."""

    def __init__(self, parent, on_retry, on_continue):
        super().__init__(parent)
        self.video_label = tk.Label(self, bg="#000000", bd=0)
        self.retry_btn = PillButton(self, "Refazer", command=on_retry, icon="refresh", variant="ghost",
                                    width=230, height=64, font=theme.font(15, "bold"), bg=theme.BG_CARD)
        self.continue_btn = PillButton(self, "Continuar", command=on_continue, icon="check", variant="primary",
                                       width=280, height=64, font=theme.font(15, "bold"), bg=theme.BG_CARD)

    def layout(self, w, h):
        self.create_text(w / 2, h * 0.075, text="Gostou?", fill=theme.FG_TEXT,
                         font=theme.font(44, "black"), tags="ui")
        mw, mh = int(w * 0.74), int(h * 0.60)
        mcy = h * 0.49
        frame = theme.rounded_image(mw + 20, mh + 20, 26, theme.GRADIENT)
        self._image(frame, w / 2, mcy)
        self.create_window(w / 2, mcy, window=self.video_label, width=mw, height=mh, tags="ui")
        dw, dh = 640, 112
        dcy = h * 0.90
        self._card(w / 2, dcy, dw, dh)
        self.create_window(w / 2 - 150, dcy, window=self.retry_btn, tags="ui")
        self.create_window(w / 2 + 150, dcy, window=self.continue_btn, tags="ui")


# --- QR code -----------------------------------------------------------------------------

class QrScreen(_Screen):
    DARK = "#1a1330"

    def __init__(self, parent, on_restart):
        super().__init__(parent)
        self._title = "Escaneie para baixar seu vídeo!"
        self._status = ""
        self._note = ""
        self._qr_pil = None
        self._reset_started = None
        self._reset_total = 0
        self._job = None
        self._bar_photo = None
        self.button = PillButton(self, "Começar de novo", command=on_restart, icon="refresh", variant="primary",
                                 width=340, height=62, font=theme.font(15, "bold"), bg="#ffffff")

    def layout(self, w, h):
        cw, ch = min(820, w - 60), min(900, h - 40)
        cx, cy = w / 2, h / 2
        self._card(cx, cy, cw, ch, fill="#ffffff")
        top = cy - ch / 2
        self.create_text(cx, top + 70, text=self._title, fill=self.DARK, width=cw - 80,
                         font=theme.font(34, "black"), justify="center", tags=("ui", "title"))
        qr_side = int(min(cw - 160, ch * 0.46))
        self._qr_side = qr_side
        self._qr_cy = top + 140 + qr_side / 2
        self._frame_photo()
        self._draw_qr()
        self.create_text(cx, self._qr_cy + qr_side / 2 + 44, text=self._status, fill="#6b6882", width=cw - 90,
                         font=theme.font(11), justify="center", tags=("ui", "status"))
        self.create_text(cx, self._qr_cy + qr_side / 2 + 76, text=self._note, fill=self.DARK, width=cw - 90,
                         font=theme.font(13, "bold"), justify="center", tags=("ui", "note"))
        self._layout_reset_bar(cx, top + ch - 128, int(cw * 0.5))
        self.create_window(cx, top + ch - 56, window=self.button, tags="ui")

    def _layout_reset_bar(self, cx, y, width):
        self._bar_w = width
        self._bar_x, self._bar_y = cx - self._bar_w / 2, y
        self.create_text(cx, self._bar_y - 20, text="Voltando ao início...", fill="#6b6882",
                         font=theme.font(11), tags=("ui", "resetlabel"))
        self.itemconfigure("resetlabel", state="hidden" if self._reset_started is None else "normal")
        self._track = ImageTk.PhotoImage(theme.rounded_image(self._bar_w, 8, 4, "#e8e6f2"), master=self)
        self._photos.append(self._track)
        self.create_image(self._bar_x, self._bar_y, anchor="nw", image=self._track, tags=("ui", "track"))
        self.itemconfigure("track", state="hidden" if self._reset_started is None else "normal")

    def _frame_photo(self):
        side = self._qr_side + 24
        self._image(theme.rounded_image(side, side, 22, theme.GRADIENT), self.winfo_width() / 2, self._qr_cy)
        self._image(theme.rounded_image(self._qr_side + 8, self._qr_side + 8, 16, "#ffffff"),
                    self.winfo_width() / 2, self._qr_cy)

    def _draw_qr(self):
        self.delete("qr")
        if self._qr_pil is None:
            self.create_text(self.winfo_width() / 2, self._qr_cy, text="Gerando QR code...", fill="#6b6882",
                             font=theme.font(16, "semibold"), tags=("ui", "qr"))
            return
        side = self._qr_side - 16
        photo = ImageTk.PhotoImage(self._qr_pil.resize((side, side), Image.NEAREST), master=self)
        self._photos.append(photo)
        self.create_image(self.winfo_width() / 2, self._qr_cy, image=photo, tags=("ui", "qr"))

    # API usada pelo app
    def set_title(self, text):
        self._title = text
        self.itemconfigure("title", text=text)

    def set_qr(self, pil_image):
        self._qr_pil = pil_image
        self._draw_qr()

    def set_status(self, text):
        self._status = text
        self.itemconfigure("status", text=text)

    def set_note(self, text):
        """Aviso curto em destaque (ex.: "Imprimindo 2 cópias...")."""
        self._note = text
        self.itemconfigure("note", text=text)

    def start_reset_countdown(self, seconds):
        self.stop_reset_countdown()
        self._reset_started, self._reset_total = time.time(), max(1, seconds)
        self.itemconfigure("track", state="normal")
        self.itemconfigure("resetlabel", state="normal")
        self._tick_reset()

    def stop_reset_countdown(self):
        if self._job is not None:
            self.after_cancel(self._job)
            self._job = None
        self._reset_started = None
        self.delete("resetfill")
        self.itemconfigure("track", state="hidden")
        self.itemconfigure("resetlabel", state="hidden")

    def _tick_reset(self):
        if self._reset_started is None:
            return
        remaining = max(0.0, 1 - (time.time() - self._reset_started) / self._reset_total)
        self.delete("resetfill")
        width = int(self._bar_w * remaining)
        if width > 8:
            self._bar_photo = ImageTk.PhotoImage(theme.rounded_image(width, 8, 4, theme.GRADIENT), master=self)
            self.create_image(self._bar_x, self._bar_y, anchor="nw", image=self._bar_photo, tags="resetfill")
        self._job = self.after(100, self._tick_reset)

    def start_confetti_burst(self):
        self.start_confetti(40)


# --- mosaico pronto (PixelBloco) ------------------------------------------------------

class MosaicDoneScreen(QrScreen):
    """Fim do fluxo do mosaico: mostra o retrato em peças e avisa que o guia de
    montagem foi gerado (o botão da equipe abre o PDF)."""

    def __init__(self, parent, on_restart, on_open_guide):
        super().__init__(parent, on_restart)
        self._art = None
        self._info = ""
        self.button.destroy()
        self.button = PillButton(self, "Começar de novo", command=on_restart, icon="refresh", variant="primary",
                                 width=290, height=62, font=theme.font(15, "bold"), bg="#ffffff")
        self.guide_button = PillButton(self, "Abrir guia (equipe)", command=on_open_guide, icon="folder",
                                       variant="secondary", width=290, height=62,
                                       font=theme.font(14, "bold"), bg="#ffffff")

    def layout(self, w, h):
        cw, ch = min(820, w - 60), min(900, h - 40)
        cx, cy = w / 2, h / 2
        self._card(cx, cy, cw, ch, fill="#ffffff")
        top = cy - ch / 2
        self.create_text(cx, top + 58, text="Seu mosaico está pronto!", fill=self.DARK,
                         font=theme.font(32, "black"), tags="ui")
        side = int(min(cw - 160, ch - 340))
        art_cy = top + 100 + side / 2
        self._image(theme.rounded_image(side + 20, side + 20, 18, theme.GRADIENT), cx, art_cy)
        if self._art is not None and side > 40:
            photo = ImageTk.PhotoImage(self._art.resize((side, side), Image.LANCZOS), master=self)
            self._photos.append(photo)
            self.create_image(cx, art_cy, image=photo, tags="ui")
        self.create_text(cx, art_cy + side / 2 + 44, text=self._info, fill="#6b6882", width=cw - 80,
                         font=theme.font(13), justify="center", tags="ui")
        self.create_text(cx, art_cy + side / 2 + 84, text=self._note, fill=self.DARK, width=cw - 80,
                         font=theme.font(12, "bold"), justify="center", tags=("ui", "note"))
        self._layout_reset_bar(cx, top + ch - 128, int(cw * 0.5))
        self.create_window(cx - 156, top + ch - 56, window=self.guide_button, tags="ui")
        self.create_window(cx + 156, top + ch - 56, window=self.button, tags="ui")

    def set_result(self, art, info):
        self._art, self._info = art, info
        if self.winfo_width() > 64:
            self.delete("ui")
            self._photos = []
            self.layout(self.winfo_width(), self.winfo_height())
            if self._reset_started is not None:
                self.itemconfigure("track", state="normal")
                self.itemconfigure("resetlabel", state="normal")
