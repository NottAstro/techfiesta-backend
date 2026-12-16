"""Public-content images: the structure walk, metadata stripping and the one insert (4.2a CS-2 to CS-5, H-1).

A sponsor logo or speaker photo is untrusted input that the public site will embed. The server never decodes
or resizes it (no Pillow, no native image code, CS-23); it is judged by signature
(`accounts.storage.detect_type`, refusing `pdf`), walked with `struct` and `zlib.crc32`, and **re-serialised
from an allowlist**, so nothing the walk does not name survives: EXIF (GPS), XMP, IPTC, comments, thumbnails,
PNG text chunks, an appended polyglot.

PNG: the chunks kept are IHDR, PLTE, IDAT (all of them adjacent), IEND, tRNS, gAMA, cHRM, sRGB and iCCP, each
with its length and CRC-32 checked. Any other ancillary chunk is dropped; an unknown critical chunk (an
upper-case first letter) is refused, as are IDAT chunks that are not contiguous. Anything after IEND is cut,
not refused.

JPEG: the marker walk resumes after every entropy-coded segment (RSTn and stuffed `FF 00` are handled inside
it), so progressive and multi-scan files are read whole. Kept: SOI; DQT; DHT; DRI; exactly one SOF of type C0,
C1 or C2 (lossless, differential and arithmetic coding are refused, as is a second SOF); every SOS with its
entropy data; APP14 `Adobe` (it fixes the colour model); APP2 only when it starts with `ICC_PROFILE` and a
NUL; EOI. APP0 is rewritten as a minimal JFIF header with no thumbnail (JFXX and any other APP0 is dropped);
when the source has an EXIF orientation other than 1, a minimal APP1 holding only tag 0x0112 is written, so a
phone photo stays upright. Everything after the primary EOI (MPF, gain maps) is cut. Comments and every other
APPn are dropped.

The name is generated (32 hex digits and the extension); the upload's own name and content type are discarded
(FR-DATA-23, AT-SEC-07). No file is written: the bytes go to `ContentImage.data` in the caller's transaction.
"""

from __future__ import annotations

import hashlib
import re
import struct
import uuid
import zlib
from dataclasses import dataclass

from apps.accounts.storage import detect_type

from .models import MAX_IMAGE_BYTES, MAX_IMAGE_SIDE, ContentImage

MAX_BYTES = MAX_IMAGE_BYTES
MAX_BODY_BYTES = MAX_BYTES + MAX_BYTES // 2  # 1.5 MiB: the largest request accepted before the parser runs
GENERATED_NAME = re.compile(r"[0-9a-f]{32}\.(?:jpg|png)")
CONTENT_TYPES = {"png": "image/png", "jpg": "image/jpeg"}

SIZE_MESSAGE = "The image must be at least 1 byte and at most 1 MB."
TYPE_MESSAGE = "Upload a PNG or JPEG image. SVG, GIF, WebP and PDF are not accepted."
DAMAGED_MESSAGE = "The image file is damaged or not supported."
MAX_SCANS = 64  # review H L1: a progressive file has a few scans; more only costs the client
SCANS_MESSAGE = f"The image has more than {MAX_SCANS} scans and is not supported."
DIMENSION_MESSAGE = f"The image must be at most {MAX_IMAGE_SIDE:,} by {MAX_IMAGE_SIDE:,} pixels."
LENGTH_MESSAGE = "The upload is too large, or its size is not stated."


class ImageRefused(ValueError):
    """The upload is refused; `message` is shown against the field (`logo` or `photo`)."""

    def __init__(self, message: str) -> None:
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Checked:
    ext: str  # "png" or "jpg"
    width: int
    height: int
    data: bytes  # the re-serialised, metadata-free image

    @property
    def content_type(self) -> str:
        return CONTENT_TYPES[self.ext]


def check_content_length(raw: str | None) -> None:
    """Step 1: `CONTENT_LENGTH` must be present and at most 1.5 MiB, before the multipart parser runs."""
    if raw is None or not raw.isascii() or not raw.isdigit() or int(raw) > MAX_BODY_BYTES:
        raise ImageRefused(LENGTH_MESSAGE)


def _damaged() -> ImageRefused:
    return ImageRefused(DAMAGED_MESSAGE)


def _side(value: int) -> int:
    """A pixel count: 0 is damaged, above the cap is its own refusal."""
    if value < 1:
        raise _damaged()
    if value > MAX_IMAGE_SIDE:
        raise ImageRefused(DIMENSION_MESSAGE)
    return value


# --- PNG ---------------------------------------------------------------------------------------------------

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PNG_KEPT = frozenset({b"IHDR", b"PLTE", b"IDAT", b"IEND", b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP"})
PNG_ANCILLARY_KEPT = frozenset({b"tRNS", b"gAMA", b"cHRM", b"sRGB", b"iCCP"})
PNG_DEPTHS = {0: {1, 2, 4, 8, 16}, 2: {8, 16}, 3: {1, 2, 4, 8}, 4: {8, 16}, 6: {8, 16}}


def _walk_png(data: bytes) -> tuple[bytes, int, int]:
    out = [PNG_SIGNATURE]
    pos, width, height, colour = len(PNG_SIGNATURE), 0, 0, -1
    first, ended = True, False
    idat = "before"  # before | in | after
    seen: set[bytes] = set()
    while pos < len(data):
        if len(data) - pos < 12:
            raise _damaged()
        length = struct.unpack(">I", data[pos : pos + 4])[0]
        kind = data[pos + 4 : pos + 8]
        end = pos + 8 + length
        if length > 0x7FFFFFFF or end + 4 > len(data) or not kind.isalpha() or not kind.isascii():
            raise _damaged()
        body = data[pos + 8 : end]
        if zlib.crc32(kind + body) != struct.unpack(">I", data[end : end + 4])[0]:
            raise _damaged()
        chunk = data[pos : end + 4]
        pos = end + 4
        if first:
            if kind != b"IHDR" or length != 13:
                raise _damaged()
            width, height = _side(struct.unpack(">I", body[0:4])[0]), _side(struct.unpack(">I", body[4:8])[0])
            depth, colour, method, filtering, interlace = body[8], body[9], body[10], body[11], body[12]
            if depth not in PNG_DEPTHS.get(colour, ()) or method or filtering or interlace not in (0, 1):
                raise _damaged()
            out.append(chunk)
            seen.add(kind)
            first = False
            continue
        if kind == b"IHDR":
            raise _damaged()
        critical = not kind[0] & 0x20  # an upper-case first letter
        if kind not in PNG_KEPT:
            if critical:
                raise _damaged()  # an unknown critical chunk: refused, not dropped
            if idat == "in":
                idat = "after"  # a dropped chunk between two IDATs still splits them
            continue
        if kind == b"IDAT":
            if idat == "after":
                raise _damaged()  # IDAT chunks must be contiguous
            if colour == 3 and b"PLTE" not in seen:
                raise _damaged()
            idat = "in"
            out.append(chunk)
            continue
        if idat == "in":
            idat = "after"
        if kind == b"IEND":
            if length or idat == "before":
                raise _damaged()
            out.append(chunk)
            ended = True
            break  # anything after IEND is cut
        if kind in seen or (kind == b"PLTE" and (idat != "before" or length % 3 or not 3 <= length <= 768)):
            raise _damaged()
        if kind in PNG_ANCILLARY_KEPT and idat != "before":
            continue  # out of order (it must precede IDAT): dropped, harmless
        seen.add(kind)
        out.append(chunk)
    if not ended:
        raise _damaged()
    return b"".join(out), width, height


# --- JPEG --------------------------------------------------------------------------------------------------

SOI, EOI, SOS = 0xD8, 0xD9, 0xDA
SOF_ACCEPTED = frozenset({0xC0, 0xC1, 0xC2})  # baseline, extended sequential, progressive (Huffman)
SOF_REFUSED = frozenset({0xC3, 0xC5, 0xC6, 0xC7, 0xC8, 0xC9, 0xCA, 0xCB, 0xCC, 0xCD, 0xCE, 0xCF})
KEPT_TABLES = frozenset({0xDB, 0xC4, 0xDD})  # DQT, DHT, DRI
DROPPED = frozenset({*range(0xE3, 0xEE), 0xEF, 0xFE, *range(0xF0, 0xFE)})  # APP3-13, APP15, COM, JPGn
REFUSED_MARKERS = frozenset({0xDC, 0xDE, 0xDF})  # DNL, DHP, EXP
JFIF_MINIMAL = b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
ICC_PREFIX = b"ICC_PROFILE\x00"
EXIF_PREFIX = b"Exif\x00\x00"


def exif_orientation(payload: bytes) -> int:
    """The orientation (1 to 8) in an EXIF APP1 payload, or 1 when absent or unreadable. Bounded and total."""
    tiff = payload[len(EXIF_PREFIX) :]
    if len(tiff) < 8 or tiff[:2] not in (b"II", b"MM"):
        return 1
    order = "<" if tiff[:2] == b"II" else ">"
    try:
        if struct.unpack(order + "H", tiff[2:4])[0] != 42:
            return 1
        offset = struct.unpack(order + "I", tiff[4:8])[0]
        if offset + 2 > len(tiff):
            return 1
        entries = min(struct.unpack(order + "H", tiff[offset : offset + 2])[0], 1000)
        for index in range(entries):
            at = offset + 2 + 12 * index
            if at + 12 > len(tiff):
                return 1
            tag, kind, count = struct.unpack(order + "HHI", tiff[at : at + 8])
            if tag == 0x0112 and kind == 3 and count == 1:
                value = struct.unpack(order + "H", tiff[at + 8 : at + 10])[0]
                return value if 1 <= value <= 8 else 1
    except struct.error:
        return 1
    return 1


def exif_segment(orientation: int) -> bytes:
    """A minimal APP1 EXIF segment holding only the orientation tag (0x0112), big-endian."""
    ifd = struct.pack(">HHHIHH", 1, 0x0112, 3, 1, orientation, 0) + b"\x00\x00\x00\x00"
    payload = EXIF_PREFIX + b"MM\x00\x2a\x00\x00\x00\x08" + ifd
    return b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload


def _skip_entropy(data: bytes, pos: int) -> int:
    """The offset of the `FF` that starts the next marker after the entropy-coded data beginning at `pos`.
    `FF 00` (a stuffed byte) and `FF D0`-`FF D7` (restart markers) belong to the data; `FF FF` is fill."""
    i = pos
    while True:
        at = data.find(b"\xff", i)
        if at < 0 or at + 1 >= len(data):
            raise _damaged()  # the data runs to the end of the file: no EOI
        following = data[at + 1]
        if following == 0x00 or 0xD0 <= following <= 0xD7:
            i = at + 2
        elif following == 0xFF:
            i = at + 1
        else:
            if at == pos:
                raise _damaged()  # an empty scan
            return at


def _walk_jpeg(data: bytes) -> tuple[bytes, int, int]:
    if data[:2] != bytes((0xFF, SOI)):
        raise _damaged()
    pos, size = 2, len(data)
    kept: list[bytes] = []
    jfif, exif_seen, orientation = False, False, 1
    width = height = 0
    sof_seen, scans, ended = False, 0, False
    while pos < size:
        if data[pos] != 0xFF:
            raise _damaged()  # a marker was expected
        while pos < size and data[pos] == 0xFF:
            pos += 1  # fill bytes before a marker
        if pos >= size:
            raise _damaged()
        marker = data[pos]
        pos += 1
        if marker == EOI:
            ended = True
            break  # everything after the primary EOI is cut
        if marker == 0x00 or marker == SOI or marker == 0x01 or 0xD0 <= marker <= 0xD7:
            raise _damaged()
        if pos + 2 > size:
            raise _damaged()
        length = struct.unpack(">H", data[pos : pos + 2])[0]
        if length < 2 or pos + length > size:
            raise _damaged()
        header_end = pos + length
        payload = data[pos + 2 : header_end]
        segment = bytes((0xFF, marker)) + data[pos:header_end]
        pos = header_end
        if marker == 0xE0:
            jfif = jfif or payload.startswith(b"JFIF\x00")  # replaced below; JFXX and others are dropped
        elif marker == 0xE1:
            if payload.startswith(EXIF_PREFIX) and not exif_seen:
                exif_seen, orientation = True, exif_orientation(payload)
        elif marker == 0xE2:
            if payload.startswith(ICC_PREFIX):
                kept.append(segment)
        elif marker == 0xEE:
            if payload.startswith(b"Adobe") and len(payload) >= 12:
                # Cut to the fixed 12-byte Adobe form (review B L-3): nothing after it survives.
                kept.append(bytes((0xFF, 0xEE)) + struct.pack(">H", 14) + payload[:12])
        elif marker in DROPPED:
            pass
        elif marker in KEPT_TABLES:
            if marker == 0xDD and length != 4:
                raise _damaged()
            kept.append(segment)
        elif marker in SOF_ACCEPTED:
            if sof_seen:
                raise _damaged()  # a second SOF
            if (
                len(payload) < 6
                or payload[0] != 8
                or payload[5] not in (1, 3, 4)
                or len(payload) != 6 + 3 * payload[5]
            ):
                raise _damaged()
            height = _side(struct.unpack(">H", payload[1:3])[0])
            width = _side(struct.unpack(">H", payload[3:5])[0])
            sof_seen = True
            kept.append(segment)
        elif marker in SOF_REFUSED or marker in REFUSED_MARKERS:
            raise _damaged()  # lossless, differential, arithmetic coding, DNL...
        elif marker == SOS:
            if not sof_seen or not payload or not 1 <= payload[0] <= 4 or len(payload) != 4 + 2 * payload[0]:
                raise _damaged()
            entropy_end = _skip_entropy(data, pos)
            kept.append(segment + data[pos:entropy_end])
            pos = entropy_end
            scans += 1
            if scans > MAX_SCANS:
                raise ImageRefused(SCANS_MESSAGE)
        else:
            raise _damaged()  # a reserved or unknown marker
    if not ended or not sof_seen or not scans:
        raise _damaged()
    head = [bytes((0xFF, SOI))]
    if jfif:
        head.append(JFIF_MINIMAL)
    if 2 <= orientation <= 8:
        head.append(exif_segment(orientation))
    return b"".join([*head, *kept, bytes((0xFF, EOI))]), width, height


# --- entry points ------------------------------------------------------------------------------------------


def inspect(data: bytes, *, max_bytes: int = MAX_BYTES) -> Checked:
    """Steps 2 to 4 of §5.1: judge the signature, walk the structure, strip, and read the dimensions. Pure:
    no database, no file."""
    limit_mb = max(1, max_bytes // (1024 * 1024))
    too_big = (
        SIZE_MESSAGE
        if max_bytes == MAX_BYTES
        else f"The image must be at least 1 byte and at most {limit_mb} MB."
    )
    if not data or len(data) > max_bytes:
        raise ImageRefused(too_big)
    kind = detect_type(data[:16])
    if kind not in CONTENT_TYPES:
        raise ImageRefused(TYPE_MESSAGE)
    try:
        cleaned, width, height = _walk_png(data) if kind == "png" else _walk_jpeg(data)
    except (IndexError, struct.error):  # a safety net: every read above is bounds-checked
        raise _damaged() from None
    if len(cleaned) > max_bytes:
        raise ImageRefused(too_big)
    return Checked(ext=kind, width=width, height=height, data=cleaned)


def store(owner_field: str, owner, checked: Checked) -> ContentImage:
    """The one `ContentImage` insert (step 5), called by `services.set_image` inside its transaction."""
    return ContentImage.objects.create(
        **{owner_field: owner},
        name=f"{uuid.uuid4().hex}.{checked.ext}",
        content_type=checked.content_type,
        byte_size=len(checked.data),
        width=checked.width,
        height=checked.height,
        sha256=hashlib.sha256(checked.data).hexdigest(),
        data=checked.data,
    )
