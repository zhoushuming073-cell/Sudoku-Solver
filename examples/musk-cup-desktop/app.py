"""Tk desktop question search."""
from __future__ import annotations

import argparse
import os
import queue
import threading
import tkinter as tk
from pathlib import Path
from tkinter import messagebox, ttk

from deepseek import DEFAULT_MODEL, ask
from question_bank import LETTERS, QuestionBank, SearchResult
from screen_reader import OCR, Region, RegionPicker, enable_dpi_awareness, watch


BASE = Path(__file__).resolve().parent
BG = "#eff4f6"
INK = "#183247"
MUTED = "#415e72"
GREEN = "#086a64"
AMBER = "#8b4d17"
FONT = "Microsoft YaHei UI"


def replace_text(widget: tk.Text, content: str, readonly: bool = False) -> None:
    widget.configure(state="normal")
    widget.delete("1.0", "end")
    widget.insert("1.0", content)
    widget.edit_modified(False)
    if readonly:
        widget.configure(state="disabled")


def text_panel(parent: ttk.Frame, height: int) -> tk.Text:
    holder = ttk.Frame(parent)
    holder.pack(fill="both", expand=True)
    text = tk.Text(
        holder, wrap="word", height=height, font=(FONT, 10), padx=9, pady=8,
        foreground=INK, relief="flat", highlightthickness=1,
        highlightbackground="#c5d3da", highlightcolor=GREEN,
    )
    bar = ttk.Scrollbar(holder, command=text.yview)
    text.configure(yscrollcommand=bar.set)
    bar.pack(side="right", fill="y")
    text.pack(side="left", fill="both", expand=True)
    return text


class SearchApp(tk.Tk):
    def __init__(self, bank: QuestionBank):
        super().__init__()
        self.bank = bank
        self.title("马斯克杯 · 桌面搜题")
        self.configure(bg=BG)
        self.attributes("-topmost", True)
        self.minsize(382, 465)
        height = max(480, min(665, self.winfo_screenheight() - 90))
        self.geometry(f"475x{height}+{max(0, self.winfo_screenwidth()-505)}+30")

        self.events = queue.SimpleQueue()
        self.reader = OCR()
        self.region: Region | None = None
        self.run_id = 0
        self.stop_signal: threading.Event | None = None
        self.refresh = threading.Event()
        self.blocked = threading.Event()
        self.last_ocr = None
        self.reading = False
        self.result: SearchResult | None = None
        self.key = os.environ.get("DEEPSEEK_API_KEY", "").strip()
        self.model = os.environ.get("DEEPSEEK_MODEL", "").strip() or DEFAULT_MODEL
        self.ai_id = 0
        self.ai_busy = False
        self.settings_window = None

        self.build()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.after(90, self.poll)

    def build(self):
        style = ttk.Style(self)
        style.theme_use("clam")
        style.configure("TFrame", background=BG)
        style.configure("TLabel", background=BG, foreground=INK, font=(FONT, 10))
        style.configure("Title.TLabel", font=(FONT, 20, "bold"))
        style.configure("Muted.TLabel", foreground=MUTED, font=(FONT, 9))
        style.configure("Answer.TLabel", foreground=GREEN, font=(FONT, 14, "bold"))
        style.configure("Review.TLabel", foreground=AMBER, font=(FONT, 11, "bold"))
        style.configure("TButton", padding=(9, 6), font=(FONT, 9), foreground=INK)
        style.configure("Accent.TButton", background=GREEN, foreground="white")
        style.map("Accent.TButton", background=[
            ("disabled", "#789e9a"), ("active", "#075953")
        ])
        style.configure("TNotebook", background=BG)
        style.configure("TNotebook.Tab", padding=(14, 5), font=(FONT, 9))

        body = ttk.Frame(self, padding=(14, 11, 14, 9))
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="马斯克杯搜题", style="Title.TLabel").pack(anchor="w")
        self.capture_status = tk.StringVar(value=f"本地题库 {len(self.bank.questions):,} 题 · 请框选题目区域")
        ttk.Label(body, textvariable=self.capture_status, style="Muted.TLabel").pack(
            anchor="w", pady=(3, 8)
        )
        actions = ttk.Frame(body)
        actions.pack(fill="x", pady=(0, 9))
        ttk.Button(actions, text="框选区域", style="Accent.TButton", command=self.select_region).pack(side="left")
        self.toggle_button = ttk.Button(actions, text="开始监测", command=self.toggle, state="disabled")
        self.toggle_button.pack(side="left", padx=(5, 0))
        self.rescan_button = ttk.Button(actions, text="重新识别", command=self.rescan, state="disabled")
        self.rescan_button.pack(side="left", padx=(5, 0))
        ttk.Button(actions, text="AI 设置", command=self.configure_ai).pack(side="right")

        panes = ttk.Panedwindow(body, orient="vertical")
        panes.pack(fill="both", expand=True)
        input_area = ttk.Frame(panes)
        output_area = ttk.Frame(panes, padding=(0, 3, 0, 0))
        panes.add(input_area, weight=1)
        panes.add(output_area, weight=2)
        ttk.Label(input_area, text="识别文字 · 可编辑").pack(anchor="w", pady=(0, 3))
        buttons = ttk.Frame(input_area)
        buttons.pack(side="bottom", fill="x", pady=(5, 4))
        ttk.Button(buttons, text="题库搜索", command=self.manual_search).pack(side="left")
        self.ai_button = ttk.Button(buttons, text="AI 搜索", command=self.search_ai, state="disabled")
        self.ai_button.pack(side="left", padx=5)
        self.editor = text_panel(input_area, 5)
        self.editor.bind("<<Modified>>", self.editor_changed)
        self.editor.bind("<Control-Return>", self.manual_search)

        self.tabs = ttk.Notebook(output_area)
        self.tabs.pack(fill="both", expand=True)
        bank_tab = ttk.Frame(self.tabs, padding=8)
        self.ai_tab = ttk.Frame(self.tabs, padding=8)
        self.tabs.add(bank_tab, text="题库结果")
        self.tabs.add(self.ai_tab, text="DeepSeek")
        self.summary = ttk.Label(bank_tab, text="等待题目", style="Muted.TLabel", wraplength=395)
        self.summary.pack(anchor="w", fill="x", pady=(0, 5))
        self.candidates = ttk.Combobox(bank_tab, state="disabled", font=(FONT, 9))
        self.candidates.pack(fill="x", pady=(0, 6))
        self.candidates.bind("<<ComboboxSelected>>", self.show_candidate)
        self.answer_view = text_panel(bank_tab, 5)
        self.answer_view.tag_configure("answer", foreground=GREEN, font=(FONT, 13, "bold"))
        self.answer_view.tag_configure("candidate", foreground=AMBER, font=(FONT, 12, "bold"))
        replace_text(self.answer_view, "", True)
        self.ai_view = text_panel(self.ai_tab, 5)
        replace_text(self.ai_view, "点击「AI 搜索」发送当前编辑框里的题目文字。", True)

    def question_text(self) -> str:
        return self.editor.get("1.0", "end-1c").strip()

    def editor_changed(self, _event=None):
        if not self.editor.edit_modified():
            return
        self.editor.edit_modified(False)
        self.clear_ai()
        self.show_result(None, "文字已修改，点击「题库搜索」更新结果。")
        self.update_ai_button()

    def update_ai_button(self):
        enabled = bool(self.question_text()) and not self.reading and not self.ai_busy
        self.ai_button.configure(state="normal" if enabled else "disabled")

    def select_region(self):
        self.stop()
        self.withdraw()
        self.after(240, self.open_picker)

    def open_picker(self):
        try:
            RegionPicker(self, self.region_selected)
        except (OSError, tk.TclError) as exc:
            self.deiconify()
            self.capture_status.set("框选失败，请重试。")
            messagebox.showerror("无法捕获屏幕", str(exc), parent=self)

    def region_selected(self, region: Region | None):
        self.deiconify()
        if region is None:
            self.capture_status.set("已取消框选。")
            return
        self.region = region
        self.last_ocr = None
        replace_text(self.editor, "")
        self.show_result(None, "等待 OCR")
        self.clear_ai()
        self.update_ai_button()
        self.move_clear_of_region()
        self.toggle_button.configure(state="normal")
        self.rescan_button.configure(state="normal")
        self.after(220, self.start)

    def move_clear_of_region(self):
        self.update_idletasks()
        width, height = self.winfo_width(), self.winfo_height()
        screen_width, screen_height = self.winfo_screenwidth(), self.winfo_screenheight()
        positions = [
            (screen_width-width-22, 30), (12, 30),
            (screen_width-width-22, max(0, screen_height-height-65)),
            (12, max(0, screen_height-height-65)),
        ]
        for x, y in positions:
            if x >= 0 and not self.region.overlaps(x-4, y-4, width+8, height+8):
                self.geometry(f"+{x}+{y}")
                break

    def start(self):
        if self.region is None or self.stop_signal is not None:
            return
        self.run_id += 1
        run_id = self.run_id
        self.stop_signal = threading.Event()
        self.refresh.clear()
        self.check_overlap()
        if not self.blocked.is_set():
            self.capture_status.set("正在监测题目区域")
        self.toggle_button.configure(text="暂停监测")
        thread = threading.Thread(
            target=watch,
            args=(self.region, self.reader, self.stop_signal, self.blocked, self.refresh,
                  lambda event, value: self.events.put((event, run_id, value))),
            daemon=True,
        )
        thread.start()

    def stop(self):
        self.run_id += 1
        if self.stop_signal is not None:
            self.stop_signal.set()
            self.stop_signal = None
        self.reading = False
        self.toggle_button.configure(text="继续监测" if self.region else "开始监测")
        self.update_ai_button()

    def toggle(self):
        if self.stop_signal is None:
            self.start()
        else:
            self.stop()
            self.capture_status.set("监测已暂停")

    def rescan(self):
        if self.stop_signal is None:
            self.start()
        self.refresh.set()

    def check_overlap(self):
        if self.stop_signal is None:
            return
        covered = self.state() == "normal" and self.region.overlaps(
            self.winfo_rootx()-3, self.winfo_rooty()-30,
            self.winfo_width()+6, self.winfo_height()+34,
        )
        if covered or self.settings_window is not None:
            self.blocked.set()
            self.reading = False
            if covered:
                self.capture_status.set("搜题窗口遮住了框选区域，请移开窗口。")
        elif self.blocked.is_set():
            self.blocked.clear()
            self.capture_status.set("正在监测题目区域")

    def poll(self):
        self.check_overlap()
        while True:
            try:
                event, number, payload = self.events.get_nowait()
            except queue.Empty:
                break
            if event == "ai":
                request_text, content = payload
                if number == self.ai_id and request_text == self.question_text():
                    self.ai_busy = False
                    replace_text(self.ai_view, content, True)
            elif number == self.run_id and (event == "error" or not self.blocked.is_set()):
                self.capture_event(event, payload)
        self.update_ai_button()
        self.after(90, self.poll)

    def capture_event(self, event, content):
        if event == "reading":
            self.reading = True
            self.capture_status.set("画面已变化，正在识别…")
            return
        self.reading = False
        if event == "stable":
            self.capture_status.set("正在监测题目区域")
        elif event == "error":
            self.stop()
            self.capture_status.set("识别失败 · 已暂停")
            self.show_result(None, "点击「继续监测」重试。")
            replace_text(self.answer_view, content, True)
        elif event == "text":
            if content == self.last_ocr:
                self.capture_status.set("正在监测题目区域")
                return
            self.last_ocr = content
            replace_text(self.editor, content)
            self.clear_ai()
            if content:
                self.capture_status.set("正在监测 · 已更新题目")
                self.manual_search()
            else:
                self.capture_status.set("区域内未读到文字")
                self.show_result(None, "请确认题目可见，或重新框选。")

    def manual_search(self, _event=None):
        self.show_result(self.bank.search(self.question_text()))
        self.tabs.select(0)
        return "break"

    def show_result(self, result: SearchResult | None, hint: str = ""):
        self.result = result
        self.summary.configure(text=result.status if result else hint, style="Muted.TLabel")
        self.candidates.set("")
        self.candidates.configure(values=(), state="disabled")
        replace_text(self.answer_view, "", True)
        if result and result.matches:
            labels = [f"#{item.question.number} · {item.score:.1f}% · {item.question.category}"
                      for item in result.matches]
            self.candidates.configure(values=labels, state="readonly")
            self.candidates.current(0)
            self.show_candidate()

    def show_candidate(self, _event=None):
        index = self.candidates.current()
        if self.result is None or index < 0:
            return
        match = self.result.matches[index]
        question = match.question
        accepted = self.result.accepted and index == 0
        self.summary.configure(
            style="Answer.TLabel" if accepted else "Review.TLabel",
            text=self.result.status if index == 0 else "候选题 · 请核对题干和选项",
        )
        answer = question.answer
        if match.screen_answer:
            answer_label = f"屏幕选项 {match.screen_answer}"
        else:
            answer_label = f"题库选项 {answer} · 请按内容核对"
        display = [f"{'答案' if accepted else '候选答案'}  {answer_label}",
                   *question.answer_texts, "", f"题库 #{question.number}", question.stem, ""]
        for letter, text in zip(LETTERS, question.options):
            display.append(f"{'✓' if letter in answer else '  '} {letter}. {text}")
        replace_text(self.answer_view, "\n".join(display), True)
        self.answer_view.tag_add("answer" if accepted else "candidate", "1.0", "1.end")

    def configure_ai(self):
        if self.settings_window is not None:
            self.settings_window.lift()
            return
        dialog = tk.Toplevel(self)
        self.settings_window = dialog
        dialog.title("DeepSeek 设置")
        dialog.transient(self)
        dialog.resizable(False, False)
        content = ttk.Frame(dialog, padding=12)
        content.pack(fill="both", expand=True)
        ttk.Label(content, text="API Key（本次运行有效）").pack(anchor="w")
        key_entry = ttk.Entry(content, show="*", width=43)
        key_entry.pack(fill="x", pady=(3, 9))
        key_entry.insert(0, self.key)
        ttk.Label(content, text="模型").pack(anchor="w")
        model_entry = ttk.Entry(content, width=43)
        model_entry.pack(fill="x", pady=(3, 9))
        model_entry.insert(0, self.model)

        def close():
            self.settings_window = None
            dialog.destroy()

        def save(_event=None):
            self.key = key_entry.get().strip()
            self.model = model_entry.get().strip() or DEFAULT_MODEL
            close()

        ttk.Button(content, text="确定", command=save).pack(anchor="e")
        dialog.protocol("WM_DELETE_WINDOW", close)
        dialog.bind("<Escape>", lambda _event: close())
        dialog.bind("<Return>", save)
        dialog.wait_visibility()
        dialog.grab_set()
        key_entry.focus_set()

    def clear_ai(self):
        self.ai_id += 1
        self.ai_busy = False
        replace_text(self.ai_view, "点击「AI 搜索」发送当前编辑框里的题目文字。", True)

    def search_ai(self):
        text = self.question_text()
        if not text or self.reading or self.ai_busy:
            return
        if not self.key:
            self.configure_ai()
            return
        self.ai_id += 1
        request_id = self.ai_id
        key, model = self.key, self.model
        self.ai_busy = True
        self.update_ai_button()
        self.tabs.select(self.ai_tab)
        replace_text(self.ai_view, "正在请求 DeepSeek…", True)

        def request():
            try:
                response = ask(text, key, model)
            except RuntimeError as exc:
                response = str(exc)
            self.events.put(("ai", request_id, (text, response)))

        threading.Thread(target=request, daemon=True).start()

    def close(self):
        self.stop()
        self.destroy()


def main():
    parser = argparse.ArgumentParser(description="马斯克杯桌面搜题")
    parser.add_argument("--bank", type=Path, default=BASE / "question_bank.html")
    args = parser.parse_args()
    enable_dpi_awareness()
    try:
        bank = QuestionBank.from_html(args.bank)
    except (OSError, ValueError) as exc:
        parser.exit(1, f"题库加载失败：{exc}\n")
    SearchApp(bank).mainloop()


if __name__ == "__main__":
    main()
