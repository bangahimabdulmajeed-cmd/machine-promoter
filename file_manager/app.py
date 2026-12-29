from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from file_manager.organizer import (
    MoveSuggestion,
    history_path,
    move_suggestions,
    standard_roots,
    suggest_moves,
    undo_last_batch,
)


class FileManagerApp:
    COLORS = {
        "background": "#11151b",
        "panel": "#1b222c",
        "panel_alt": "#222c38",
        "text": "#e9eef5",
        "muted": "#9baabd",
        "accent": "#55d6be",
    }
    REFRESH_MS = 30_000

    def __init__(self, root: tk.Tk) -> None:
        self.root = root
        self.root.title("AMBY File Manager")
        self.root.geometry("1120x680")
        self.root.minsize(850, 500)
        self.root.configure(bg=self.COLORS["background"])
        self.roots = standard_roots()
        self.suggestions: dict[str, MoveSuggestion] = {}
        self.auto_move_enabled = True
        self._configure_style()
        self._build_layout()
        self.refresh()
        self.root.after(self.REFRESH_MS, self._scheduled_refresh)

    def _configure_style(self) -> None:
        style = ttk.Style(self.root)
        style.theme_use("clam")
        style.configure(
            ".",
            background=self.COLORS["panel"],
            foreground=self.COLORS["text"],
            fieldbackground=self.COLORS["panel_alt"],
            bordercolor="#354252",
            font=("Segoe UI", 9),
        )
        style.configure("TFrame", background=self.COLORS["background"])
        style.configure("Panel.TFrame", background=self.COLORS["panel"])
        style.configure(
            "Title.TLabel",
            background=self.COLORS["background"],
            foreground=self.COLORS["text"],
            font=("Segoe UI Semibold", 20),
        )
        style.configure(
            "Muted.TLabel",
            background=self.COLORS["panel"],
            foreground=self.COLORS["muted"],
        )
        style.configure(
            "Accent.TButton",
            background=self.COLORS["accent"],
            foreground="#10201e",
            padding=(10, 7),
        )
        style.map("Accent.TButton", background=[("active", "#79e5d0")])
        style.configure(
            "Treeview",
            background=self.COLORS["panel_alt"],
            fieldbackground=self.COLORS["panel_alt"],
            foreground=self.COLORS["text"],
            rowheight=27,
        )
        style.configure(
            "Treeview.Heading",
            background=self.COLORS["panel"],
            foreground=self.COLORS["muted"],
        )

    def _build_layout(self) -> None:
        shell = ttk.Frame(self.root, padding=18)
        shell.pack(fill="both", expand=True)
        shell.columnconfigure(0, weight=1)
        shell.rowconfigure(2, weight=1)

        header = ttk.Frame(shell)
        header.grid(row=0, column=0, sticky="ew", pady=(0, 14))
        header.columnconfigure(1, weight=1)
        ttk.Label(header, text="AMBY", style="Title.TLabel").grid(row=0, column=0)
        ttk.Label(
            header,
            text=" FILE MANAGER",
            style="Title.TLabel",
            foreground=self.COLORS["accent"],
        ).grid(row=0, column=1, sticky="w")
        ttk.Button(header, text="Rescan now", command=self.refresh).grid(row=0, column=2)

        info = ttk.Frame(shell, style="Panel.TFrame", padding=(14, 11))
        info.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        ttk.Label(
            info,
            text=(
                "Auto-organizing every 30 seconds. Visible files directly inside "
                "your standard folders move into Sorted by type; subfolders are left alone."
            ),
            style="Muted.TLabel",
            wraplength=1000,
        ).pack(anchor="w")

        content = ttk.Frame(shell)
        content.grid(row=2, column=0, sticky="nsew")
        content.columnconfigure(1, weight=1)
        content.rowconfigure(0, weight=1)

        folders = ttk.Frame(content, style="Panel.TFrame", padding=14)
        folders.grid(row=0, column=0, sticky="ns", padx=(0, 12))
        ttk.Label(folders, text="WATCHED FOLDERS").pack(anchor="w", pady=(0, 10))
        self.folder_list = tk.Listbox(
            folders,
            width=25,
            bg=self.COLORS["panel_alt"],
            fg=self.COLORS["text"],
            selectbackground="#28524d",
            relief="flat",
            highlightthickness=0,
            activestyle="none",
        )
        self.folder_list.pack(fill="both", expand=True)
        for label, path in self.roots:
            self.folder_list.insert("end", f"{label}\n{path}")
        if not self.roots:
            self.folder_list.insert("end", "No standard folders found")

        review = ttk.Frame(content, style="Panel.TFrame", padding=14)
        review.grid(row=0, column=1, sticky="nsew")
        review.columnconfigure(0, weight=1)
        review.rowconfigure(1, weight=1)
        top = ttk.Frame(review, style="Panel.TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 9))
        top.columnconfigure(0, weight=1)
        self.count_label = ttk.Label(top, text="Suggested moves", style="Muted.TLabel")
        self.count_label.grid(row=0, column=0, sticky="w")
        ttk.Button(top, text="Undo last batch", command=self.undo).grid(row=0, column=1)

        self.tree = ttk.Treeview(
            review,
            columns=("folder", "category", "file", "destination"),
            show="headings",
            selectmode="extended",
        )
        for column, heading, width in (
            ("folder", "FROM FOLDER", 105),
            ("category", "TYPE", 90),
            ("file", "FILE", 220),
            ("destination", "PREVIEW DESTINATION", 390),
        ):
            self.tree.heading(column, text=heading)
            self.tree.column(column, width=width, minwidth=70, anchor="w")
        self.tree.grid(row=1, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(review, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=1, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

        actions = ttk.Frame(review, style="Panel.TFrame")
        actions.grid(row=2, column=0, sticky="ew", pady=(10, 0))
        actions.columnconfigure(0, weight=1)
        ttk.Label(
            actions,
            text="Automatic organization is on. Use Undo last batch to reverse the latest moves.",
            style="Muted.TLabel",
            wraplength=480,
        ).grid(row=0, column=0, sticky="w")
        self.status = ttk.Label(shell, text="", style="Muted.TLabel")
        self.status.grid(row=3, column=0, sticky="ew", pady=(11, 0))

    def _scheduled_refresh(self) -> None:
        if self.root.winfo_exists():
            self.refresh()
            self.root.after(self.REFRESH_MS, self._scheduled_refresh)

    def refresh(self) -> None:
        try:
            suggestions = suggest_moves(self.roots)
        except OSError as error:
            messagebox.showerror("Scan failed", str(error), parent=self.root)
            return
        moved = 0
        errors: list[str] = []
        if self.auto_move_enabled and suggestions:
            try:
                moved, errors = move_suggestions(suggestions)
            except (OSError, RuntimeError) as error:
                errors.append(str(error))
            try:
                suggestions = suggest_moves(self.roots)
            except OSError as error:
                errors.append(f"Could not refresh the preview: {error}")
        self.suggestions.clear()
        self.tree.delete(*self.tree.get_children())
        for suggestion in suggestions:
            key = str(suggestion.source)
            self.suggestions[key] = suggestion
            self.tree.insert(
                "",
                "end",
                iid=key,
                values=(
                    suggestion.root_label,
                    suggestion.category,
                    suggestion.source.name,
                    str(suggestion.destination),
                ),
            )
        self.count_label.configure(text=f"{len(suggestions)} suggestions")
        status = f"Move history: {history_path()} • refreshed just now"
        if moved:
            status = f"Automatically moved {moved} file(s). • {status}"
        if errors:
            status = f"Auto-organizing encountered {len(errors)} issue(s): {errors[0]} • {status}"
        self.status.configure(text=status)

    def undo(self) -> None:
        try:
            restored, errors = undo_last_batch()
        except (OSError, RuntimeError, KeyError, TypeError) as error:
            messagebox.showerror("Undo failed", str(error), parent=self.root)
            return
        self.refresh()
        if errors:
            messagebox.showwarning(
                "Undo finished with issues",
                f"Restored {restored} file(s).\n\n" + "\n".join(errors[:8]),
                parent=self.root,
            )
        elif restored:
            messagebox.showinfo("Undo complete", f"Restored {restored} file(s).", parent=self.root)
        else:
            messagebox.showinfo("Nothing to undo", "There is no move batch to undo.", parent=self.root)


def main() -> None:
    root = tk.Tk()
    FileManagerApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
