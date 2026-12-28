# SPDX-FileCopyrightText: 2026 kakabus125
# SPDX-License-Identifier: AGPL-3.0-only
# See NOTICE in the project root for additional terms under AGPLv3 section 7.

"""Portable exports. Untrusted memo and label text is never executable markup."""

import csv
import io
import json
import os
import re
import tempfile
import zipfile
from pathlib import Path
from xml.etree import ElementTree as ET
from xml.sax.saxutils import escape

from .model import Invalid
from . import compat
from .viewer import report_page


def dump(x):
    return json.dumps(x, ensure_ascii=False, indent=2, allow_nan=False)


def string(v):
    if v is None:
        return ""
    if isinstance(v, (dict, list)):
        return json.dumps(v, ensure_ascii=False, separators=(",", ":"))
    return str(v)


def clean(v):
    return re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]", "", string(v))


def table(r):
    key = {
        "trace": "edges",
        "paste": "results",
        "wallet": "results",
        "search": "results",
        "txid": "moves",
        "diagnostics": "coverage",
        "verify": "match",
    }.get(r["mode"])
    items = r.get(key, []) if key else [r]
    if key == "match":
        items = [items] if items else []
    fields = [
        "network",
        "coin",
        "time",
        "value",
        "sender",
        "recipient",
        "txid",
        "event",
    ]
    keys = fields if key in ("edges", "results", "moves", "match") else []
    if r["mode"] == "paste":
        keys = []
    keys = list(dict.fromkeys(keys + [k for row in items for k in row] + ["complete"]))
    yield keys
    for row in items:
        yield [
            clean(not r.get("partial", False) if k == "complete" else row.get(k))
            for k in keys
        ]


def csv_bytes(r, schema="both"):
    buf = io.StringIO(newline="")
    legacy = schema != "0.3" and r["mode"] == "search" and "query" in r
    writer = csv.writer(buf, quoting=csv.QUOTE_ALL if legacy else csv.QUOTE_MINIMAL)
    for row in compat.rows(r) if legacy else table(r):
        row = [clean(cell) for cell in row]
        writer.writerow(
            [
                "'" + s
                if s.lstrip().startswith(("=", "+", "-", "@"))
                or s.startswith(("\t", "\r", "\n"))
                else s
                for s in row
            ]
        )
    return buf.getvalue().encode("utf-8-sig")


def graphml(r):
    root = ET.Element("graphml", xmlns="http://graphml.graphdrawing.org/xmlns")
    ks = dict(
        g=("graph", "report"),
        a=("node", "address"),
        l=("node", "label"),
        n=("node", "metadata"),
        v=("edge", "value"),
        m=("edge", "model"),
        t=("edge", "txid"),
        e=("edge", "transfer"),
    )
    for k, (target, name) in ks.items():
        ET.SubElement(
            root,
            "key",
            {"id": k, "for": target, "attr.name": name, "attr.type": "string"},
        )
    g = ET.SubElement(root, "graph", edgedefault="directed", id="route")

    def data(parent, k, v):
        ET.SubElement(parent, "data", key=k).text = clean(v)

    data(g, "g", {k: v for k, v in r.items() if k not in ("nodes", "edges")})
    ids = {}
    for i, x in enumerate(r["nodes"]):
        key = "n" + str(i)
        ids[x["address"]] = key
        node = ET.SubElement(g, "node", id=key)
        data(node, "a", x["address"])
        data(node, "l", x["label"])
        data(node, "n", x)
    for x in r["edges"]:
        edge = ET.SubElement(
            g, "edge", source=ids[x["sender"]], target=ids[x["recipient"]], id=x["id"]
        )
        for k, f in [("v", "value"), ("m", "model"), ("t", "txid")]:
            data(edge, k, x[f])
        data(edge, "e", x)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


def excel(r, schema="both"):
    # Inline strings keep precision, field values and TXIDs intact even in spreadsheet applications.
    buf = io.BytesIO()
    ns = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    pkg = "http://schemas.openxmlformats.org/package/2006/relationships"
    content = "application/vnd.openxmlformats-officedocument.spreadsheetml."

    def col(i):
        s = ""
        while i:
            i, j = divmod(i - 1, 26)
            s = chr(65 + j) + s
        return s

    sheets = {
        "Data": table(r),
        "Coverage": table(
            dict(
                mode="diagnostics",
                coverage=r.get("coverage", []),
                partial=r.get("partial"),
            )
        ),
        "Parameters": [["Field", "Value"]]
        + [
            [k, clean(v)]
            for k, v in r.items()
            if k not in ("edges", "nodes", "moves", "results", "coverage")
        ],
    }
    if r["mode"] == "search" and schema != "0.3" and "query" in r:
        sheets = compat.sheets(r)
    if r.get("nodes"):
        sheets["Wallets"] = [list(r["nodes"][0])] + [
            list(x.values()) for x in r["nodes"]
        ]
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr(
            "_rels/.rels",
            f'<Relationships xmlns="{pkg}"><Relationship Id="rId1" Type="{rel}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        )
        types = (
            '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
            + f'<Override PartName="/xl/workbook.xml" ContentType="{content}sheet.main+xml"/>'
        )
        wb = f'<workbook xmlns="{ns}" xmlns:r="{rel}"><sheets>'
        links = f'<Relationships xmlns="{pkg}">'
        for i, (name, rows) in enumerate(sheets.items(), 1):
            path = f"worksheets/sheet{i}.xml"
            types += f'<Override PartName="/xl/{path}" ContentType="{content}worksheet+xml"/>'
            wb += f'<sheet name="{name}" sheetId="{i}" r:id="rId{i}"/>'
            links += (
                f'<Relationship Id="rId{i}" Type="{rel}/worksheet" Target="{path}"/>'
            )
            with z.open("xl/" + path, "w") as f:
                out = lambda v: f.write(v.encode("utf-8"))
                out(
                    f'<worksheet xmlns="{ns}"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><cols><col min="1" max="2" width="17" customWidth="1"/><col min="3" max="64" width="28" customWidth="1"/></cols><sheetData>'
                )
                for j, row in enumerate(rows, 1):
                    if j > 1048576:
                        raise Invalid("Too many Excel rows. Use JSON or CSV")
                    out(f'<row r="{j}">')
                    for k, v in enumerate(row, 1):
                        out(
                            f'<c r="{col(k)}{j}" t="inlineStr"><is><t xml:space="preserve">{escape(clean(v)[:32767])}</t></is></c>'
                        )
                    out("</row>")
                out(f'</sheetData><autoFilter ref="A1:{col(k)}{j}"/></worksheet>')
        z.writestr("xl/workbook.xml", wb + "</sheets></workbook>")
        z.writestr("xl/_rels/workbook.xml.rels", links + "</Relationships>")
        z.writestr("[Content_Types].xml", types + "</Types>")
    return buf.getvalue()


def export(r, paths, overwrite=False, lang="ru", schema="both"):
    writers = {
        ".json": lambda x: dump(compat.output(x, schema)).encode(),
        ".graphml": graphml,
        ".csv": lambda x: csv_bytes(x, schema),
        ".xlsx": lambda x: excel(x, schema),
        ".html": lambda x: report_page(x, lang).encode(),
    }
    targets = [Path(p).expanduser().absolute() for p in paths]
    if len(set(targets)) != len(targets):
        raise Invalid("Repeated path")
    for p in targets:
        ext = p.suffix.lower()
        if ext not in writers or (ext == ".graphml" and r["mode"] != "trace"):
            raise Invalid("Invalid export extension for this report")
        if not overwrite and p.exists():
            raise Invalid("File exists. Use --overwrite or another path")
    for p in targets:
        data = writers[p.suffix.lower()](r)
        p.parent.mkdir(parents=True, exist_ok=True)
        if not overwrite:
            with p.open("xb") as f:
                f.write(data)
        else:
            with tempfile.NamedTemporaryFile(dir=p.parent, delete=False) as f:
                tmp = Path(f.name)
                f.write(data)
            try:
                os.replace(tmp, p)
            finally:
                tmp.unlink(missing_ok=True)
