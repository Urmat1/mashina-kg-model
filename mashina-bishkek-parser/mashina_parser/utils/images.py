"""Image inspection: real size + a perceptual hash, computed once at download time.

mashina.kg serves each photo in three fixed variants and an MD5-like ``hash``
that identifies the *upload*, not the picture — the same car re-uploaded by a
dealer gets a new hash.  A perceptual **difference hash** (dHash) survives
re-encoding and resizing, so it is what actually finds re-posted cars across ads.
It costs a few milliseconds per image with Pillow and needs no extra dependency.
"""

from __future__ import annotations

from io import BytesIO


def inspect_image(data: bytes) -> tuple[int | None, int | None, str | None]:
    """Return ``(width, height, dhash_hex)``; ``(None, None, None)`` if undecodable."""
    try:
        from PIL import Image

        with Image.open(BytesIO(data)) as im:
            width, height = im.size
            return width, height, _dhash(im)
    except Exception:
        return None, None, None


def _dhash(im, size: int = 8) -> str:
    """64-bit difference hash as 16 hex chars: compare horizontally adjacent pixels
    of a (size+1)×size greyscale thumbnail."""
    from PIL import Image

    small = im.convert("L").resize((size + 1, size), Image.Resampling.LANCZOS)
    px = list(small.getdata())
    bits = 0
    for row in range(size):
        for col in range(size):
            left = px[row * (size + 1) + col]
            right = px[row * (size + 1) + col + 1]
            bits = (bits << 1) | (1 if left > right else 0)
    return f"{bits:0{size * size // 4}x}"


def hamming(a: str, b: str) -> int:
    """Bit distance between two hex hashes — ≤ 10 of 64 usually means 'same photo'."""
    return bin(int(a, 16) ^ int(b, 16)).count("1")
