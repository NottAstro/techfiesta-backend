#!/usr/bin/env python3
"""SRS traceability tool for the Techfiesta '26 backend (documentation tooling, stdlib only).

It reads the SRS (docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md) and a hand-authored mapping file
(docs/traceability/map.toml), and produces the requirement traceability matrix plus verified
counts, so that no number in the Phase 0 documents is typed by hand.

Subcommands
  stats    Print verified counts and ID-integrity findings as Markdown.
  render   Regenerate docs/REQUIREMENT_TRACEABILITY.md and the generated block in docs/SRS_ANALYSIS.md.
  check    Exit 1 if anything is unmapped, duplicated, undefined, or if the generated documents are stale.

Requires Python 3.11+ (tomllib). No third-party packages. Run from anywhere:
  py -3.12 -I scripts/srs_trace.py check
"""

from __future__ import annotations

import argparse
import collections
import dataclasses
import hashlib
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_SRS = ROOT / "docs" / "TECHFIESTA26-ADMIN-PORTAL-SRS.md"
DEFAULT_MAP = ROOT / "docs" / "traceability" / "map.toml"
MATRIX_PATH = ROOT / "docs" / "REQUIREMENT_TRACEABILITY.md"
ANALYSIS_PATH = ROOT / "docs" / "SRS_ANALYSIS.md"
DECISIONS_PATH = ROOT / "docs" / "OPEN_DECISIONS.md"
TEST_ROOTS = [ROOT / "backend" / "tests"]

BEGIN_MARK = "<!-- BEGIN GENERATED: srs_trace stats -->"
END_MARK = "<!-- END GENERATED: srs_trace stats -->"

REQ_TOKEN = r"N?FR-[A-Z]+-\d+[a-z]?"
DEF_LINE_RE = re.compile(rf"^\*\*({REQ_TOKEN})\.\*\*\s*(.*)$")
DEF_ANYWHERE_RE = re.compile(rf"\*\*({REQ_TOKEN})\.\*\*")
REF_RE = re.compile(rf"(?<![A-Za-z0-9-])({REQ_TOKEN})(?![A-Za-z0-9])")
ID_PARTS_RE = re.compile(r"^(N?FR)-([A-Z]+)-(\d+)([a-z]?)$")
AT_ROW_RE = re.compile(r"^\|\s*(AT-[A-Z]+-\d+[a-z]?)\s*\|")
AT_REF_RE = re.compile(r"(?<![A-Za-z0-9-])(AT-[A-Z]+-\d+[a-z]?)(?![A-Za-z0-9])")
AT_PARTS_RE = re.compile(r"^AT-([A-Z]+)-(\d+)([a-z]?)$")
HEADING_RE = re.compile(r"^(#{1,6})\s+(.*?)\s*$")
NUM_HEAD_RE = re.compile(r"^(\d+(?:\.\d+)*[a-z]?)\.?\s+(.*)$")
APPX_HEAD_RE = re.compile(r"^Appendix ([A-Z])\b\s*[—-]?\s*(.*)$")
SECREF_RE = re.compile(r"§\s?(\d+(?:\.\d+)*[a-z]?)")
DEC_A_ROW_RE = re.compile(r"^\|\s*(A-\d{2}[a-z]?)\s*\|")
DEC_B_ROW_RE = re.compile(r"^\|\s*(~~)?(B-\d{2})(?:~~)?\s*\|")
BOX_RE = re.compile(r"^>\s*\*\*Builder's call \((B-\d{2})\)")
TB_RE = re.compile(r"\bTB-\d{2}\b")
TEST_AT_RE = re.compile(r"AT_([A-Z]+)_(\d+[a-z]?)")
ENDPOINT_TOKEN_RE = re.compile(r"`([^`]+)`")
METHOD_PATH_RE = re.compile(r"^(GET|POST|PATCH|PUT|DELETE)\s+(/\S*)$")
# Ranges such as "FR-RDM-12a–d", "FR-CHL-11c–e", "FR-RBAC-14o to FR-RBAC-14q", "FR-TEAM-4 to FR-TEAM-6".
RANGE_LETTER_RE = re.compile(rf"({REQ_TOKEN})\s*[–-]\s*([a-z])(?![A-Za-z0-9])")
RANGE_FULL_RE = re.compile(rf"({REQ_TOKEN})\s*(?:to|–)\s*({REQ_TOKEN})")


# --------------------------------------------------------------------------- model


@dataclasses.dataclass
class Req:
    rid: str
    kind: str
    area: str
    num: int
    suffix: str
    line: int
    section: str
    subheading: str
    text: str

    @property
    def prefix(self) -> str:
        return f"{self.kind}-{self.area}"

    @property
    def key(self) -> tuple[int, str]:
        return (self.num, self.suffix)


@dataclasses.dataclass
class AcceptanceTest:
    aid: str
    area: str
    num: int
    suffix: str
    line: int
    group: str
    cells: list[str]
    req_ids: list[str]
    section_refs: list[str]

    @property
    def test(self) -> str:
        return self.cells[1] if len(self.cells) > 1 else ""

    @property
    def expected(self) -> str:
        return self.cells[2] if len(self.cells) > 2 else ""

    @property
    def req_raw(self) -> str:
        return self.cells[3] if len(self.cells) > 3 else ""


@dataclasses.dataclass
class Decision:
    did: str
    line: int
    struck: bool
    decision_text: str
    other_text: str
    cited_ids: list[str]

    @property
    def status(self) -> str:
        # The SRS marks status in capitals ("**OVERRULED.**", "**CONFIRMED by the owner**"); matching is
        # case-sensitive so ordinary prose ("the owner confirmed nothing…") is not misread as a status.
        if self.did.startswith("A-"):
            return "BINDING"
        both = self.decision_text + " " + self.other_text
        if "OVERRULED" in self.decision_text:
            return "OVERRULED"
        if "SUPERSEDED" in self.decision_text:
            return "SUPERSEDED"
        if re.search(r"\bCONFIRMED\b", both):
            return "CONFIRMED"
        if re.search(r"\bowner's decision\b", both, re.I):
            return "OWNER-BACKED"
        return "UNCONFIRMED"


@dataclasses.dataclass
class Doc:
    path: Path
    sha256: str
    nbytes: int
    lines: list[str]
    reqs: dict[str, Req]
    req_order: list[str]
    req_dupes: list[tuple[str, int]]
    defs_not_at_line_start: list[tuple[str, int]]
    ats: dict[str, AcceptanceTest]
    at_order: list[str]
    at_dupes: list[tuple[str, int]]
    at_bad_rows: list[tuple[str, int, int]]
    refs: dict[str, list[int]]
    at_refs: dict[str, list[int]]
    decisions: dict[str, Decision]
    decision_order: list[str]
    boxes: list[tuple[str, int, str]]
    sections: dict[str, str]
    matrix_rows: list[dict]
    settings_rows: list[dict]
    endpoints: list[dict]
    error_codes: list[dict]
    entities: list[dict]
    checklist: list[dict]
    method_b: dict[str, int]


# --------------------------------------------------------------------------- parsing


def split_cells(line: str) -> list[str]:
    parts = re.split(r"(?<!\\)\|", line.strip())
    return [p.strip() for p in parts[1:-1]]


def top_of(section: str) -> str:
    return section.split(".")[0]


def section_chain(section: str) -> list[str]:
    """'7.7.1' -> ['7.7.1', '7.7', '7']; '5.2a' -> ['5.2a', '5.2', '5']."""
    chain: list[str] = []
    cur = section
    while cur:
        chain.append(cur)
        if cur[-1].isalpha() and len(cur) > 1 and cur[-2].isdigit():
            cur = cur[:-1]
            continue
        if "." in cur:
            cur = cur.rsplit(".", 1)[0]
        else:
            break
    return chain


def parse(path: Path) -> Doc:
    raw = path.read_bytes()
    text = raw.decode("utf-8")
    lines = text.split("\n")

    reqs: dict[str, Req] = {}
    req_order: list[str] = []
    req_dupes: list[tuple[str, int]] = []
    defs_not_start: list[tuple[str, int]] = []
    ats: dict[str, AcceptanceTest] = {}
    at_order: list[str] = []
    at_dupes: list[tuple[str, int]] = []
    at_bad_rows: list[tuple[str, int, int]] = []
    refs: dict[str, list[int]] = collections.defaultdict(list)
    at_refs: dict[str, list[int]] = collections.defaultdict(list)
    decisions: dict[str, Decision] = {}
    decision_order: list[str] = []
    boxes: list[tuple[str, int, str]] = []
    sections: dict[str, str] = {"0": "Front matter"}
    matrix_rows: list[dict] = []
    settings_rows: list[dict] = []
    endpoints: list[dict] = []
    error_codes: list[dict] = []
    entity_names: list[dict] = []
    checklist: list[dict] = []

    section = "0"
    subheading = ""
    in_fence = False
    matrix_group = ""
    entity_sub = ""
    entity_bold: dict[str, list[tuple[str, int]]] = collections.defaultdict(list)
    entity_heads: dict[str, int] = {}
    method_b = {"fr_nfr_line_prefix": 0, "at_line_prefix": 0, "bold_dot_anywhere": 0}

    for idx, line in enumerate(lines):
        lineno = idx + 1
        stripped = line.strip()

        if stripped.startswith("```"):
            in_fence = not in_fence
            continue
        if in_fence:
            continue

        # Method B: deliberately naive, regex-free counting used to cross-check the parser.
        if line.startswith("**FR-") or line.startswith("**NFR-"):
            method_b["fr_nfr_line_prefix"] += 1
        if line.startswith("| AT-"):
            method_b["at_line_prefix"] += 1
        method_b["bold_dot_anywhere"] += len(DEF_ANYWHERE_RE.findall(line))

        hm = HEADING_RE.match(line)
        if hm:
            title = hm.group(2)
            nm = NUM_HEAD_RE.match(title)
            am = APPX_HEAD_RE.match(title)
            if nm:
                section = nm.group(1)
                sections.setdefault(section, nm.group(2))
                subheading = ""
            elif am:
                section = am.group(1)
                sections.setdefault(section, am.group(2) or title)
                subheading = ""
            else:
                subheading = title
                if section == "16.2" and len(hm.group(1)) == 3:
                    entity_sub = title
                    entity_heads[title] = lineno
            continue

        # Requirement definitions.
        dm = DEF_LINE_RE.match(line)
        for m in DEF_ANYWHERE_RE.finditer(line):
            if not (dm and m.start() == 0):
                defs_not_start.append((m.group(1), lineno))
        if dm:
            rid = dm.group(1)
            parts = ID_PARTS_RE.match(rid)
            assert parts, rid
            body = [dm.group(2)]
            j = idx + 1
            while j < len(lines):
                nxt = lines[j]
                if not nxt.strip() or nxt.lstrip().startswith(
                    ("|", "#", ">", "```", "---")
                ):
                    break
                body.append(nxt.strip())
                j += 1
            req = Req(
                rid,
                parts.group(1),
                parts.group(2),
                int(parts.group(3)),
                parts.group(4),
                lineno,
                section,
                subheading,
                " ".join(body),
            )
            if rid in reqs:
                req_dupes.append((rid, lineno))
            else:
                reqs[rid] = req
                req_order.append(rid)

        # References to FR/NFR IDs (excluding the defining token itself).
        for m in REF_RE.finditer(line):
            if dm and m.start() == 2 and m.group(1) == dm.group(1):
                continue
            refs[m.group(1)].append(lineno)

        top = top_of(section)

        # Acceptance tests.
        if top == "17":
            am_ = AT_ROW_RE.match(line)
            if am_:
                aid = am_.group(1)
                cells = split_cells(line)
                if len(cells) != 4:
                    at_bad_rows.append((aid, lineno, len(cells)))
                ap = AT_PARTS_RE.match(aid)
                assert ap, aid
                req_cell = cells[3] if len(cells) > 3 else ""
                at = AcceptanceTest(
                    aid,
                    ap.group(1),
                    int(ap.group(2)),
                    ap.group(3),
                    lineno,
                    section,
                    cells,
                    expand_ids(req_cell),
                    SECREF_RE.findall(req_cell),
                )
                if aid in ats:
                    at_dupes.append((aid, lineno))
                else:
                    ats[aid] = at
                    at_order.append(aid)
                for m in AT_REF_RE.finditer(line):
                    if m.group(1) != aid:
                        at_refs[m.group(1)].append(lineno)
            else:
                for m in AT_REF_RE.finditer(line):
                    at_refs[m.group(1)].append(lineno)
        else:
            for m in AT_REF_RE.finditer(line):
                at_refs[m.group(1)].append(lineno)

        # Appendix A / B decision rows.
        if section == "A":
            mA = DEC_A_ROW_RE.match(line)
            if mA:
                cells = split_cells(line)
                d = Decision(
                    mA.group(1),
                    lineno,
                    False,
                    cells[1],
                    cells[2] if len(cells) > 2 else "",
                    expand_ids(cells[1]),
                )
                decisions[d.did] = d
                decision_order.append(d.did)
        if section == "B":
            mB = DEC_B_ROW_RE.match(line)
            if mB:
                cells = split_cells(line)
                d = Decision(
                    mB.group(2),
                    lineno,
                    bool(mB.group(1)),
                    cells[1],
                    cells[2] if len(cells) > 2 else "",
                    expand_ids(cells[1]),
                )
                decisions[d.did] = d
                decision_order.append(d.did)

        bm = BOX_RE.match(line)
        if bm:
            boxes.append((bm.group(1), lineno, section))

        # Normative non-ID content.
        if (
            section == "2.4"
            and stripped.startswith("|")
            and not stripped.startswith("|---")
        ):
            cells = split_cells(line)
            if len(cells) == 9 and cells[0] != "Capability":
                if all(c == "" for c in cells[1:]):
                    matrix_group = cells[0].strip("*")
                else:
                    matrix_rows.append(
                        {
                            "line": lineno,
                            "group": matrix_group,
                            "capability": cells[0].strip("*"),
                            "cells": cells[1:],
                        }
                    )
        if (
            section == "4.5"
            and stripped.startswith("|")
            and not stripped.startswith("|---")
        ):
            cells = split_cells(line)
            if len(cells) == 3 and cells[0] != "Setting":
                settings_rows.append(
                    {
                        "line": lineno,
                        "setting": cells[0].strip("*"),
                        "default": cells[1],
                        "notes": cells[2],
                    }
                )
        if top == "15" and stripped.startswith("|") and not stripped.startswith("|---"):
            cells = split_cells(line)
            if cells:
                prev_method, prev_path = None, None
                for tok in ENDPOINT_TOKEN_RE.findall(cells[0]):
                    mp = METHOD_PATH_RE.match(tok.strip())
                    if mp:
                        prev_method, prev_path = mp.group(1), mp.group(2)
                        endpoints.append(
                            {
                                "line": lineno,
                                "section": section,
                                "method": prev_method,
                                "path": prev_path,
                                "note": cells[1] if len(cells) > 1 else "",
                            }
                        )
                    elif (
                        tok.startswith("/")
                        and not tok.startswith("/api")
                        and prev_method
                        and prev_path
                    ):
                        path_ = prev_path.rsplit("/", 1)[0] + tok
                        endpoints.append(
                            {
                                "line": lineno,
                                "section": section,
                                "method": prev_method,
                                "path": path_,
                                "note": cells[1] if len(cells) > 1 else "",
                            }
                        )
            if section == "15.5" and cells and cells[0] != "Code":
                for code in re.findall(r"`([A-Z][A-Z_]+)`", cells[0]):
                    error_codes.append(
                        {
                            "line": lineno,
                            "code": code,
                            "meaning": cells[1] if len(cells) > 1 else "",
                        }
                    )
        if section == "16.2":
            bm2 = re.match(
                r"^\*\*([A-Z][A-Za-z]+(?: / [A-Z][A-Za-z]+)?)\*\*[:\s(]", line
            )
            if bm2 and entity_sub:
                entity_bold[entity_sub].append((bm2.group(1), lineno))
        if top == "18" and re.match(r"^\|\s*☐\s*\|", line):
            cells = split_cells(line)
            checklist.append(
                {
                    "line": lineno,
                    "section": section,
                    "item": cells[1] if len(cells) > 1 else "",
                }
            )

    # Resolve §16.2 entity names: bold declarations win; otherwise the heading's ' / ' parts.
    for head, head_line in entity_heads.items():
        bolds = entity_bold.get(head, [])
        if head in ("Content entities",):
            for name, ln in bolds:
                entity_names.append({"name": name, "line": ln, "heading": head})
            continue
        heading_parts = [
            re.sub(r"\s*\(.*\)$", "", p).strip() for p in head.split(" / ")
        ]
        covered: set[str] = set()
        for name, ln in bolds:
            # A bold short form such as "**Application**:" under "AccommodationApplication / Occupant"
            # is an alias of the heading's entity, not a separate entity.
            alias_of = next(
                (p for p in heading_parts if p != name and p.endswith(name)), None
            )
            if alias_of:
                covered.add(alias_of)
                entity_names.append({"name": alias_of, "line": ln, "heading": head})
                continue
            for part in name.split(" / "):
                covered.add(part)
            entity_names.append({"name": name, "line": ln, "heading": head})
        for part in heading_parts:
            if part not in covered:
                entity_names.append({"name": part, "line": head_line, "heading": head})

    doc = Doc(
        path,
        hashlib.sha256(raw).hexdigest(),
        len(raw),
        lines,
        reqs,
        req_order,
        req_dupes,
        defs_not_start,
        ats,
        at_order,
        at_dupes,
        at_bad_rows,
        dict(refs),
        dict(at_refs),
        decisions,
        decision_order,
        boxes,
        sections,
        matrix_rows,
        settings_rows,
        endpoints,
        error_codes,
        entity_names,
        checklist,
        method_b,
    )
    return doc


_DEFINED_FOR_RANGES: list[str] = []


def expand_ids(text: str) -> list[str]:
    """Extract FR/NFR IDs from text, expanding ranges like 'FR-RDM-12a–d' and 'FR-X-1 to FR-X-3'."""
    found: list[str] = []

    def add(x: str) -> None:
        if x not in found:
            found.append(x)

    for m in RANGE_FULL_RE.finditer(text):
        a, b = m.group(1), m.group(2)
        pa, pb = ID_PARTS_RE.match(a), ID_PARTS_RE.match(b)
        if pa and pb and pa.group(1, 2) == pb.group(1, 2) and _DEFINED_FOR_RANGES:
            ka = (int(pa.group(3)), pa.group(4))
            kb = (int(pb.group(3)), pb.group(4))
            for rid in _DEFINED_FOR_RANGES:
                p = ID_PARTS_RE.match(rid)
                if (
                    p
                    and p.group(1, 2) == pa.group(1, 2)
                    and ka <= (int(p.group(3)), p.group(4)) <= kb
                ):
                    add(rid)
    for m in RANGE_LETTER_RE.finditer(text):
        base = m.group(1)
        p = ID_PARTS_RE.match(base)
        if p and p.group(4):
            for c in range(ord(p.group(4)), ord(m.group(2)) + 1):
                add(f"{p.group(1)}-{p.group(2)}-{p.group(3)}{chr(c)}")
    for m in REF_RE.finditer(text):
        add(m.group(1))
    return found


def load(srs: Path) -> Doc:
    # First pass collects defined IDs so that range expansion ('X to Y') can use document order.
    first = parse(srs)
    _DEFINED_FOR_RANGES.clear()
    _DEFINED_FOR_RANGES.extend(first.req_order)
    return parse(srs)


# --------------------------------------------------------------------------- mapping


class Mapping:
    FIELDS = ("module", "entity", "api", "perm")

    def __init__(self, path: Path):
        self.path = path
        self.raw_text = path.read_text(encoding="utf-8")
        self.data = tomllib.loads(self.raw_text)
        self.sections: dict[str, dict] = self.data.get("section", {})
        self.reqs: dict[str, dict] = self.data.get("req", {})
        self.origins: dict[str, list[str]] = self.data.get("origins", {})
        self.decision_notes: dict[str, str] = self.data.get("decision_notes", {})
        self.meta: dict = self.data.get("meta", {})

    def resolve(self, req: Req) -> dict[str, str | None]:
        out: dict[str, str | None] = {}
        override = self.reqs.get(req.rid, {})
        chain = section_chain(req.section)
        for field in self.FIELDS:
            val = override.get(field)
            if val is None:
                for sec in chain:
                    if field in self.sections.get(sec, {}):
                        val = self.sections[sec][field]
                        break
            out[field] = val
        out["note"] = override.get("note", "")
        return out


def origin_index(doc: Doc, mapping: Mapping) -> dict[str, list[str]]:
    """Requirement ID -> list of 'A-xx' / 'B-xx (STATUS)' labels that it derives from."""
    index: dict[str, list[str]] = collections.defaultdict(list)
    for did in doc.decision_order:
        d = doc.decisions[did]
        if d.status in ("OVERRULED", "SUPERSEDED"):
            continue
        ids = list(d.cited_ids) + [
            x for x in mapping.origins.get(did, []) if x not in d.cited_ids
        ]
        label = did if did.startswith("A-") else f"{did} ({d.status.lower()})"
        for rid in ids:
            if rid in doc.reqs and label not in index[rid]:
                index[rid].append(label)
    return index


MARKER_RE = re.compile(r"pytest\.mark\.srs\((.*?)\)", re.DOTALL)
CITED_ID_RE = re.compile(rf"[\"']((?:{REQ_TOKEN})|AT-[A-Z]+-\d+[a-z]?)[\"']")
SCOPE_RE = re.compile(r"scope\s*=\s*[\"'](\w+)[\"']")
VALID_SCOPES = ("full", "infrastructure")


@dataclasses.dataclass
class Citations:
    """What the test suite claims to prove, read statically from test files.

    `full`  : requirement / AT IDs a test proves completely (test named test_AT_<AREA>_<NN>_…, or an
              `@pytest.mark.srs(...)` marker with scope "full", the default).
    `infra` : IDs proven only at infrastructure level (marker scope "infrastructure").
    """

    full: dict[str, list[str]]
    infra: dict[str, list[str]]
    unknown: list[tuple[str, str]]
    bad_scopes: list[tuple[str, str]]


def collect_test_citations(doc: Doc, roots: list[Path] | None = None) -> Citations:
    full: dict[str, list[str]] = collections.defaultdict(list)
    infra: dict[str, list[str]] = collections.defaultdict(list)
    unknown: list[tuple[str, str]] = []
    bad_scopes: list[tuple[str, str]] = []
    for root in roots if roots is not None else TEST_ROOTS:
        if not root.exists():
            continue
        for p in sorted(root.rglob("test_*.py")):
            try:
                txt = p.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError):
                continue
            rel = (
                p.relative_to(ROOT).as_posix()
                if p.is_relative_to(ROOT)
                else p.as_posix()
            )
            for m in re.finditer(r"def (test_\w+)", txt):
                for t in TEST_AT_RE.finditer(m.group(1)):
                    aid = f"AT-{t.group(1)}-{t.group(2)}"
                    if aid in doc.ats:
                        full[aid].append(rel)
                    else:
                        unknown.append((aid, rel))
            for m in MARKER_RE.finditer(txt):
                body = m.group(1)
                if "**" in body:
                    # Slice 4.15a: `**kwargs` hides the scope from this static reader, which would count the
                    # citation as full scope. Refused, so every scope is written out as `scope="..."`.
                    bad_scopes.append(("**unpacked keywords", rel))
                    continue
                sm = SCOPE_RE.search(body)
                scope = sm.group(1) if sm else "full"
                if scope not in VALID_SCOPES:
                    bad_scopes.append((scope, rel))
                    continue
                target = full if scope == "full" else infra
                for cid in CITED_ID_RE.findall(body):
                    if cid in doc.reqs or cid in doc.ats:
                        target[cid].append(rel)
                    else:
                        unknown.append((cid, rel))
    return Citations(dict(full), dict(infra), unknown, bad_scopes)


# Requirements the owner holds at Partial even when every SRS acceptance test citing them passes, because the
# requirement's own text covers behaviour those tests do not reach yet. ID -> reason (shown in the matrix).
# FR-RBAC-14m was held until Phase 2 Task 10 (T10-E) proved it in full. Task 11 review added NFR-SEC-2 and
# FR-RBAC-3d, each released when its reason no longer holds. NFR-SEC-2 was released at Task 14 (committee
# ruling C-18) when the full-scope trigger walk (tests/security/test_session_trigger_walk.py) passed.
_SEC5_HOLD = (
    "SD-96/R-1 implemented (header trusted only with TF_TRUSTED_PROXY_COUNT >= 1), but production terminates "
    "TLS at a proxy: rejection of plain HTTP reaching the app directly, and a proxy that overwrites "
    "X-Forwarded-Proto, depend on deployment topology; held until the Phase 7 deployment check."
)

HELD_PARTIAL: dict[str, str] = {
    "NFR-SEC-5": _SEC5_HOLD,
    "FR-RBAC-3d": (
        "Task 11 review, updated after slice 4.8a: grants carry an event scope (4.3) and a lab-session scope "
        "(4.8a, SQB-15), and no production route yet confers a denied matrix cell through a named "
        "permission (the named permissions gate result upload and review, which 4.8b and 4.8c build)."
    ),
    # FR-TEAM-50's hold ended 2026-12-09: the owner decided OD-38 P-2/P-3 and the FR-TEAM-11 freeze (SD-101).
    "NFR-SEC-8": (
        "4.2a: the public content routes are now limited per address (CS-9, SD-112: fail-open behind a circuit "
        "breaker, the one exception to SD-40); 4.12a RD-15: QR scans and redemption starts are limited per "
        "participant and code misses per stall, failing closed; top-up and result upload are rate-limited "
        "when their endpoints arrive in Phase 4"
    ),
    "FR-TEAM-3": (
        "AUD-08: its only acceptance test (AT-ACC-08) proves the SAP ID digit count. The campus must come "
        "'from the Admin-maintained campus list', and no Admin campus management exists until Phase 4.1 "
        "(OD-14); the conditional gender field is untested."
    ),
    "FR-TEAM-9": (
        "TD-24: the external signup tests prove the required fields, but the SRS makes the gender field "
        "conditional (required only for accommodation, SRS L1440), which is untested until Phase 4.13 "
        "(OD-15); held with FR-TEAM-3, which has the same clause."
    ),
    "FR-TEAM-18": (
        "AUD-08: the SRS gives it no acceptance test. The only full-scope evidence (the AT-ACC-15 test in "
        "test_profile_reverification.py, which also cites FR-TEAM-18) proves the Unique User ID stays the "
        "same through an email change. 'Displayed on the participant's dashboard' (Team A) and 'safe to share "
        "with a team leader' are not yet proven."
    ),
    "FR-RBAC-6": (
        "4.3 plan H M-4: AT-RBAC-02 proves a Coordinator cannot view or modify foreign events on the event, "
        "schedule, staff and blocker routes; the registrations view (4.6a), check-in (4.6e), results (4.6f) "
        "and exports (4.14, FR-ANL-23) must each re-prove it before it is Tested."
    ),
    "NFR-PRIV-3": (
        "4.15a (RT-13): retention jobs SD-90/SD-92 built in 4.15a; export, purge and the Admin-configurable "
        "period are 4.15b (SD-94)."
    ),
    "FR-CNT-13": (
        "4.7a ET-19, 4.11a TU-17: the templates and registry for six of the 18 trigger rows exist (OTP for "
        "signup, OTP for password reset, password changed, staff initial credentials, external approval or "
        "rejection, top-up confirmed with terms), and 4.6d1 adds 'Registration cancelled by Admin'; the other "
        "triggers arrive with their slices (AT-CNT-05 is 4.6b's). Released when every row of "
        "FR_CNT_13_TRIGGERS names a registered template."
    ),
    "FR-CNT-8": (
        "4.7b1 (plan section 1): the public list, the dashboard feed and the platform-wide email to every "
        "ACTIVE participant are proven; email for an event-scoped announcement (FR-CNT-9) is slice 4.7b2 and "
        "is refused until then. Released when 4.7b2 proves it."
    ),
    "FR-API-10": (
        "4.2a CS-22 (TD-24), reworded by 4.2b EF-16: every public route built so far, the event feed and the "
        "schedule included, is cacheable with strong ETags and 304s; announcements joined it in 4.7b1, "
        "and 'survive a traffic spike' needs load evidence (AT-SYS-04, Phase 6)."
    ),
    "FR-LDG-8": (
        "4.4a LG-23 (TD-24): the engine proves its own postings are atomic with their audit row (AT-PAY-09 at "
        "the engine); 4.12a re-proves 'one transaction' for redemption (hold, reserve, settle and expiry); the "
        "other consumer slices (4.9 to 4.11) must each re-prove it (4.6b1a proves it for the registration "
        "confirmation: AT-PAY-09 with a real event), so the requirement is not yet fully evidenced."
    ),
    "FR-TOP-19b": (
        "4.4a review M-7: unset means spendable and the configuration shows null (proven at the API), but the "
        "'clear warning' clause is the Admin portal's, proven by Vitest, which srs_trace does not read."
    ),
    "FR-RBAC-4": (
        "4.4b plan section 1 (TD-24): every 4.4b Coin Manager action is audited with the five facts; 4.12a "
        "audits every stock adjustment with its actor, reason, counters and time; the pool (4.9) and top-up "
        "exception (4.11a) actions are still to come and must each re-prove it."
    ),
    "FR-RBAC-5": (
        "4.4b review M-3: both halves are proven for the manual credit, debit, adjustment and reversal paths, "
        "and an AST guard plus the ledger_verify converse check confine correction postings to the approval "
        "workflow; slice 4.8 (flag-raised reversals) and slice 4.11a (top-up reversals) add reversal paths that "
        "must each go through it before the requirement is Tested."
    ),
    "FR-PAY-7": (
        "4.5 plan PY-21 (TD-24): the webhook is idempotent at the payments core (one receipt per event, one "
        "transition, one callback; AT-PAY-04 at infrastructure scope), but 'no duplicate coins, confirmations or "
        "registrations' are consumer effects: 4.11a re-proved the coins for the TOPUP flow (AT-TOP-04, race "
        "R1) and 4.6b1a re-proves them for registration orders (one PAID, one reward per registration)."
    ),
    "FR-PAY-11": (
        "4.5 plan PY-21 (TD-24): the expiry job moves PENDING and INITIATED payments to EXPIRED (AT-PAY-05 at "
        "infrastructure scope), but 'any entity awaiting it remains unconfirmed' is each payable's own callback, "
        "proven per slice by the payable contract suite: re-proved for TOPUP by 4.11a (C-1 to C-7, race R2) and "
        "for registration orders by 4.6b1a; still to come for accommodation (4.13)."
    ),
    "FR-TOP-5": (
        "4.11a adoption M-5 (OD-01): ACTIVE is required to start a top-up and the TOPUP flow runs end to end "
        "with the signed fake gateway, but the live-gateway clause is FR-PAY-4's, which stays Partial until a "
        "real gateway is chosen."
    ),
    "FR-TOP-22": (
        "4.11a plan section 1 (TD-24): the API terms (four statements, the expiry date) and the confirmation "
        "email are proven; 'the top-up screen must state' is Team A's screen (Phase 5)."
    ),
    "FR-LDG-17": (
        "4.4b review M-3: a Coin Manager's reversal is held for an Admin and a direct reversal is refused "
        "(AT-PAY-16), proven for the 4.4b paths; slice 4.8 (flag-raised reversals) and slice 4.11a (top-up "
        "reversals) add reversal paths that must each re-prove it."
    ),
    "FR-REG-4": (
        "4.6a1 plan section 1 (TD-24): AT-REG-02 passes (one registration, reservation and line item per "
        "event) and 4.6b1a adds the Base Coin award and the QR, but the per-record team association comes "
        "with 4.6c."
    ),
    "FR-REG-6b": (
        "4.6b plan section 1 (TD-24): AT-REG-03b and AT-REG-21 pass for solo registrations, but step 4's "
        "'PENDING_TEAM_CONFIRMATION where invitations remain' needs teams (slice 4.6c)."
    ),
    # Slice 4.6e (plan section 1, TD-24): held where a half of the requirement belongs to a later slice.
    "FR-REG-29": (
        "4.6e plan section 1 (TD-24): the card (name, Unique User ID, event, registration, the scanned "
        "participant's own flag and state) is proven for solo registrations; the team name and members come "
        "with 4.6c1, which registers `attendance.card.team_provider`."
    ),
    "FR-REG-31": (
        "4.6e plan section 1 (TD-24): the per-event counts are proven; the section 14.2 funnel that reads them "
        "is 4.14a."
    ),
    "FR-API-31a": (
        "4.6e plan section 1 (TD-24): check-in is proven; lab check-in, attempt start and redemption are 4.8 "
        "and 4.12."
    ),
    "FR-API-31b": (
        "4.6e plan section 1 (TD-24): the check-in degraded mode (key lookup and key check-in) is proven; "
        "the lab, attempt and redemption degraded modes are 4.8 and 4.12."
    ),
    # Slice 4.6f (plan section 1, TD-24): held where a half of the requirement belongs to a later slice.
    # (FR-REG-43 released: 4.6d1 `corrections.reverse_linked` is integrated and the test double deleted.)
    "FR-REG-38": (
        "4.6f plan section 1 (TD-24): results for solo events are proven; 'placed teams' needs teams (4.6c1), "
        "and a TEAM event's submission is refused until 4.6f CP-5."
    ),
    "FR-REG-42": (
        "4.6f plan section 1 (TD-24): the blocker run at the real finalisation edge is proven with probe "
        "providers; the pending-team-confirmation provider is 4.6d's and the flagged-attempt provider is 4.8c's."
    ),
    "FR-CFG-17": (
        "4.6f plan section 1 (TD-24): the providers run at the real ADMIN_FINALIZED and SETTLED edges; the "
        "pending-team-confirmation provider is 4.6d's and the flagged-attempt provider is 4.8c's (AT-CFG-11)."
    ),
    "FR-LDG-9": (
        "4.12a plan section 1 (TD-24): AT-PAY-10 passes for two redemptions against one balance (route and "
        "race R2); 'a redemption concurrent with a prediction stake' needs slice 4.10's stake route."
    ),
    "NFR-PRIV-1": (
        "4.12a plan section 1 (TD-24): AT-RBAC-13 is its only acceptance test and passes for the redemption "
        "routes; every later slice that returns personal data must re-prove it."
    ),
    "FR-PRD-1": (
        "4.10 plan section 1 (TD-24): the Event Coin and Gamification SRS v1.1 was never supplied, so 'carried "
        "forward unchanged in substance' cannot be checked."
    ),
    "FR-PRD-2": (
        "4.10 review M-7: the market fields are built, but 'eligibility rules' is the FR-PRD-14 restriction "
        "only, and its registration checker is slices 4.6a and 4.6b's."
    ),
    "FR-PRD-5": (
        "4.10 adoption (SD-120 C3): markets close at their time and `close_open_markets(event)` closes the rest, "
        "but the call belongs inside the event's move to RESULTS_PENDING, which slice 4.6f builds."
    ),
    "FR-PRD-14": (
        "4.10 plan PR-10: the per-market restriction (default on, B-18 (a)) is enforced through a hook, and the "
        "registration checker that fills it is slices 4.6a and 4.6b's."
    ),
    # 4.14a1: FR-PRD-19 is released from HELD_PARTIAL: the active-holds report (FR-ANL-14) is built and tested.
    # 4.14a1 (plan A.1): what the first analytics slice cannot yet prove.
    "FR-ANL-1": "4.14a1 plan A.1: the Admin dashboard; the scoped subsets of the other roles are the owner's (C-1).",
    "FR-ANL-2": (
        "4.14a1 plan A.1: nine groups are built; Teams, Attendance, SideQuest and Challenges are 4.14a2's, after "
        "4.6c, 4.6e, 4.8c and 4.9."
    ),
    "FR-ANL-5": (
        "4.14a1 plan A.1: the Registered stage is real; Paid, Confirmed and Checked in are produced by 4.6b1 and "
        "4.6e (AT-ANL-01 re-runs in 4.14a2 on real transitions)."
    ),
    "FR-ANL-6": "4.14a1 plan A.1: drop-off arithmetic is proven on seeded states; real transitions in 4.14a2.",
    "FR-ANL-12": "4.14a1 plan A.1: the rounding-surplus line needs 4.6b1's team Base Coins (4.14a2).",
    "FR-SEC-2": (
        "4.14a1 plan A.1: indicators 2, 3 and 4 are built; the terminal, lookup-key and Proctor indicators are "
        "4.14a2's (4.8c)."
    ),
    "FR-PRD-21": (
        "4.10 review M-7: 'open markets they are eligible for' needs the registration checker of slices 4.6a "
        "and 4.6b; until it exists every participant is eligible."
    ),
    "FR-LDG-19": (
        "4.10 review M-7: prediction holds never expire (AT-PRD-16) and redemption holds expire (AT-PAY-18), but "
        "'returning the stock to inventory' is FR-RDM-14, slice 4.12."
    ),
    # 4.13b: FR-ACM-9 is released from HELD_PARTIAL: the warden-export half is built and tested (WX-16, WX-17).
    "FR-ACM-12": (
        "4.13a plan section 1: the API returns the computed charge and the verbatim notices before payment; the "
        "form that shows them is the participant website's (Team A)."
    ),
    "FR-ACM-12c": (
        "4.13a plan section 1: the config route carries the 'not pro-rated' statement verbatim; the form that "
        "states it is the participant website's (Team A)."
    ),
    # 4.14b1 (plan 4.14b B.1): the per-flow reconciliation report is built, so FR-LDG-18 and FR-ACM-14 are
    # released; the requirements below are built in part and held until 4.14b2 or the owner.
    "FR-ANL-16a": (
        "4.14b1 plan B.1: the six order checks are built and proven; rows 2 and 5 can only arise through 4.6b1's "
        "PAID path (AT-PAY-24, AT-REG-22, 4.14b2)."
    ),
    "FR-ANL-17": (
        "4.14b1 plan B.1: the Admin apply route is proven on the ACCOMMODATION flow; the REGISTRATION effect "
        "needs 4.6b1's payable (AT-PAY-26)."
    ),
    "FR-ANL-20": (
        "4.14b1 plan B.1: the close-out engine, the marker and every check whose source exists are built; the "
        "SETTLED, flag, vendor-reconciliation and expiry checks are 4.14b2 and answer NOT_BUILT, which blocks."
    ),
    "FR-ANL-21": (
        "4.14b1 plan B.1: registrations, participants, payments, the ledger and predictions are exported; "
        "attendance (4.6e), SideQuest attempts (4.8) and challenge assignments (4.9) are later."
    ),
    "FR-ANL-23": (
        "4.14b1 plan C-2 (and 4.6e TD-24): the Event Coordinator scoped export (including attendance via "
        "`attendance.selectors`) is the owner's question; every 4.14 export is Admin only."
    ),
}

# Acceptance tests the owner holds at Partial even when a full-scope test cites them, because the test's
# expected result reaches beyond what exists yet. ID -> reason. A held AT is also not "fully tested" for the
# requirements that cite it (requirement_status). Keep this narrow.
# AT-SEC-07 is deliberately NOT held (AUD-08): its text ("filename ... System-generated, not taken from the
# upload") is generic and is fully proven for the only upload path that exists (the ID document); FR-SEC-1
# stays Partial through AT-SEC-06 and the other upload paths. Every upload path added later (Phase 4) must
# cite AT-SEC-07 in its own test, or AT-SEC-07 is added here.
HELD_PARTIAL_ATS: dict[str, str] = {
    "AT-ANL-01": "4.14a1 plan A.1: stages and drop-off proven on seeded states; real transitions in 4.14a2.",
    "AT-ANL-03": "4.14a1 plan A.1: balances proven; the rounding surplus of team splitting is 4.14a2's.",
    "AT-PRD-17": "4.14a1 plan A.1: the active-holds half; the close-out half is 4.14b.",
    "AT-SEC-01": _SEC5_HOLD,
    "AT-RBAC-20": (
        "AUD-08, updated after slice 4.3: the SRS result is 'every permission held, with scope and expiry'; "
        "the grants view shows event scopes since 4.3, and the lab-session scope arrives in 4.8."
    ),
    # Deliberate change (4.6b1a): AT-PAY-09 leaves the hold; the registration confirmation is a real business
    # event (tests/registrations/test_confirmation.py).
    "AT-TOP-11b": (
        "4.4a review M-7: the null expiry and the spendable result are proven at the API; the portal warning "
        "the AT also expects is proven by Vitest, which srs_trace does not read."
    ),
    "AT-RDM-15": (
        "4.12a plan section 1: the stock flags are proven per pool at the API; the portal banner the AT also "
        "expects is proven by Vitest, which srs_trace does not read."
    ),
    "AT-RDM-16": (
        "4.12a plan section 1: lookup returns name, item and reference and writes nothing, and confirm needs "
        "the reference; 'the preview comes before Confirm' is the portal's, proven by Vitest."
    ),
    "AT-RDM-19": (
        "4.12a plan section 1: selection and code give identical entries and state, and the stall account is "
        "recorded; the operating staff member's own identity is slice 4.12b's (FR-RDM-12d)."
    ),
    "AT-RDM-20": (
        "4.12a plan section 1: no route takes a client time or a batch; 'Not confirmed' with nothing kept for "
        "later is the portal's, proven by Vitest, which srs_trace does not read."
    ),
    "AT-ACM-06": (
        "4.13a plan section 1: the total is computed by the server and returned before payment; 'shown' is the "
        "participant website's screen (Team A)."
    ),
    "AT-ANL-09": (
        "4.14b1 plan B.1: the close-out engine is proven with stood-in checks; the full report needs 4.14b2."
    ),
    "AT-ANL-07": (
        "4.14b1 plan C-2: the Event Coordinator's scoped export is the owner's question (FR-ANL-23)."
    ),
    "AT-TOP-12": (
        "4.11a plan section 1: the terms payload and the confirmation email carry the four statements; the "
        "top-up screen the AT also inspects is Team A's (Phase 5)."
    ),
}


def requirement_status(
    rid: str,
    ats: list[str],
    cit: Citations,
    held: dict[str, str] | None = None,
    held_ats: dict[str, str] | None = None,
) -> str:
    """Tested only when the evidence is complete; anything weaker is Partial.

    * Has SRS acceptance tests -> Tested only if every one of them is fully tested.
    * Has none -> Tested only if a full-scope test cites the requirement directly.
    * Any other evidence (infrastructure-scope citation, some but not all ATs, a direct citation while its
      ATs are untested) -> Partial.
    * Listed in `held` (default `HELD_PARTIAL`) -> never more than Partial.
    * An acceptance test listed in `held_ats` (default `HELD_PARTIAL_ATS`) is not fully tested.
    """
    held = HELD_PARTIAL if held is None else held
    held_ats = HELD_PARTIAL_ATS if held_ats is None else held_ats
    complete = (
        all(a in cit.full and a not in held_ats for a in ats)
        if ats
        else rid in cit.full
    )
    if complete and rid not in held:
        return "Tested"
    if (
        rid in cit.full
        or rid in cit.infra
        or any(a in cit.full or a in cit.infra for a in ats)
    ):
        return "Partial"
    return "Pending"


def at_status(aid: str, cit: Citations, held_ats: dict[str, str] | None = None) -> str:
    held_ats = HELD_PARTIAL_ATS if held_ats is None else held_ats
    if aid in cit.full and aid not in held_ats:
        return "Tested"
    if (
        aid in cit.full or aid in cit.infra
    ):  # a held AT with any evidence is capped at Partial
        return "Partial"
    return "Pending"


# --------------------------------------------------------------------------- analysis


def integrity(doc: Doc) -> dict:
    by_prefix: dict[str, list[Req]] = collections.defaultdict(list)
    for rid in doc.req_order:
        r = doc.reqs[rid]
        by_prefix[r.prefix].append(r)
    gaps: dict[str, list[int]] = {}
    out_of_order: list[tuple[str, int, str]] = []
    for prefix, items in by_prefix.items():
        nums = {r.num for r in items}
        missing = [n for n in range(1, max(nums) + 1) if n not in nums]
        if missing:
            gaps[prefix] = missing
        best: Req | None = None
        for r in items:
            if best is not None and r.key < best.key:
                out_of_order.append((r.rid, r.line, best.rid))
            if best is None or r.key > best.key:
                best = r
    orphan_letters = []
    for rid in doc.req_order:
        r = doc.reqs[rid]
        if r.suffix:
            parent = f"{r.prefix}-{r.num}"
            if parent in doc.reqs:
                ps = doc.reqs[parent].section
                # Flag only when neither section contains the other (e.g. FR-TEAM-15 in §6.2.2 vs 15a in §6.2.3);
                # FR-RBAC-3a in §2.1.1 under FR-RBAC-3 in §2.1 is ordinary nesting.
                if ps not in section_chain(
                    r.section
                ) and r.section not in section_chain(ps):
                    orphan_letters.append((rid, r.section, parent, ps))
    referenced_undefined = sorted(
        (k, v) for k, v in doc.refs.items() if k not in doc.reqs
    )
    at_cited: set[str] = set()
    for at in doc.ats.values():
        at_cited.update(at.req_ids)
    no_at = [rid for rid in doc.req_order if rid not in at_cited]
    at_req_undefined = [
        (a.aid, x) for a in doc.ats.values() for x in a.req_ids if x not in doc.reqs
    ]
    at_section_only = [
        a.aid for a in doc.ats.values() if not a.req_ids and a.section_refs
    ]
    at_refs_undefined = sorted(
        (k, v) for k, v in doc.at_refs.items() if k not in doc.ats
    )
    b_ids = [d for d in doc.decision_order if d.startswith("B-")]
    b_nums = [int(d[2:]) for d in b_ids]
    b_gaps = [n for n in range(1, max(b_nums) + 1) if n not in b_nums] if b_nums else []
    b_out_of_order = [
        b_ids[i] for i in range(1, len(b_nums)) if b_nums[i] < max(b_nums[:i])
    ]
    return {
        "by_prefix": by_prefix,
        "gaps": gaps,
        "out_of_order": out_of_order,
        "orphan_letters": orphan_letters,
        "referenced_undefined": referenced_undefined,
        "no_at": no_at,
        "at_req_undefined": at_req_undefined,
        "at_section_only": at_section_only,
        "at_refs_undefined": at_refs_undefined,
        "b_gaps": b_gaps,
        "b_out_of_order": b_out_of_order,
    }


def compress(ids: list[str]) -> str:
    return ", ".join(ids) if ids else "none"


def fmt_ranges(nums: list[int]) -> str:
    if not nums:
        return "none"
    out, start, prev = [], nums[0], nums[0]
    for n in nums[1:] + [None]:  # type: ignore[list-item]
        if n is not None and n == prev + 1:
            prev = n
            continue
        out.append(f"{start}" if start == prev else f"{start}–{prev}")
        if n is not None:
            start = prev = n
    return ", ".join(out)


def stats_markdown(doc: Doc) -> str:
    ig = integrity(doc)
    fr = [r for r in doc.reqs.values() if r.kind == "FR"]
    nfr = [r for r in doc.reqs.values() if r.kind == "NFR"]
    L: list[str] = []
    L.append(
        f"_Generated by `scripts/srs_trace.py` from `{doc.path.relative_to(ROOT).as_posix()}` "
        f"(sha256 `{doc.sha256}`, {doc.nbytes:,} bytes, {len(doc.lines) - (1 if doc.lines[-1] == '' else 0):,} lines). "
        "Do not edit by hand._"
    )
    L.append("")
    L.append("**Totals (Method A — structural parser)**")
    L.append("")
    L.append("| Item | Count |")
    L.append("|---|---:|")
    L.append(f"| Requirement definitions (FR + NFR) | {len(doc.reqs)} |")
    L.append(f"| — functional (FR) | {len(fr)} |")
    L.append(f"| — non-functional (NFR) | {len(nfr)} |")
    L.append(f"| Acceptance tests (AT rows in §17) | {len(doc.ats)} |")
    L.append(
        f"| Appendix A decisions | {sum(1 for d in doc.decision_order if d.startswith('A-'))} |"
    )
    L.append(
        f"| Appendix B builder's calls | {sum(1 for d in doc.decision_order if d.startswith('B-'))} |"
    )
    L.append(f"| In-body builder's-call boxes | {len(doc.boxes)} |")
    L.append(f"| §2.4 permission-matrix capability rows | {len(doc.matrix_rows)} |")
    L.append(f"| §4.5 platform settings rows | {len(doc.settings_rows)} |")
    L.append(f"| §15 endpoints (method + path) | {len(doc.endpoints)} |")
    L.append(f"| §15.5 error codes | {len(doc.error_codes)} |")
    L.append(f"| §16.2 named entities | {len(doc.entities)} |")
    L.append(f"| §18 checklist items | {len(doc.checklist)} |")
    L.append("")
    L.append("**Cross-check (Method B — naive line-prefix counting, no parser)**")
    L.append("")
    L.append("| Check | Method A | Method B | Agree |")
    L.append("|---|---:|---:|:--:|")
    a_defs = len(doc.reqs) + len(doc.req_dupes)
    b_defs = doc.method_b["fr_nfr_line_prefix"]
    L.append(
        f"| Lines starting `**FR-` / `**NFR-` vs parsed definitions | {a_defs} | {b_defs} | {'yes' if a_defs == b_defs else 'NO'} |"
    )
    any_bold = doc.method_b["bold_dot_anywhere"]
    L.append(
        f"| Bold `**ID.**` tokens anywhere vs parsed definitions | {a_defs} | {any_bold} | {'yes' if a_defs == any_bold else 'NO'} |"
    )
    a_at = len(doc.ats) + len(doc.at_dupes)
    b_at = doc.method_b["at_line_prefix"]
    L.append(
        f"| Lines starting `\\| AT-` vs parsed AT rows | {a_at} | {b_at} | {'yes' if a_at == b_at else 'NO'} |"
    )
    L.append("")
    L.append(
        "**Requirements per prefix** (numbering gaps are numbers absent between 1 and the highest number used)"
    )
    L.append("")
    L.append("| Prefix | Defined | Highest no. | Lettered IDs | Numbering gaps |")
    L.append("|---|---:|---:|---:|---|")
    for prefix in sorted(ig["by_prefix"], key=lambda p: (p.startswith("NFR"), p)):
        items = ig["by_prefix"][prefix]
        L.append(
            f"| {prefix} | {len(items)} | {max(r.num for r in items)} | "
            f"{sum(1 for r in items if r.suffix)} | {fmt_ranges(ig['gaps'].get(prefix, []))} |"
        )
    L.append("")
    L.append("**Acceptance tests per §17 group**")
    L.append("")
    L.append("| Group | Title | ATs | ID prefixes |")
    L.append("|---|---|---:|---|")
    groups: dict[str, list[AcceptanceTest]] = collections.defaultdict(list)
    for aid in doc.at_order:
        groups[doc.ats[aid].group].append(doc.ats[aid])
    for g in sorted(groups, key=lambda s: [int(x) for x in s.split(".")]):
        pref = collections.Counter(a.area for a in groups[g])
        L.append(
            f"| §{g} | {doc.sections.get(g, '')} | {len(groups[g])} | "
            + ", ".join(f"{k} ({v})" for k, v in sorted(pref.items()))
            + " |"
        )
    L.append("")
    L.append("**ID integrity**")
    L.append("")
    L.append(
        f"- Duplicate requirement definitions: {compress([f'{r} (L{ln})' for r, ln in doc.req_dupes])}"
    )
    L.append(
        f"- Duplicate AT IDs: {compress([f'{a} (L{ln})' for a, ln in doc.at_dupes])}"
    )
    L.append(
        f"- Definitions not at line start: {compress([f'{r} (L{ln})' for r, ln in doc.defs_not_at_line_start])}"
    )
    L.append(
        f"- AT rows without exactly 4 cells: {compress([f'{a} (L{ln}, {n} cells)' for a, ln, n in doc.at_bad_rows])}"
    )
    ooo: dict[str, list[tuple[str, int, str]]] = collections.defaultdict(list)
    for r, ln, prev in ig["out_of_order"]:
        ooo[doc.reqs[r].prefix].append((r, ln, prev))
    L.append(
        f"- Out-of-order definitions (an ID defined after a higher-numbered ID of the same prefix): "
        f"**{len(ig['out_of_order'])}**, in {len(ooo)} prefixes:"
    )
    for prefix, items in ooo.items():
        lines_ = [ln for _, ln, _ in items]
        L.append(
            f"  - {prefix} ({len(items)}): {', '.join(r for r, _, _ in items)} — lines L{min(lines_)}–L{max(lines_)}, "
            f"after {items[0][2]}"
        )
    orphan_by_parent: dict[str, list[str]] = collections.defaultdict(list)
    orphan_sec: dict[str, tuple[str, str]] = {}
    for r, s, p, ps in ig["orphan_letters"]:
        orphan_by_parent[p].append(r)
        orphan_sec[p] = (s, ps)
    L.append(
        "- Lettered IDs defined in a section unrelated to their numeric parent (possible numbering collision): "
        + compress(
            [
                f"{', '.join(v)} (§{orphan_sec[p][0]}) vs parent {p} (§{orphan_sec[p][1]})"
                for p, v in orphan_by_parent.items()
            ]
        )
    )
    L.append(
        f"- FR/NFR IDs referenced but never defined: "
        + compress(
            [
                f"{k} (L{', L'.join(map(str, v[:3]))})"
                for k, v in ig["referenced_undefined"]
            ]
        )
    )
    L.append(
        f"- AT IDs referenced but never defined: "
        + compress(
            [
                f"{k} (L{', L'.join(map(str, v[:3]))})"
                for k, v in ig["at_refs_undefined"]
            ]
        )
    )
    L.append(
        f"- AT Req cells citing undefined IDs: {compress([f'{a}→{x}' for a, x in ig['at_req_undefined']])}"
    )
    L.append(
        f"- ATs whose Req cell cites only a section (no FR/NFR ID): {len(ig['at_section_only'])} — "
        + compress(ig["at_section_only"])
    )
    L.append(
        f"- Requirements not cited by any AT: **{len(ig['no_at'])}** of {len(doc.reqs)} "
        "(listed per row in `REQUIREMENT_TRACEABILITY.md` as `No SRS AT`)"
    )
    L.append(
        f"- Appendix B numbering gaps: {fmt_ranges(ig['b_gaps'])}; out-of-order entries: {compress(ig['b_out_of_order'])}"
    )
    statuses = collections.Counter(
        doc.decisions[d].status for d in doc.decision_order if d.startswith("B-")
    )
    L.append(
        "- Appendix B status: "
        + ", ".join(f"{k} {v}" for k, v in sorted(statuses.items()))
    )
    return "\n".join(L)


# --------------------------------------------------------------------------- rendering


def clean_md(s: str, limit: int | None = 170) -> str:
    s = re.sub(r"\*\*|~~", "", s)
    s = re.sub(r"(?<![\w*])\*(?!\s)([^*]+?)\*(?![\w*])", r"\1", s)
    s = " ".join(s.split())
    if limit:
        m = re.search(r"(?<=[a-z0-9)\]`'\"])\.(?:\s|$)", s)
        if m and m.start() >= 30:
            s = s[: m.start() + 1]
        if len(s) > limit:
            s = s[:limit].rsplit(" ", 1)[0] + "…"
    return s.replace("|", "\\|")


def cell(s: str | None) -> str:
    if s is None or s == "":
        return "—"
    return s.replace("|", "\\|").replace("\n", " ")


def render_matrix(doc: Doc, mapping: Mapping) -> tuple[str, list[str]]:
    problems: list[str] = []
    origins = origin_index(doc, mapping)
    cit = collect_test_citations(doc)
    for cid, where in cit.unknown:
        problems.append(f"test cites an ID not defined in the SRS: {cid} ({where})")
    for scope, where in cit.bad_scopes:
        problems.append(
            f"srs marker with invalid scope {scope!r} ({where}); use one of {VALID_SCOPES}"
        )
    for rid in HELD_PARTIAL:
        if rid not in doc.reqs:
            problems.append(f"HELD_PARTIAL names an ID not defined in the SRS: {rid}")
    for aid in HELD_PARTIAL_ATS:
        if aid not in doc.ats:
            problems.append(
                f"HELD_PARTIAL_ATS names an ID not defined in the SRS: {aid}"
            )
    ig = integrity(doc)
    at_by_req: dict[str, list[str]] = collections.defaultdict(list)
    for aid in doc.at_order:
        for rid in doc.ats[aid].req_ids:
            at_by_req[rid].append(aid)
    statuses = {
        rid: requirement_status(rid, at_by_req.get(rid, []), cit)
        for rid in doc.req_order
    }

    L: list[str] = []
    L.append("# Requirement Traceability Matrix")
    L.append("")
    L.append(
        "> **Generated file — do not edit by hand.** Produced by `scripts/srs_trace.py render` from "
        f"`docs/TECHFIESTA26-ADMIN-PORTAL-SRS.md` (sha256 `{doc.sha256[:16]}…`) and the hand-authored mapping "
        "`docs/traceability/map.toml`. Edit the mapping, then re-render. `scripts/srs_trace.py check` fails "
        "if this file is stale."
    )
    L.append("")
    L.append("## How to read this matrix")
    L.append("")
    L.append("| Column | Meaning |")
    L.append("|---|---|")
    L.append(
        "| **Req ID** | The SRS identifier, exactly as defined. Every row is class **SRS-REQ** (normative SRS text). |"
    )
    L.append(
        "| **§ (line)** | SRS section and line number of the definition, for spot-checking. |"
    )
    L.append(
        "| **Summary** | First sentence of the requirement, abridged. The SRS text governs. |"
    )
    L.append(
        "| **Origin** | Appendix A decisions (`A-xx`, binding) and Appendix B builder's calls (`B-xx`, with status) that this requirement derives from. Explicit citations are parsed from Appendix A/B; the remainder are mapped by hand in `map.toml` `[origins]`. Overruled and superseded calls are excluded. |"
    )
    L.append(
        "| **Module** | The SRS §1.7 module that owns it (cross-cutting rows say so). |"
    )
    L.append(
        "| **DB entity** | The §16 entity that holds it. `PROPOSED: … (TB-xx)` marks an entity the SRS does **not** define — an engineering recommendation registered in `OPEN_DECISIONS.md`, pending approval. |"
    )
    L.append(
        "| **API** | The §15 endpoint(s). `PROPOSED: … (TB-xx)` marks an endpoint the SRS does not list. `None (…)` marks a deliberate absence the SRS requires. |"
    )
    L.append(
        "| **Permission / role** | §2.4 matrix cell(s) or §2.1.1 named permission; `System` = no human actor (job, consequence, webhook). |"
    )
    L.append(
        "| **Acceptance tests** | AT IDs whose §17 Req column cites this requirement (explicit citations only). `No SRS AT` = the SRS gives no acceptance test; Phase 6 must add one. |"
    )
    L.append(
        "| **Status** | Read from the test suite (`backend/tests`): a test named `test_AT_<AREA>_<NN>_…`, or an `@pytest.mark.srs(...)` marker, cites what it proves. **`Tested`** = complete evidence: every SRS acceptance test citing the requirement is fully tested, or, where the SRS gives none, a full-scope test cites it directly. **`Partial`** = some evidence only (infrastructure-scope tests, or not all of its ATs). **`Pending`** = no test yet. `Partial` is never reported as done. |"
    )
    for rid, reason in HELD_PARTIAL.items():
        L.append(f"| **Held at Partial: {rid}** | {cell(reason)} |")
    for aid, reason in HELD_PARTIAL_ATS.items():
        L.append(f"| **Held at Partial (acceptance test): {aid}** | {cell(reason)} |")
    L.append("")
    status_counts = collections.Counter(statuses.values())
    unconfirmed_only = [
        rid
        for rid in doc.req_order
        if origins.get(rid)
        and all(
            lbl.startswith("B-") and lbl.endswith("(unconfirmed)")
            for lbl in origins[rid]
        )
    ]
    L.append(
        f"**Coverage at generation time:** {len(doc.reqs)} requirements; {len(doc.reqs) - len(ig['no_at'])} cited by at least one SRS acceptance test; "
        f"{len(ig['no_at'])} with `No SRS AT`; {status_counts['Tested']} `Tested`; "
        f"{status_counts['Partial']} `Partial`; {status_counts['Pending']} `Pending`; "
        f"{len(unconfirmed_only)} resting only on unconfirmed builder's calls (§5)."
    )
    L.append("")
    L.append("## Contents")
    L.append("")
    L.append("1. Requirements by section")
    L.append("2. Acceptance-test index")
    L.append(
        "3. Normative non-ID content (permission matrix, settings, endpoints, error codes, entities, checklist)"
    )
    L.append("4. Appendix A / B register with linked requirements")
    L.append("5. Requirements resting only on unconfirmed builder's calls")
    L.append("")
    L.append("## 1. Requirements by section")
    L.append("")
    header = (
        "| Req ID | § (line) | Summary | Origin | Module | DB entity | API | Permission / role | Acceptance tests | Status |\n"
        "|---|---|---|---|---|---|---|---|---|---|"
    )
    current_top = None
    for rid in doc.req_order:
        r = doc.reqs[rid]
        top = top_of(r.section)
        if top != current_top:
            current_top = top
            L.append("")
            L.append(f"### §{top} {doc.sections.get(top, '')}")
            L.append("")
            L.append(header)
        res = mapping.resolve(r)
        for field in Mapping.FIELDS:
            if not res[field]:
                problems.append(f"unmapped {field}: {rid} (§{r.section})")
        ats = at_by_req.get(rid, [])
        at_cell = ", ".join(ats) if ats else "No SRS AT"
        status = statuses[rid]
        orig = "; ".join(origins.get(rid, [])) or "—"
        summary = clean_md(r.text)
        if res.get("note"):
            summary += f" _[Note: {cell(res['note'])}]_"
        L.append(
            f"| {rid} | {r.section} (L{r.line}) | {summary} | {cell(orig)} | {cell(res['module'])} | "
            f"{cell(res['entity'])} | {cell(res['api'])} | {cell(res['perm'])} | {at_cell} | {status} |"
        )
    L.append("")

    # 2. AT index
    L.append("## 2. Acceptance-test index")
    L.append("")
    L.append(
        "Every §17 acceptance test, with the requirements its Req column cites (ranges expanded) and any section-only references."
    )
    L.append("")
    current_group = None
    for aid in doc.at_order:
        a = doc.ats[aid]
        if a.group != current_group:
            current_group = a.group
            L.append("")
            L.append(f"### §{a.group} {doc.sections.get(a.group, '')}")
            L.append("")
            L.append("| AT ID | Line | Test (abridged) | Req (as cited) | Status |")
            L.append("|---|---|---|---|---|")
        L.append(
            f"| {aid} | L{a.line} | {clean_md(a.test, 120)} | {cell(a.req_raw)} | {at_status(aid, cit)} |"
        )
    L.append("")

    # 3. Non-ID content
    L.append("## 3. Normative non-ID content")
    L.append("")
    L.append(
        "These items are normative but carry no FR/NFR identifier. They are traced to their governing requirement so nothing is lost."
    )
    L.append("")
    L.append(
        f"### 3.1 Permission matrix (§2.4) — {len(doc.matrix_rows)} capability rows"
    )
    L.append("")
    L.append(
        "Governing requirements: FR-RBAC-3, FR-RBAC-3d (role-level capability), FR-RBAC-13 (absolute rows). "
        "Legend: `Y` permitted · `A` needs Admin approval · `S` within assigned scope · `—` denied."
    )
    L.append("")
    L.append(
        "| Group | Capability | Admin | Coin Mgr | SQ Mgr | Event Coord | Volunteer | Vendor | Participant | Proctor perm. | Line |"
    )
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    for row in doc.matrix_rows:
        L.append(
            f"| {row['group']} | {row['capability']} | "
            + " | ".join(cell(c) for c in row["cells"])
            + f" | L{row['line']} |"
        )
    L.append("")
    L.append(f"### 3.2 Platform-wide settings (§4.5) — {len(doc.settings_rows)} rows")
    L.append("")
    L.append(
        "Governing requirements: FR-CFG-12 (configurable), FR-CFG-13 (audited), FR-CFG-14/15 (non-retroactive, versioned). "
        "Entity: `PROPOSED: PlatformSettings + history (TB-02)` — the SRS names a versioned `Configuration` entity (FR-DATA-18) but defines no fields."
    )
    L.append("")
    L.append("| Setting | SRS default | Notes / cited requirement | Line |")
    L.append("|---|---|---|---|")
    for row in doc.settings_rows:
        L.append(
            f"| {cell(row['setting'])} | {cell(row['default'])} | {cell(row['notes'])} | L{row['line']} |"
        )
    L.append("")
    L.append(
        f"### 3.3 Endpoints listed in §15 — {len(doc.endpoints)} method/path pairs"
    )
    L.append("")
    L.append(
        "Endpoints absent from this list but needed by a requirement appear in §1 as `PROPOSED: … (TB-xx)`."
    )
    L.append("")
    L.append("| Method | Path | § | Purpose / role (as written) | Line |")
    L.append("|---|---|---|---|---|")
    for ep in doc.endpoints:
        L.append(
            f"| {ep['method']} | `{ep['path']}` | {ep['section']} | {clean_md(ep['note'], 140)} | L{ep['line']} |"
        )
    L.append("")
    L.append(f"### 3.4 Error codes (§15.5) — {len(doc.error_codes)} codes")
    L.append("")
    L.append("Governing requirements: FR-API-5, FR-API-28 (at least these codes).")
    L.append("")
    L.append("| Code | Meaning (as written) | Line |")
    L.append("|---|---|---|")
    for ec in doc.error_codes:
        L.append(f"| `{ec['code']}` | {clean_md(ec['meaning'], 140)} | L{ec['line']} |")
    L.append("")
    L.append(f"### 3.5 Entities defined in §16.2 — {len(doc.entities)} names")
    L.append("")
    L.append(
        "Entities drawn only in the §16.1 diagram (`AttendanceRecord`, `EventResult`, `Configuration`) or referenced without "
        "definition are analysed in `SRS_ANALYSIS.md` §6."
    )
    L.append("")
    L.append("| Entity | §16.2 heading | Line |")
    L.append("|---|---|---|")
    for e in doc.entities:
        L.append(f"| {e['name']} | {cell(e['heading'])} | L{e['line']} |")
    L.append("")
    L.append(
        f"### 3.6 Deployment and release checklist (§18) — {len(doc.checklist)} items"
    )
    L.append("")
    L.append("| § | Item (as written) | Line |")
    L.append("|---|---|---|")
    for c in doc.checklist:
        L.append(f"| {c['section']} | {clean_md(c['item'], 200)} | L{c['line']} |")
    L.append("")

    # 4. Decisions
    L.append("## 4. Appendix A / B register with linked requirements")
    L.append("")
    L.append(
        "`Linked requirements` = IDs cited in the decision column (parsed, ranges expanded) plus hand-mapped IDs from "
        "`map.toml` `[origins]`. Analyst notes flag conflicts recorded in `SRS_ANALYSIS.md` §4."
    )
    L.append("")
    L.append(
        "| ID | Status | Decision / call (abridged) | Linked requirements | Analyst note | Line |"
    )
    L.append("|---|---|---|---|---|---|")
    for did in doc.decision_order:
        d = doc.decisions[did]
        linked = list(d.cited_ids) + [
            x for x in mapping.origins.get(did, []) if x not in d.cited_ids
        ]
        for x in linked:
            if x not in doc.reqs:
                problems.append(f"{did} links undefined requirement {x}")
        L.append(
            f"| {did} | {d.status} | {clean_md(d.decision_text, 150)} | {compress(linked) if linked else '—'} | "
            f"{cell(mapping.decision_notes.get(did, ''))} | L{d.line} |"
        )
    L.append("")

    # 5. Requirements whose only recorded origin is an unconfirmed builder's call
    L.append("## 5. Requirements resting only on unconfirmed builder's calls")
    L.append("")
    L.append(
        "These are normative SRS text, but the only decision behind each is an Appendix B call the owner has not "
        "confirmed (no Appendix A decision corroborates it). They are buildable as written; they are listed so the "
        "owner can confirm or override them before the module that implements them is planned."
    )
    L.append("")
    L.append("| Req ID | § | Builder's call | Summary |")
    L.append("|---|---|---|---|")
    for rid in unconfirmed_only:
        r = doc.reqs[rid]
        L.append(
            f"| {rid} | {r.section} | {', '.join(x.split(' ')[0] for x in origins[rid])} | {clean_md(r.text, 120)} |"
        )
    L.append("")
    return "\n".join(L) + "\n", problems


def splice_analysis(text: str, block: str) -> str:
    start = text.index(BEGIN_MARK) + len(BEGIN_MARK)
    end = text.index(END_MARK)
    return text[:start] + "\n" + block + "\n" + text[end:]


# --------------------------------------------------------------------------- commands


def cmd_stats(args) -> int:
    doc = load(args.srs)
    print(stats_markdown(doc))
    return 0


def cmd_render(args) -> int:
    doc = load(args.srs)
    mapping = Mapping(args.map)
    matrix, problems = render_matrix(doc, mapping)
    MATRIX_PATH.write_text(matrix, encoding="utf-8", newline="\n")
    print(f"wrote {MATRIX_PATH.relative_to(ROOT).as_posix()} ({len(matrix):,} chars)")
    if ANALYSIS_PATH.exists():
        text = ANALYSIS_PATH.read_text(encoding="utf-8")
        if BEGIN_MARK in text and END_MARK in text:
            ANALYSIS_PATH.write_text(
                splice_analysis(text, stats_markdown(doc)),
                encoding="utf-8",
                newline="\n",
            )
            print(
                f"updated generated block in {ANALYSIS_PATH.relative_to(ROOT).as_posix()}"
            )
    for p in problems:
        print(f"WARNING: {p}", file=sys.stderr)
    return 1 if problems else 0


def cmd_check(args) -> int:
    doc = load(args.srs)
    mapping = Mapping(args.map)
    failures: list[str] = []
    notes: list[str] = []
    expected_sha = mapping.meta.get("srs_sha256")
    if expected_sha and expected_sha != doc.sha256:
        failures.append(
            f"SRS sha256 {doc.sha256} differs from map.toml meta.srs_sha256 {expected_sha}"
        )
    if doc.req_dupes:
        failures.append(f"duplicate requirement IDs: {doc.req_dupes}")
    if doc.at_dupes:
        failures.append(f"duplicate AT IDs: {doc.at_dupes}")
    if doc.at_bad_rows:
        failures.append(f"malformed AT rows: {doc.at_bad_rows}")
    for key in mapping.reqs:
        if key not in doc.reqs:
            failures.append(f"map.toml [req] key {key} is not a defined requirement")
    for key in mapping.origins:
        if key not in doc.decisions:
            failures.append(
                f"map.toml [origins] key {key} is not an Appendix A/B entry"
            )
    for key in mapping.sections:
        if key not in doc.sections:
            failures.append(
                f"map.toml [section] key {key} is not an SRS section number"
            )
    matrix, problems = render_matrix(doc, mapping)
    failures.extend(problems)
    if not MATRIX_PATH.exists() or MATRIX_PATH.read_text(encoding="utf-8") != matrix:
        failures.append(
            "REQUIREMENT_TRACEABILITY.md is stale — run `srs_trace.py render`"
        )
    if ANALYSIS_PATH.exists():
        text = ANALYSIS_PATH.read_text(encoding="utf-8")
        if BEGIN_MARK in text and END_MARK in text:
            if splice_analysis(text, stats_markdown(doc)) != text:
                failures.append(
                    "SRS_ANALYSIS.md generated block is stale — run `srs_trace.py render`"
                )
        else:
            failures.append("SRS_ANALYSIS.md lacks the generated-block markers")
    else:
        notes.append("SRS_ANALYSIS.md not present yet")
    tb_used = set(TB_RE.findall(mapping.raw_text))
    if DECISIONS_PATH.exists():
        tb_defined = set(
            re.findall(
                r"^\|\s*(TB-\d{2})\s*\|",
                DECISIONS_PATH.read_text(encoding="utf-8"),
                re.M,
            )
        )
        missing = sorted(tb_used - tb_defined)
        if missing:
            failures.append(
                f"TB IDs used in map.toml but not registered in OPEN_DECISIONS.md: {missing}"
            )
    else:
        notes.append("OPEN_DECISIONS.md not present yet; TB registration not checked")
    ig = integrity(doc)
    print(
        f"requirements: {len(doc.reqs)} | acceptance tests: {len(doc.ats)} | "
        f"unmapped: {sum(1 for p in problems if p.startswith('unmapped'))} | duplicates: {len(doc.req_dupes) + len(doc.at_dupes)} | "
        f"referenced-but-undefined IDs: {len(ig['referenced_undefined'])} | requirements without SRS AT: {len(ig['no_at'])}"
    )
    for n in notes:
        print(f"note: {n}")
    for f in failures:
        print(f"FAIL: {f}")
    print("check: " + ("FAILED" if failures else "OK"))
    return 1 if failures else 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    ap.add_argument("--srs", type=Path, default=DEFAULT_SRS)
    ap.add_argument("--map", type=Path, default=DEFAULT_MAP)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("stats")
    sub.add_parser("render")
    sub.add_parser("check")
    args = ap.parse_args(argv)
    return {"stats": cmd_stats, "render": cmd_render, "check": cmd_check}[args.cmd](
        args
    )


if __name__ == "__main__":
    sys.exit(main())
