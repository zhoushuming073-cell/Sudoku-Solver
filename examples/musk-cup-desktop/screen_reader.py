"""Select a rectangle on the primary screen and read it with local OCR."""
from __future__ import annotations

import ctypes
import sys
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from typing import Callable

from PIL import Image, ImageGrab, ImageTk


Box = tuple[int, int, int, int]


def enable_dpi_awareness() -> None:
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        if not user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
            user32.SetProcessDPIAware()


@dataclass(frozen=True)
class Region:
    box: Box
    scale_x: float
    scale_y: float

    def overlaps(self, left: int, top: int, width: int, height: int) -> bool:
        x0, y0, x1, y1 = self.box
        return (left * self.scale_x < x1 and (left + width) * self.scale_x > x0
                and top * self.scale_y < y1 and (top + height) * self.scale_y > y0)


class RegionPicker(tk.Toplevel):
    def __init__(self, root: tk.Tk, callback: Callable[[Region | None], None]):
        image = ImageGrab.grab()
        super().__init__(root)
        self.callback = callback
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        width, height = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{width}x{height}+0+0")
        self.scale_x, self.scale_y = image.width / width, image.height / height
        if image.size != (width, height):
            image = image.resize((width, height), Image.Resampling.BILINEAR)
        self.image = ImageTk.PhotoImage(image, master=self)
        self.canvas = tk.Canvas(self, highlightthickness=0, cursor="crosshair")
        self.canvas.pack(fill="both", expand=True)
        self.canvas.create_image(0, 0, image=self.image, anchor="nw")
        self.canvas.create_rectangle(0, 0, width, 42, fill="#11273b", width=0)
        self.hint = self.canvas.create_text(
            width // 2, 21, text="拖动框选完整题干和选项 · Esc 取消",
            fill="white", font=("Microsoft YaHei UI", 12, "bold"),
        )
        self.anchor = (0, 0)
        self.rectangle = None
        self.canvas.bind("<ButtonPress-1>", self.begin)
        self.canvas.bind("<B1-Motion>", self.drag)
        self.canvas.bind("<ButtonRelease-1>", self.finish)
        self.bind("<Escape>", lambda _event: self.close(None))
        self.wait_visibility()
        self.grab_set()
        self.focus_force()

    def begin(self, event):
        self.anchor = (event.x, event.y)
        if self.rectangle is not None:
            self.canvas.delete(self.rectangle)
        self.rectangle = self.canvas.create_rectangle(
            event.x, event.y, event.x, event.y, outline="#147e74", width=3
        )

    def drag(self, event):
        self.canvas.coords(self.rectangle, *self.anchor, event.x, event.y)

    def finish(self, event):
        left, right = sorted((self.anchor[0], event.x))
        top, bottom = sorted((self.anchor[1], event.y))
        left, top = max(left, 0), max(top, 0)
        right = min(right, self.canvas.winfo_width())
        bottom = min(bottom, self.canvas.winfo_height())
        if right - left < 70 or bottom - top < 25:
            self.canvas.itemconfigure(self.hint, text="区域太小，请重新拖动 · Esc 取消")
            return
        box = (round(left * self.scale_x), round(top * self.scale_y),
               round(right * self.scale_x), round(bottom * self.scale_y))
        self.close(Region(box, self.scale_x, self.scale_y))

    def close(self, region):
        self.grab_release()
        self.destroy()
        self.callback(region)


class OCR:
    def __init__(self):
        self.engine = None
        self.lock = threading.Lock()

    def read(self, image: Image.Image) -> str:
        import numpy as np

        with self.lock:
            if self.engine is None:
                from rapidocr import RapidOCR
                self.engine = RapidOCR(params={
                    "EngineConfig.onnxruntime.intra_op_num_threads": 2,
                    "EngineConfig.onnxruntime.inter_op_num_threads": 1,
                })
            # OpenCV arrays use BGR, whereas ImageGrab uses RGB.
            pixels = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
            result = self.engine(pixels, use_cls=False)
        return "\n".join(text.strip() for text in result.txts or () if text.strip())


def watch(region: Region, reader: OCR, stopped: threading.Event, blocked: threading.Event,
          refresh: threading.Event, emit: Callable[[str, str], None]) -> None:
    last_frame = None
    last_read = None
    changing_since = None
    reading = False
    while not stopped.is_set():
        if blocked.is_set():
            last_frame = last_read = changing_since = None
            if stopped.wait(0.3):
                return
            continue
        forced = refresh.is_set()
        if forced:
            refresh.clear()
        try:
            image = ImageGrab.grab(bbox=region.box)
            frame = image.tobytes()
            if frame != last_read or forced:
                now = time.monotonic()
                if changing_since is None:
                    changing_since = now
                if forced or frame == last_frame or now - changing_since >= 1.15:
                    if not reading:
                        emit("reading", "")
                    reading = True
                    text = reader.read(image)
                    if not blocked.is_set() and not stopped.is_set():
                        emit("text", text)
                    last_read = frame
                    changing_since = None
                    reading = False
                elif not reading:
                    emit("reading", "")
                    reading = True
            elif reading:
                # A brief hover or repaint reverted to the previously read frame.
                emit("stable", "")
                changing_since = None
                reading = False
            last_frame = frame
        except Exception as exc:
            if not stopped.is_set():
                emit("error", str(exc))
            return
        if stopped.wait(0.36):
            return
