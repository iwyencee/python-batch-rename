"""Tkinter interface for planning and applying filename changes."""

from __future__ import annotations

import re
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from renamer import BatchError, Change, Rules, apply_batch, build_preview

BACKGROUND = "#EFF4F8"
INK = "#122638"
MUTED = "#475E71"
ACCENT = "#11604E"
CASE_OPTIONS = {"Без изменений": "keep", "нижний регистр": "lower", "ВЕРХНИЙ РЕГИСТР": "upper"}


class RenameWindow:
    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.folder: Path | None = None
        self.plan: tuple[Change, ...] = ()
        self.last_batch: tuple[Change, ...] = ()
        self.folder_label = tk.StringVar(value="Папка не выбрана")
        self.status = tk.StringVar(value="Выберите папку, чтобы начать.")
        self.extension = tk.StringVar()
        self.find = tk.StringVar()
        self.replace = tk.StringVar()
        self.prefix = tk.StringVar()
        self.suffix = tk.StringVar()
        self.case = tk.StringVar(value="Без изменений")
        self.number = tk.BooleanVar()
        self.start = tk.StringVar(value="1")
        self.width = tk.StringVar(value="3")
        self._layout()
        for value in (
            self.extension, self.find, self.replace, self.prefix, self.suffix,
            self.case, self.number, self.start, self.width,
        ):
            value.trace_add("write", self._invalidate)
        root.bind("<Control-o>", lambda _: self.pick_folder())
        root.bind("<F5>", lambda _: self.preview())

    def _layout(self) -> None:
        self.root.title("Пакетное переименование")
        self.root.geometry("940x670")
        self.root.minsize(720, 585)
        self.root.configure(background=BACKGROUND)

        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure("TFrame", background=BACKGROUND)
        style.configure("TLabel", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 24, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED)
        style.configure("TLabelframe", background=BACKGROUND, bordercolor="#C3D0DB")
        style.configure("TLabelframe.Label", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10, "bold"))
        style.configure("TCheckbutton", background=BACKGROUND, foreground=INK, font=("Segoe UI", 10))
        style.configure("TButton", padding=(13, 7), font=("Segoe UI", 10))
        style.configure("Accent.TButton", background=ACCENT, foreground="white")
        style.map("Accent.TButton", background=[("disabled", "#DDE5EB"), ("active", "#0C4B3D")],
                  foreground=[("disabled", "#586D7D")])
        style.configure("Treeview", rowheight=29, font=("Segoe UI", 10), fieldbackground="white")
        style.configure("Treeview.Heading", font=("Segoe UI", 10, "bold"), padding=(7, 5))

        page = ttk.Frame(self.root, padding=(22, 16, 22, 13))
        page.pack(expand=True, fill="both")
        page.columnconfigure(0, weight=1)
        page.rowconfigure(4, weight=1)
        ttk.Label(page, text="Пакетное переименование", style="Title.TLabel").grid(row=0, sticky="w")

        folder_bar = ttk.Frame(page)
        folder_bar.grid(row=1, sticky="ew", pady=(10, 12))
        folder_bar.columnconfigure(1, weight=1)
        ttk.Button(folder_bar, text="Выбрать папку…", command=self.pick_folder).grid(row=0, column=0)
        ttk.Label(folder_bar, textvariable=self.folder_label, style="Muted.TLabel", width=1).grid(
            row=0, column=1, padx=(12, 0), sticky="ew"
        )

        fields = ttk.Labelframe(page, text="Правила именования", padding=(12, 7, 12, 11))
        fields.grid(row=2, sticky="ew")
        for column in range(3):
            fields.columnconfigure(column, weight=1, uniform="input")
        self._field(fields, "Что найти", self.find, 0, 0)
        self._field(fields, "На что заменить", self.replace, 0, 1)
        self._field(fields, "Расширения (jpg, png)", self.extension, 0, 2)
        self._field(fields, "Добавить в начало", self.prefix, 2, 0)
        self._field(fields, "Добавить в конец", self.suffix, 2, 1)
        ttk.Label(fields, text="Регистр имени").grid(row=2, column=2, sticky="w", pady=(6, 3))
        ttk.Combobox(fields, textvariable=self.case, values=list(CASE_OPTIONS), state="readonly", width=1).grid(
            row=3, column=2, sticky="ew"
        )

        numbering = ttk.Frame(fields)
        numbering.grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))
        ttk.Checkbutton(numbering, text="Добавить номер", variable=self.number, command=self._number_state).pack(side="left")
        ttk.Label(numbering, text="Начать с").pack(side="left", padx=(14, 5))
        self.start_field = ttk.Spinbox(numbering, from_=0, to=999999, textvariable=self.start, width=6)
        self.start_field.pack(side="left")
        ttk.Label(numbering, text="Минимум цифр").pack(side="left", padx=(14, 5))
        self.width_field = ttk.Spinbox(numbering, from_=1, to=9, textvariable=self.width, width=4)
        self.width_field.pack(side="left")
        self._number_state()

        toolbar = ttk.Frame(page)
        toolbar.grid(row=3, sticky="ew", pady=(12, 8))
        ttk.Button(toolbar, text="Предпросмотр", command=self.preview).pack(side="left")
        self.apply_button = ttk.Button(toolbar, text="Переименовать", style="Accent.TButton", command=self.apply)
        self.apply_button.pack(side="left", padx=(8, 0))
        self.apply_button.state(["disabled"])
        self.undo_button = ttk.Button(toolbar, text="Отменить последнее", command=self.undo)
        self.undo_button.pack(side="right")
        self.undo_button.state(["disabled"])

        table = ttk.Frame(page)
        table.grid(row=4, sticky="nsew")
        table.columnconfigure(0, weight=1)
        table.rowconfigure(0, weight=1)
        self.tree = ttk.Treeview(table, columns=("before", "after", "status"), show="headings", selectmode="browse")
        for column, title, size in (
            ("before", "Исходное имя", 300), ("after", "Новое имя", 300), ("status", "Результат", 175),
        ):
            self.tree.heading(column, text=title, anchor="w")
            self.tree.column(column, width=size, minwidth=120, stretch=column != "status")
        self.tree.tag_configure("problem", background="#FCE9E5", foreground="#862C21")
        self.tree.tag_configure("alternate", background="#F5F8FA")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(table, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        ttk.Label(page, textvariable=self.status, style="Muted.TLabel", wraplength=670).grid(
            row=5, sticky="w", pady=(9, 0)
        )

    @staticmethod
    def _field(parent: ttk.Labelframe, label: str, value: tk.StringVar, row: int, column: int) -> None:
        pad = (0, 10) if column < 2 else 0
        ttk.Label(parent, text=label).grid(row=row, column=column, sticky="w", padx=pad, pady=(6, 3))
        ttk.Entry(parent, textvariable=value, width=1).grid(row=row + 1, column=column, sticky="ew", padx=pad)

    def _number_state(self) -> None:
        state = "!disabled" if self.number.get() else "disabled"
        self.start_field.state([state])
        self.width_field.state([state])

    def _invalidate(self, *_: str) -> None:
        self.plan = ()
        self.apply_button.state(["disabled"])
        rows = self.tree.get_children()
        if rows:
            self.tree.delete(*rows)
        self.status.set("Сформируйте предпросмотр." if self.folder else "Выберите папку, чтобы начать.")

    def pick_folder(self) -> None:
        selected = filedialog.askdirectory(parent=self.root, initialdir=self.folder or Path.home())
        if selected:
            self.folder = Path(selected)
            self.folder_label.set(str(self.folder))
            self._invalidate()

    def _rules(self) -> Rules:
        start, width = None, 3
        if self.number.get():
            try:
                start, width = int(self.start.get()), int(self.width.get())
            except ValueError:
                raise ValueError("Укажите целые числа для нумерации.") from None
            if not (0 <= start <= 999999 and 1 <= width <= 9):
                raise ValueError("Начальный номер: от 0 до 999999. Минимум цифр: от 1 до 9.")
        return Rules(self.find.get(), self.replace.get(), self.prefix.get(), self.suffix.get(),
                     CASE_OPTIONS[self.case.get()], start, width)

    def preview(self) -> None:
        self._invalidate()
        if self.folder is None:
            return
        extensions = frozenset(
            f".{part.lstrip('.').casefold()}" for part in re.split(r"[,;\s]+", self.extension.get())
            if part.lstrip(".")
        )
        try:
            rows = build_preview(self.folder, extensions, self._rules())
        except (OSError, ValueError) as error:
            messagebox.showerror("Ошибка предпросмотра", str(error), parent=self.root)
            return

        changes = []
        errors = 0
        for index, row in enumerate(rows):
            before, after = row.change.source.name, row.proposed_name
            label = "Без изменений"
            tag = "alternate" if index % 2 else ""
            if row.problem:
                label, tag = row.problem, "problem"
                errors += 1
            elif before != after:
                label = "Готово"
                changes.append(row.change)
            self.tree.insert("", "end", values=(before, after, label), tags=(tag,) if tag else ())
        self.status.set(f"Файлов в выборке: {len(rows)} · Готово к переименованию: {len(changes)} · Ошибок: {errors}")
        if changes and not errors:
            self.plan = tuple(changes)
            self.apply_button.state(["!disabled"])

    def _update_undo(self) -> None:
        self.undo_button.state(["!disabled" if self.last_batch else "disabled"])

    def apply(self) -> None:
        plan = self.plan
        if not plan or not messagebox.askyesno(
            "Переименование", f"Переименовать файлы по предпросмотру?\nФайлов: {len(plan)}", parent=self.root
        ):
            return
        self._invalidate()
        try:
            apply_batch(plan)
        except OSError as error:
            if isinstance(error, BatchError) and error.remaining:
                self.last_batch = error.remaining
            self._update_undo()
            self._show_failure(error)
            return
        self.last_batch = plan
        self._update_undo()
        self.status.set(f"Переименовано файлов: {len(plan)}. Операцию можно отменить до закрытия окна.")

    def undo(self) -> None:
        if not self.last_batch:
            return
        reverse = tuple(change.reverse() for change in reversed(self.last_batch))
        self._invalidate()
        try:
            apply_batch(reverse)
        except OSError as error:
            if isinstance(error, BatchError) and error.remaining:
                restored = {change.target for change in error.remaining}
                self.last_batch = tuple(change for change in self.last_batch if change.source not in restored)
            self._update_undo()
            self._show_failure(error)
            return
        self.last_batch = ()
        self._update_undo()
        self.status.set(f"Восстановлено имён: {len(reverse)}.")

    def _show_failure(self, error: OSError) -> None:
        detail = str(error)
        if isinstance(error, BatchError) and error.remaining:
            remaining = "\n".join(change.target.name for change in error.remaining[:10])
            detail += f"\n\nИзменения остались у файлов ({len(error.remaining)}):\n{remaining}"
        messagebox.showerror("Операция прервана", detail, parent=self.root)


if __name__ == "__main__":
    window = tk.Tk()
    RenameWindow(window)
    window.mainloop()
