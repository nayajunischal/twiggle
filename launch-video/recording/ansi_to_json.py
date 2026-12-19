"""Convert a `tmux capture-pane -e` snapshot into styled lines for the video.

    python3 ansi_to_json.py capture.ansi COLUMNS ROWS > capture.json

Output: {"columns": N, "rows": [[{"text", "bold", "reverse", "fg", "bg"}, ...], ...]}
Needs the pyte terminal emulator (pip install pyte).
"""

import json
import sys

import pyte


def spans(line, columns):
    out = []
    for x in range(columns):
        char = line[x]
        style = {"bold": char.bold, "reverse": char.reverse, "fg": char.fg, "bg": char.bg}
        if out and all(out[-1][k] == v for k, v in style.items()):
            out[-1]["text"] += char.data
        else:
            out.append({"text": char.data, **style})
    return out


def main():
    path, columns, rows = sys.argv[1], int(sys.argv[2]), int(sys.argv[3])
    screen = pyte.Screen(columns, rows)
    stream = pyte.Stream(screen)
    with open(path, encoding="utf-8") as handle:
        stream.feed(handle.read().rstrip("\n").replace("\n", "\x1b[0m\r\n"))
    lines = [spans(screen.buffer[y], columns) for y in range(rows)]
    json.dump({"columns": columns, "rows": lines}, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    main()
