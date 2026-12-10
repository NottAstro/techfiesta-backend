# ruff: noqa: S101  (test assertions)
"""TEST-ONLY fixture builders for the image walk (4.2a review H-1), built in code: no binary file is
committed.

One builder per case, each returning bytes. Every marker the walk must remove carries a sentinel (`GPSMARK`,
`COMMARK`, ...) so a test can assert the sentinel is gone from the stored bytes, and every case the walk must
refuse or cut is a distinct function, so a regression names the case.

The files are structurally valid, not decodable: the server never decodes (CS-23), and the walk reads
structure only.

The module also holds the self-tests of the builders (they prove each fixture contains what it claims to
contain), so a builder that silently stopped producing its case cannot make a refusal test pass for the wrong
reason."""

from __future__ import annotations

import struct
import zlib

from apps.content.images import JFIF_MINIMAL

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


# --- PNG ---------------------------------------------------------------------------------------------------


def png_chunk(kind: bytes, body: bytes = b"", *, crc: int | None = None) -> bytes:
    checksum = zlib.crc32(kind + body) if crc is None else crc
    return struct.pack(">I", len(body)) + kind + body + struct.pack(">I", checksum)


def ihdr(width: int = 2, height: int = 2, *, depth: int = 8, colour: int = 2, interlace: int = 0) -> bytes:
    return png_chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, depth, colour, 0, 0, interlace))


def idat_stream(width: int = 2, height: int = 2, channels: int = 3) -> bytes:
    rows = b"".join(b"\x00" + bytes(width * channels) for _ in range(height))
    return zlib.compress(rows)


def png(
    *,
    width: int = 2,
    height: int = 2,
    colour: int = 2,
    depth: int = 8,
    interlace: int = 0,
    before_idat: tuple[bytes, ...] = (),
    idat_parts: tuple[bytes, ...] | None = None,
    between_idat: bytes = b"",
    after_idat: tuple[bytes, ...] = (),
    after_iend: bytes = b"",
) -> bytes:
    """A PNG: signature, IHDR, `before_idat` chunks, the IDAT chunk(s), `after_idat` chunks, IEND, then
    `after_iend` raw bytes. `idat_parts` splits the compressed stream over several IDAT chunks, with
    `between_idat` (a whole chunk) put between the first two."""
    stream = idat_stream(width, height, {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[colour])
    parts = idat_parts if idat_parts is not None else (stream,)
    idat = png_chunk(b"IDAT", parts[0])
    for part in parts[1:]:
        idat += between_idat + png_chunk(b"IDAT", part)
        between_idat = b""
    return (
        PNG_SIGNATURE
        + ihdr(width, height, depth=depth, colour=colour, interlace=interlace)
        + b"".join(before_idat)
        + idat
        + b"".join(after_idat)
        + png_chunk(b"IEND")
        + after_iend
    )


def png_plain() -> bytes:
    return png()


def png_palette() -> bytes:
    return png(colour=3, before_idat=(png_chunk(b"PLTE", bytes(range(9))),))


def png_interlaced() -> bytes:
    return png(interlace=1)


def png_with_text_and_exif() -> bytes:
    """A `tEXt` carrying TEXTMARK, an `eXIf` carrying GPSMARK, an `iTXt` with XMPMARK and a `tIME`; all four
    must be removed, while the allowlisted `gAMA` and `sRGB` stay."""
    return png(
        before_idat=(
            png_chunk(b"gAMA", struct.pack(">I", 45455)),
            png_chunk(b"sRGB", b"\x00"),
            png_chunk(b"tEXt", b"Comment\x00TEXTMARK"),
            png_chunk(b"eXIf", b"MM\x00*GPSMARK"),
            png_chunk(b"iTXt", b"XML:com.adobe.xmp\x00\x00\x00\x00\x00XMPMARK"),
            png_chunk(b"tIME", struct.pack(">HBBBBB", 2027, 2, 18, 10, 0, 0)),
        )
    )


def png_with_unknown_critical_chunk() -> bytes:
    """`ABCD` has an upper-case first letter: a critical chunk this walk does not know."""
    return png(before_idat=(png_chunk(b"ABCD", b"CRITICALMARK"),))


def png_with_split_idat() -> bytes:
    """IDAT, a text chunk, IDAT: the IDAT chunks are not contiguous."""
    stream = idat_stream()
    half = len(stream) // 2
    return png(idat_parts=(stream[:half], stream[half:]), between_idat=png_chunk(b"tEXt", b"a\x00SPLITMARK"))


def png_with_contiguous_idat() -> bytes:
    stream = idat_stream()
    half = len(stream) // 2
    return png(idat_parts=(stream[:half], stream[half:]))


def png_with_html_after_iend() -> bytes:
    return png(after_iend=b"<html><script>alert('AFTERMARK')</script></html>")


def png_with_bad_crc() -> bytes:
    good = png()
    at = good.index(b"IDAT") - 4
    length = struct.unpack(">I", good[at : at + 4])[0]
    crc_at = at + 8 + length
    return good[:crc_at] + b"\x00\x00\x00\x00" + good[crc_at + 4 :]


def png_of_size(width: int, height: int) -> bytes:
    return png(width=width, height=height)


def png_with_late_ancillary() -> bytes:
    """A `gAMA` after the IDAT: out of order, so dropped (not refused)."""
    return png(after_idat=(png_chunk(b"gAMA", struct.pack(">I", 45455)),))


# --- JPEG --------------------------------------------------------------------------------------------------


def segment(marker: int, payload: bytes = b"") -> bytes:
    return bytes((0xFF, marker)) + struct.pack(">H", len(payload) + 2) + payload


SOI = b"\xff\xd8"
EOI = b"\xff\xd9"


def dqt() -> bytes:
    return segment(0xDB, b"\x00" + bytes(range(1, 65)))


def dht() -> bytes:
    return segment(0xC4, b"\x00" + bytes([0, 1] + [0] * 14) + b"\x00")


def sof(marker: int = 0xC0, *, width: int = 8, height: int = 8, components: int = 1) -> bytes:
    body = struct.pack(">BHHB", 8, height, width, components)
    for index in range(components):
        body += bytes((index + 1, 0x11, 0))
    return segment(marker, body)


def sos(components: int = 1) -> bytes:
    body = bytes((components,)) + b"".join(bytes((i + 1, 0)) for i in range(components)) + b"\x00\x3f\x00"
    return segment(0xDA, body)


def entropy(extra: bytes = b"") -> bytes:
    """Entropy-coded data with a stuffed byte (`FF 00`) and a restart marker (`FF D0`) inside it."""
    return b"\x12\x34\xff\x00\x56\xff\xd0\x78" + extra


def exif(orientation: int | None = None, *, gps: bool = True) -> bytes:
    """An EXIF APP1, big-endian. With `gps` it carries GPSMARK in a long ASCII tag; `orientation` adds tag
    0x0112."""
    entries = []
    if orientation is not None:
        entries.append(struct.pack(">HHIHH", 0x0112, 3, 1, orientation, 0))
    tail = b""
    if gps:
        mark = b"GPSMARK\x00"
        entries.append(
            struct.pack(">HHII", 0x8825, 2, len(mark), 8 + 2 + 12 * 2 + 4 + 0)
        )  # placeholder offset
        tail = mark
    ifd = struct.pack(">H", len(entries)) + b"".join(entries) + b"\x00\x00\x00\x00"
    return segment(0xE1, b"Exif\x00\x00MM\x00*\x00\x00\x00\x08" + ifd + tail)


def jfif(thumbnail: bytes = b"") -> bytes:
    return segment(0xE0, b"JFIF\x00\x01\x02\x01\x00\x48\x00\x48" + bytes((0, 0)) + thumbnail)


def jpeg(
    *,
    head: tuple[bytes, ...] = (),
    sof_marker: int = 0xC0,
    components: int = 1,
    scans: tuple[bytes, ...] | None = None,
    between_scans: tuple[bytes, ...] = (),
    width: int = 8,
    height: int = 8,
    after_eoi: bytes = b"",
    with_eoi: bool = True,
) -> bytes:
    """SOI, `head` segments, DQT, SOF, DHT, one or more scans (SOS and entropy) with `between_scans` segments
    after the first, EOI, then `after_eoi`."""
    scan_list = scans if scans is not None else (sos(components) + entropy(),)
    body = SOI + b"".join(head) + dqt() + sof(sof_marker, width=width, height=height, components=components)
    body += dht() + scan_list[0]
    for scan in scan_list[1:]:
        body += b"".join(between_scans) + scan
        between_scans = ()
    return body + (EOI if with_eoi else b"") + after_eoi


def jpeg_baseline() -> bytes:
    return jpeg(head=(jfif(),))


def jpeg_progressive_with_com_and_app1_between_scans() -> bytes:
    """Two scans (SOF2); a COM (COMMARK) and an APP1 (GPSMARK) sit between them. Both must be removed, and
    both scans must be kept: the walk resumes after the first scan's entropy data."""
    return jpeg(
        sof_marker=0xC2,
        scans=(sos() + entropy(), sos() + entropy(b"\x9a")),
        between_scans=(segment(0xFE, b"COMMARK"), exif(gps=True)),
    )


def jpeg_progressive_two_scans() -> bytes:
    return jpeg(sof_marker=0xC2, scans=(sos() + entropy(), sos() + entropy(b"\x9a")))


def jpeg_cmyk() -> bytes:
    """Four components and an Adobe APP14 (transform 2: YCCK), which fixes the colour model and is kept."""
    adobe = segment(0xEE, b"Adobe\x00\x64\x00\x00\x00\x00\x02")
    return jpeg(head=(adobe,), components=4)


def jpeg_with_many_scans(count: int) -> bytes:
    """A progressive file with `count` scans (a stress case for the scan cap)."""
    return jpeg(sof_marker=0xC2, scans=tuple(sos() + entropy() for _ in range(count)))


def jpeg_with_long_adobe_app14() -> bytes:
    """An Adobe APP14 followed by 40 bytes of trailing payload (TRAILMARK): cut to the fixed 12-byte form."""
    adobe = b"Adobe" + bytes([0, 0x64, 0, 0, 0, 0, 2])  # the 12-byte form: transform 2 (YCCK)
    return jpeg(head=(segment(0xEE, adobe + b"TRAILMARK" + bytes(31)),), components=4)


def jpeg_with_foreign_app14() -> bytes:
    """An APP14 that does not start with `Adobe` (FOREIGNMARK): dropped."""
    return jpeg(head=(segment(0xEE, b"FOREIGNMARK0000"),))


def jpeg_with_non_icc_app2() -> bytes:
    return jpeg(head=(segment(0xE2, b"MPF\x00APP2MARK"),))


def jpeg_with_icc_app2() -> bytes:
    return jpeg(head=(segment(0xE2, b"ICC_PROFILE\x00\x01\x01ICCMARK"),))


def jpeg_with_jfxx_thumbnail() -> bytes:
    return jpeg(head=(jfif(), segment(0xE0, b"JFXX\x00\x10THUMBMARK")))


def jpeg_with_jfif_thumbnail() -> bytes:
    """A JFIF header that carries an embedded RGB thumbnail (JFIFTHUMB): rewritten as a header without one."""
    return jpeg(head=(segment(0xE0, b"JFIF\x00\x01\x02\x00\x00\x01\x00\x01\x01\x01JFIFTHUMB"),))


def jpeg_with_two_sofs() -> bytes:
    return jpeg(head=()).replace(dht(), sof(0xC0) + dht(), 1)


def jpeg_with_sof3() -> bytes:
    return jpeg(sof_marker=0xC3)


def jpeg_with_arithmetic_sof() -> bytes:
    return jpeg(sof_marker=0xC9)


def jpeg_with_trailing_mpf() -> bytes:
    """A second image after the primary EOI (a Multi-Picture Format file, a gain map): cut, not refused."""
    return jpeg(after_eoi=SOI + segment(0xE2, b"MPF\x00MPFMARK") + EOI)


def jpeg_with_trailing_html() -> bytes:
    return jpeg(after_eoi=b"<html>AFTERMARK</html>")


def jpeg_with_orientation(orientation: int) -> bytes:
    return jpeg(head=(jfif(), exif(orientation, gps=True)))


def jpeg_with_exif_without_orientation() -> bytes:
    return jpeg(head=(exif(None, gps=True),))


def jpeg_with_xmp_and_iptc() -> bytes:
    return jpeg(
        head=(
            segment(0xE1, b"http://ns.adobe.com/xap/1.0/\x00XMPMARK"),
            segment(0xED, b"Photoshop 3.0\x008BIM\x04\x04IPTCMARK"),
        )
    )


def jpeg_without_eoi() -> bytes:
    return jpeg(with_eoi=False)


def jpeg_of_size(width: int, height: int) -> bytes:
    return jpeg(width=width, height=height)


def jpeg_with_sos_before_sof() -> bytes:
    return SOI + dqt() + sos() + entropy() + EOI


def jpeg_with_empty_scan() -> bytes:
    return jpeg(scans=(sos(),))


def jpeg_with_oversized_segment() -> bytes:
    return SOI + b"\xff\xfe\xff\xff" + b"x" * 10 + EOI


# --- other types and sizes ---------------------------------------------------------------------------------

NOT_IMAGES = {
    "pe": b"MZ\x90\x00" + bytes(200),
    "elf": b"\x7fELF" + bytes(200),
    "svg": b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
    "html": b"<html><body>x</body></html>",
    "gif": b"GIF89a" + bytes(40),
    "webp": b"RIFF\x24\x00\x00\x00WEBPVP8 " + bytes(40),
    "pdf": b"%PDF-1.4\n" + bytes(40),
    "text": b"just some text",
}


# --- self-tests of the builders ----------------------------------------------------------------------------


def test_every_marker_fixture_carries_its_sentinel():
    """Mutation caught: a builder that stopped writing its marker would make the stripping tests pass for
    nothing."""
    assert b"TEXTMARK" in png_with_text_and_exif() and b"GPSMARK" in png_with_text_and_exif()
    assert b"XMPMARK" in png_with_text_and_exif()
    assert b"COMMARK" in jpeg_progressive_with_com_and_app1_between_scans()
    assert b"GPSMARK" in jpeg_progressive_with_com_and_app1_between_scans()
    assert b"APP2MARK" in jpeg_with_non_icc_app2() and b"THUMBMARK" in jpeg_with_jfxx_thumbnail()
    assert b"JFIFTHUMB" in jpeg_with_jfif_thumbnail() and b"MPFMARK" in jpeg_with_trailing_mpf()
    assert b"AFTERMARK" in png_with_html_after_iend() and b"AFTERMARK" in jpeg_with_trailing_html()
    assert b"XMPMARK" in jpeg_with_xmp_and_iptc() and b"IPTCMARK" in jpeg_with_xmp_and_iptc()
    assert b"CRITICALMARK" in png_with_unknown_critical_chunk() and b"SPLITMARK" in png_with_split_idat()


def test_the_progressive_fixture_really_has_two_scans_with_a_comment_and_an_app1_between_them():
    data = jpeg_progressive_with_com_and_app1_between_scans()
    assert data.count(b"\xff\xda") == 2  # two SOS markers
    first_scan_end = data.index(b"\xff\xda") + 2 + 8 + len(entropy())
    between = data[first_scan_end : data.index(b"\xff\xda", first_scan_end)]
    assert between.startswith(b"\xff\xfe") and b"\xff\xe1" in between


def test_the_split_idat_fixture_has_text_between_two_idat_chunks():
    data = png_with_split_idat()
    assert data.count(b"IDAT") == 2
    assert data.index(b"IDAT") < data.index(b"tEXt") < data.rindex(b"IDAT")


def test_the_two_sof_fixture_has_two_sofs():
    assert jpeg_with_two_sofs().count(b"\xff\xc0\x00\x0b") == 2


def test_jfif_minimal_is_the_header_the_walk_writes():
    assert JFIF_MINIMAL == b"\xff\xe0\x00\x10JFIF\x00\x01\x01\x00\x00\x01\x00\x01\x00\x00"
    assert len(JFIF_MINIMAL) == 18  # the marker, the length field and 14 bytes of payload
