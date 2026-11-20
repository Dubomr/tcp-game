"""Timeline graph of the packets: in the window (Tk) and as a PNG (Matplotlib)."""
from __future__ import annotations

import math
import textwrap

XA, XB = 70, 430            # the two vertical time lines
NOTE_X = XB + 30            # remarks on the right, as in the slides
NOTE_CHARS = 50
WIDTH = 850
TOP = 64
ROW = 62                    # minimum height of one row
SLOPE = 28                  # how far an arrow drops on its way across
LINE_H = 15

NAVY = "#00008B"
RED = "#C8102E"
GREY = "#8C8C8C"
BLUE = "#1F3FBF"
ORANGE = "#B35C00"
BLACK = "#111111"

ANGLE = math.degrees(math.atan2(SLOPE, XB - XA))


def _line(x1, y1, x2, y2, color, width=2, dash=False, arrow=False):
    return ("line", x1, y1, x2, y2, color, width, dash, arrow)


def _text(x, y, text, color=BLACK, size=10, bold=False, italic=False,
          anchor="center", angle=0.0):
    return ("text", x, y, text, color, size, bold, italic, anchor, angle)


def _notes(rec):
    """(text, color, bold) remarks for the right-hand column."""
    out = []
    if rec.kind == "PKT":
        if rec.impossible:
            out.append((f"impossible: {rec.impossible}", RED, False))
            out.append(("cancelled", RED, True))
        elif rec.cancelled:
            out.append((rec.note, GREY, False))
            out.append(("cancelled", GREY, True))
        else:
            out.append((rec.note, BLUE, False))
        if rec.result:
            out.append((rec.result, RED, True))
    elif rec.kind == "ERROR":
        out.append((rec.result, RED, True))
    return out


def layout(records, header=True):
    """Turn the records into lines and texts.

    header=False leaves out the A/B titles (the window draws them separately).
    """
    prims = []
    top = TOP if header else 14
    y = top
    for rec in records:
        lines = []
        for text, color, bold in _notes(rec):
            for part in textwrap.wrap(text, NOTE_CHARS) or [""]:
                lines.append((part, color, bold))
        height = max(ROW, len(lines) * LINE_H + 22)

        if rec.kind in ("PKT", "ERROR"):
            from_a = rec.side == "A"
            x1, x2 = (XA, XB) if from_a else (XB, XA)
            y1, y2 = y + 8, y + 8 + SLOPE
            if rec.kind == "ERROR":
                color, dash = NAVY, False
                label, label_color, bold = "ERROR", RED, True
            elif rec.impossible:
                color, dash = RED, False
                label, label_color, bold = str(rec.pkt), RED, True
            elif rec.cancelled:
                color, dash = GREY, True
                label, label_color, bold = str(rec.pkt), GREY, False
            else:
                color, dash = NAVY, False
                label, label_color, bold = str(rec.pkt), BLACK, False
            prims.append(_line(x1, y1, x2, y2, color, 2, dash, True))
            prims.append(_text((x1 + x2) / 2, (y1 + y2) / 2 - 11, label,
                               label_color, 10, bold,
                               angle=-ANGLE if from_a else ANGLE))
            prims.append(_text(x1 - 16 if from_a else x1 + 16, y1,
                               str(rec.num), GREY, 9))
            ny = y + 8 + SLOPE / 2 - (len(lines) - 1) * LINE_H / 2
            for part, color, bold in lines:
                prims.append(_text(NOTE_X, ny, part, color, 9, bold,
                                   anchor="w"))
                ny += LINE_H
        else:
            # time penalty or an information line: a band across the diagram
            color = ORANGE if rec.kind == "TIMEOUT" else GREY
            mid = y + height / 2
            prims.append(_line(XA + 10, mid + 12, XB - 10, mid + 12, color,
                               1, True))
            wrapped = textwrap.wrap(rec.result, 48)
            ty = mid - (len(wrapped) - 1) * LINE_H / 2 - 2
            for part in wrapped:
                prims.append(_text((XA + XB) / 2, ty - 4, part, color, 9,
                                   rec.kind == "TIMEOUT", True))
                ty += LINE_H
            if rec.kind == "TIMEOUT":
                prims.append(_text(NOTE_X, mid, f"{rec.side} −1 point",
                                   ORANGE, 9, True, anchor="w"))
        y += height

    bottom = y + 30
    head = [
        _line(XA, top - 14, XA, bottom - 14, BLACK, 2),
        _line(XB, top - 14, XB, bottom - 14, BLACK, 2),
    ]
    if header:
        head += header_prims()
    return head + prims, bottom


def header_prims(you=""):
    """The titles above the two time lines."""
    names = {"A": "server", "B": "client"}
    if you:
        names[you] += " – you"
    return [
        _text(XA, 20, "A", BLACK, 15, True),
        _text(XB, 20, "B", BLACK, 15, True),
        _text(XA, 40, names["A"], GREY, 8),
        _text(XB, 40, names["B"], GREY, 8),
    ]


# Tk canvas
def draw_header_tk(canvas, you, scale=1.0, font="Segoe UI"):
    _draw_tk(canvas, header_prims(you), 50, scale, font)


def draw_tk(canvas, records, scale=1.0, font="Segoe UI"):
    prims, height = layout(records, header=False)
    _draw_tk(canvas, prims, height, scale, font)


def _draw_tk(canvas, prims, height, scale, font):
    canvas.delete("all")
    for p in prims:
        if p[0] == "line":
            _, x1, y1, x2, y2, color, width, dash, arrow = p
            opts = {"fill": color, "width": width}
            if dash:
                opts["dash"] = (6, 4)
            if arrow:
                opts["arrow"] = "last"
                opts["arrowshape"] = (12 * scale, 14 * scale, 5 * scale)
            canvas.create_line(x1, y1, x2, y2, **opts)
        else:
            _, x, y, text, color, size, bold, italic, anchor, angle = p
            style = " ".join(s for s, on in (("bold", bold), ("italic", italic))
                             if on)
            canvas.create_text(x, y, text=text, fill=color, angle=angle,
                               font=(font, size, style) if style
                               else (font, size), anchor=anchor)
    if scale != 1.0:
        canvas.scale("all", 0, 0, scale, scale)
    canvas.configure(scrollregion=(0, 0, WIDTH * scale, height * scale))


# PNG file
def save_png(records, path, title=""):
    """Write the whole timeline to an image file with Matplotlib."""
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure

    prims, height = layout(records)
    extra = 34 if title else 0
    fig = Figure(figsize=(WIDTH / 100, (height + extra) / 100), dpi=160)
    FigureCanvasAgg(fig)
    ax = fig.add_axes([0, 0, 1, 1])
    ax.set_xlim(0, WIDTH)
    ax.set_ylim(height, -extra)
    ax.axis("off")
    if title:
        ax.text(WIDTH / 2, -extra / 2, title, ha="center", va="center",
                fontsize=11, color=BLACK, fontweight="bold")
    for p in prims:
        if p[0] == "line":
            _, x1, y1, x2, y2, color, width, dash, arrow = p
            style = (0, (5, 3)) if dash else "-"
            if arrow:
                ax.annotate("", xy=(x2, y2), xytext=(x1, y1),
                            arrowprops=dict(arrowstyle="-|>", color=color,
                                            lw=width * 0.8, linestyle=style,
                                            shrinkA=0, shrinkB=0,
                                            mutation_scale=13))
            else:
                ax.plot([x1, x2], [y1, y2], color=color, lw=width * 0.8,
                        linestyle=style, solid_capstyle="butt")
        else:
            _, x, y, text, color, size, bold, italic, anchor, angle = p
            ax.text(x, y, text, color=color, fontsize=size * 0.95,
                    fontweight="bold" if bold else "normal",
                    fontstyle="italic" if italic else "normal",
                    ha="left" if anchor == "w" else "center", va="center",
                    rotation=angle, rotation_mode="anchor")
    fig.savefig(path, facecolor="white")
