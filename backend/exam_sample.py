"""An invented Data Structures course page, laid out by week like the university's course site.

Real .pptx and .pdf bytes are built here, so the demo goes through the same reading and
screening path as a student's own files. No real lecturer material is included.
"""
from __future__ import annotations

import io

from pptx import Presentation

COURSE = "CS201"

_STACKS = [
    ("Stacks", ["A stack is a last-in, first-out structure: the element added most recently is removed first.",
                "push adds an element to the top and pop removes the element from the top.",
                "Both push and pop run in O(1) time when the top position is stored."]),
    ("Queues", ["A queue is a first-in, first-out structure: the element that has waited longest leaves first.",
                "enqueue adds at the rear and dequeue removes from the front."]),
    ("Circular queues", ["In an array queue the free cells at the front are wasted after several dequeue operations.",
                         "A circular queue reuses them by computing the next index as (rear + 1) mod capacity."]),
]
_TREES = [
    ("Binary search trees", ["In a binary search tree every key in the left subtree is smaller than the node key.",
                             "An inorder traversal of a binary search tree visits the keys in ascending order."]),
    ("Cost of a search", ["Search follows one path from the root, so its cost is proportional to the height of the tree.",
                          "Inserting keys in sorted order produces a chain and makes search take O(n) time."]),
    ("AVL trees", ["In an AVL tree the heights of the two child subtrees of any node differ by at most one.",
                   "After an insertion the balance is restored with single or double rotations."]),
]
_HEAPS = [
    ["Heaps", "A max heap is a complete binary tree in which every parent is", "greater than or equal to its children.",
     "The largest key is therefore always stored at the root."],
    ["Array representation", "With indexing from zero, the children of the node at index i", "are stored at 2i + 1 and 2i + 2.",
     "No pointers are needed because the tree is complete."],
    ["Heap sort", "Building a heap from n elements takes O(n) time.", "Heap sort then removes the root n times, which gives", "O(n log n) time in the worst case."],
]
# Shows the privacy screen at work. The names and numbers are invented.
_GRADES = [["Quiz 1 results", *[f"90000000{i}  Sample Student {i}  {50 + 7 * i}" for i in range(1, 6)]]]


def make_pptx(slides: list[tuple[str, list[str]]]) -> bytes:
    deck = Presentation()
    for title, bullets in slides:
        slide = deck.slides.add_slide(deck.slide_layouts[1])
        slide.shapes.title.text = title
        slide.placeholders[1].text = "\n".join(bullets)
    out = io.BytesIO()
    deck.save(out)
    return out.getvalue()


def make_pdf(pages: list[list[str]]) -> bytes:
    """Smallest useful text PDF. Latin-1 text only."""
    count = len(pages)
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        f"<< /Type /Pages /Count {count} /Kids [{' '.join(f'{4 + 2 * i} 0 R' for i in range(count))}] >>".encode(),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    for i, lines in enumerate(pages):
        body = b"BT /F1 16 Tf 24 TL 60 480 Td\n"
        for line in lines:
            text = line.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
            body += b"(" + text.encode("latin-1") + b") Tj T*\n"
        body += b"ET"
        objects.append(f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 720 540] /Resources << /Font << /F1 3 0 R >> >> /Contents {5 + 2 * i} 0 R >>".encode())
        objects.append(f"<< /Length {len(body)} >>\nstream\n".encode() + body + b"\nendstream")
    out, offsets = b"%PDF-1.4\n", []
    for number, obj in enumerate(objects, 1):
        offsets.append(len(out))
        out += f"{number} 0 obj\n".encode() + obj + b"\nendobj\n"
    table = "".join(f"{o:010d} 00000 n \n" for o in offsets)
    return out + (f"xref\n0 {len(objects) + 1}\n0000000000 65535 f \n{table}trailer\n"
                  f"<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{len(out)}\n%%EOF\n").encode()


def files() -> list[tuple[int, str, bytes]]:
    trees = make_pptx(_TREES)
    return [
        (1, "Week 1 Stacks and queues.pptx", make_pptx(_STACKS)),
        (2, "Week 2 Trees OLD.pptx", make_pptx(_TREES[:1])),
        (2, "Week 2 Trees.pptx", trees),
        (2, "Week 2 Trees (copy).pptx", trees),
        (3, "Week 3 Heaps.pdf", make_pdf(_HEAPS)),
        (3, "Quiz 1 results.pdf", make_pdf(_GRADES)),
    ]
