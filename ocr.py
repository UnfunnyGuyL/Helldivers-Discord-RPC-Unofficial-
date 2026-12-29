"""Small text reader: finds lines of text in a picture and reads them.

Uses two ONNX models from the PaddleOCR project, one processor thread, and
lets that thread sleep whenever it has nothing to do.
"""
from pathlib import Path

import numpy as np
import onnxruntime as ort
from PIL import Image

LINE = 48           # line height the reading model expects
MAX_LINES = 40      # only the largest lines on a busy screen


def session(path):
    o = ort.SessionOptions()
    o.intra_op_num_threads = 1
    o.inter_op_num_threads = 1
    o.enable_cpu_mem_arena = False
    o.add_session_config_entry("session.intra_op.allow_spinning", "0")
    o.log_severity_level = 3
    return ort.InferenceSession(str(path), o, providers=["CPUExecutionProvider"])


def to_input(image):
    a = np.asarray(image, dtype=np.float32)[:, :, ::-1]         # the models want BGR
    return ((a / 127.5) - 1).transpose(2, 0, 1)[None]


def blobs(mask):
    """Boxes (x0, y0, x1, y1) around the connected areas of a yes/no picture."""
    padded = np.zeros((mask.shape[0], mask.shape[1] + 2), np.int8)
    padded[:, 1:-1] = mask
    step = np.diff(padded, axis=1)
    rows, starts = np.nonzero(step == 1)
    ends = np.nonzero(step == -1)[1]
    parent = list(range(len(rows)))

    def root(i):
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    runs = list(zip(rows.tolist(), starts.tolist(), ends.tolist()))
    first = 0
    for i, (y, x0, x1) in enumerate(runs):
        while runs[first][0] < y - 1:
            first += 1
        j = first
        while j < i and runs[j][0] < y:
            if runs[j][1] < x1 and runs[j][2] > x0:
                parent[root(i)] = root(j)
            j += 1
    boxes = {}
    for i, (y, x0, x1) in enumerate(runs):
        b = boxes.setdefault(root(i), [x0, y, x1, y + 1])
        b[0], b[1], b[2], b[3] = min(b[0], x0), min(b[1], y), max(b[2], x1), max(b[3], y + 1)
    return list(boxes.values())


class Reader:
    def __init__(self, folder):
        self.finder = session(Path(folder) / "find_text.onnx")
        self.reader = session(Path(folder) / "read_text.onnx")
        self.chars = self.reader.get_modelmeta().custom_metadata_map["chars"]
        self.find_in = self.finder.get_inputs()[0].name
        self.read_in = self.reader.get_inputs()[0].name

    def find(self, image, width):
        w = round(width / 32) * 32
        h = max(32, round(image.height * width / image.width / 32) * 32)
        small = image.resize((w, h), Image.Resampling.BILINEAR, reducing_gap=2.0)
        heat = self.finder.run(None, {self.find_in: to_input(small)})[0][0, 0]
        half = heat.reshape(h // 2, 2, w // 2, 2).max(axis=(1, 3))
        sx, sy = image.width / (w // 2), image.height / (h // 2)
        out = []
        for x0, y0, x1, y1 in blobs(half > 0.3):
            bw, bh = x1 - x0, y1 - y0
            if bw < 4 or bh < 2 or bw < bh or half[y0:y1, x0:x1].mean() < 0.4:
                continue
            grow = bw * bh * 1.6 / (2 * (bw + bh))      # the finder marks only the core of a line
            out.append((bw * sx, bh * sy, max(0, int((x0 - grow) * sx)), max(0, int((y0 - grow) * sy)),
                        min(image.width, int((x1 + grow) * sx) + 1),
                        min(image.height, int((y1 + grow) * sy) + 1)))
        out.sort(key=lambda b: -b[1])
        return out[:MAX_LINES]

    def read(self, image):
        w = min(960, max(LINE, round(image.width * LINE / image.height)))
        x = np.zeros((1, 3, LINE, -(-w // 32) * 32), np.float32)
        x[:, :, :, :w] = to_input(image.resize((w, LINE), Image.Resampling.BILINEAR))
        p = self.reader.run(None, {self.read_in: x})[0][0]
        best = p.argmax(1)
        keep = (best != 0) & np.concatenate(([True], best[1:] != best[:-1]))
        if not keep.any():
            return "", 0.0
        return ("".join(self.chars[i - 1] for i in best[keep]).strip(),
                float(p.max(1)[keep].mean()))

    def lines(self, image, width=1280):
        """[(text, height)], with heights as if the screen were 1080 pixels high."""
        scale = 1080 / image.height
        out = []
        for wide, high, *box in self.find(image, width):
            text, score = self.read(image.crop(box))
            if len(text) > 1 and score >= 0.6:
                # Letter width is a steadier guide to text size than the rough box height.
                letter = 1.6 * wide / len(text)
                out.append((text, (letter * letter * high) ** (1 / 3) * scale))
        return out
