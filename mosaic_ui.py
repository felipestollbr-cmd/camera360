"""
Janela do operador pra editar a paleta de peças do PixelBloco: ligar/desligar
cores, informar o estoque (vazio = sem controle) e aplicar conjuntos prontos.
"""
import tkinter as tk
from tkinter import messagebox, ttk

import mosaic
import theme
from widgets import PillButton


class PaletteEditor(tk.Toplevel):
    def __init__(self, parent, on_saved=None):
        super().__init__(parent)
        self.on_saved = on_saved
        self.title("Cores e estoque de peças")
        self.configure(bg=theme.BG_PANEL, padx=20, pady=16)
        self.resizable(False, False)
        self.transient(parent.winfo_toplevel())
        self.palette = mosaic.load_palette()
        self.rows = []

        top = tk.Frame(self, bg=theme.BG_PANEL)
        top.pack(fill=tk.X, pady=(0, 12))
        tk.Label(top, text="Conjunto pronto:", bg=theme.BG_PANEL, fg=theme.FG_MUTED,
                 font=theme.font(10)).pack(side=tk.LEFT)
        self.preset = ttk.Combobox(top, state="readonly", style="Dark.TCombobox", width=22,
                                   values=list(mosaic.PRESETS))
        self.preset.pack(side=tk.LEFT, padx=8)
        self.preset.bind("<<ComboboxSelected>>", self._apply_preset)
        tk.Label(top, text="Estoque vazio = sem controle", bg=theme.BG_PANEL, fg=theme.FG_MUTED,
                 font=theme.font(9)).pack(side=tk.RIGHT)

        grid = tk.Frame(self, bg=theme.BG_PANEL)
        grid.pack()
        per_column = (len(self.palette) + 1) // 2
        for i, color in enumerate(self.palette):
            column, row = i // per_column, i % per_column
            line = tk.Frame(grid, bg=theme.BG_PANEL)
            line.grid(row=row, column=column, sticky="w", padx=(0, 28), pady=2)
            enabled = tk.BooleanVar(value=bool(color.get("enabled")))
            tk.Checkbutton(line, variable=enabled, bg=theme.BG_PANEL, activebackground=theme.BG_PANEL,
                           selectcolor=theme.BG_CARD, fg=theme.FG_TEXT).pack(side=tk.LEFT)
            swatch = tk.Canvas(line, width=24, height=24, bg=theme.BG_PANEL, highlightthickness=0)
            swatch.create_oval(2, 2, 22, 22, fill=color["hex"], outline="#ffffff")
            swatch.pack(side=tk.LEFT, padx=(2, 8))
            tk.Label(line, text=color["name"], width=16, anchor="w", bg=theme.BG_PANEL, fg=theme.FG_TEXT,
                     font=theme.font(10)).pack(side=tk.LEFT)
            stock = ttk.Entry(line, style="Dark.TEntry", width=8, justify="right")
            if color.get("stock") is not None:
                stock.insert(0, str(color["stock"]))
            stock.pack(side=tk.LEFT)
            self.rows.append((color, enabled, stock))

        bottom = tk.Frame(self, bg=theme.BG_PANEL)
        bottom.pack(fill=tk.X, pady=(16, 0))
        PillButton(bottom, "Salvar", command=self._save, icon="check", variant="primary",
                   width=150, height=40, bg=theme.BG_PANEL).pack(side=tk.RIGHT)
        PillButton(bottom, "Cancelar", command=self.destroy, variant="ghost",
                   width=130, height=40, bg=theme.BG_PANEL).pack(side=tk.RIGHT, padx=8)
        self.bind("<Escape>", lambda e: self.destroy())
        self.after(50, self._grab)

    def _grab(self):
        try:
            self.lift()
            self.grab_set()
        except tk.TclError:
            pass

    def _apply_preset(self, _event=None):
        chosen = set(mosaic.PRESETS.get(self.preset.get(), []))
        for color, enabled, _stock in self.rows:
            enabled.set(color["id"] in chosen)

    def _save(self):
        for color, enabled, entry in self.rows:
            text = entry.get().strip()
            if text and not text.isdigit():
                messagebox.showerror("Estoque", f"Estoque de '{color['name']}' precisa ser um número inteiro.",
                                     parent=self)
                return
            color["enabled"] = enabled.get()
            color["stock"] = int(text) if text else None
        if len(mosaic.usable_colors(self.palette)) < 2:
            messagebox.showerror("Cores", "Ligue pelo menos 2 cores com estoque.", parent=self)
            return
        mosaic.save_palette(self.palette)
        if self.on_saved:
            self.on_saved()
        self.destroy()
