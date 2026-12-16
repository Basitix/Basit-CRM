"""Lightweight zero-dependency .xlsx OOXML workbook writer."""
from decimal import Decimal
import io
import re
from xml.sax.saxutils import escape as xml_escape
import zipfile

# XML 1.0 forbids C0 control characters other than tab, LF, CR.
_INVALID_XML_CHARS = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")
_INVALID_SHEET_CHARS = re.compile(r"[:\\/?*\[\]]")


def _clean_xml_text(value) -> str:
    return _INVALID_XML_CHARS.sub("", "" if value is None else str(value))


def _col_letter(idx: int) -> str:
    """Convert 1-based column index to Excel column letters (1 -> A, 27 -> AA)."""
    out = []
    n = idx
    while n > 0:
        n, rem = divmod(n - 1, 26)
        out.append(chr(65 + rem))
    return "".join(reversed(out))


def _sanitize_sheet_name(name: str) -> str:
    cleaned = _INVALID_SHEET_CHARS.sub(" ", _clean_xml_text(name)).strip()
    return (cleaned or "Sheet1")[:31]


def _cell_xml(ref: str, val, *, force_text: bool = False, centered: bool = False) -> str:
    if val is None or val == "":
        return f'<c r="{ref}" s="{"3" if centered else "0"}"/>'
    if not force_text and isinstance(val, (int, float, Decimal)) and not isinstance(val, bool):
        num = float(val) if isinstance(val, Decimal) else val
        if num == num and num not in (float("inf"), float("-inf")):  # guard NaN / Inf
            if isinstance(val, Decimal):
                num_str = format(val, "f")
            else:
                num_str = str(val)
            if "." in num_str and "e" not in num_str.lower():
                num_str = num_str.rstrip("0").rstrip(".") or "0"
            return f'<c r="{ref}" t="n" s="2"><v>{xml_escape(num_str)}</v></c>'
    text = _clean_xml_text(val)
    # Preserve leading/trailing whitespace safely with xml:space="preserve"
    style = "3" if centered else "0"
    return f'<c r="{ref}" t="inlineStr" s="{style}"><is><t xml:space="preserve">{xml_escape(text)}</t></is></c>'


def build_xlsx_bytes(
    sheet_name: str,
    headers: list[str],
    rows: list[list],
    *,
    rtl: bool = False,
    text_cols: set[int] | None = None,
    centered_cols: set[int] | None = None,
) -> bytes:
    """Build a valid OOXML .xlsx file in memory and return raw bytes."""
    text_cols = text_cols or set()
    centered_cols = centered_cols or set()
    safe_sheet = _sanitize_sheet_name(sheet_name)
    num_cols = max(len(headers), 1)

    # Compute sensible column widths based on header & content sample
    widths = [max(len(_clean_xml_text(h)) + 4, 12) for h in headers] or [14]
    for row in rows[:500]:
        for idx in range(min(len(row), num_cols)):
            v = row[idx]
            if v is None:
                continue
            first_line = max((len(line) for line in _clean_xml_text(v).splitlines() or [""]), default=0)
            widths[idx] = max(widths[idx], min(first_line + 3, 52))
    widths = [min(max(w, 12), 52) for w in widths]

    cols_xml = "".join(
        f'<col min="{i + 1}" max="{i + 1}" width="{widths[i]:.1f}" customWidth="1"/>'
        for i in range(len(widths))
    )

    sheet_rows = []
    if headers:
        hdr_cells = "".join(
            f'<c r="{_col_letter(c + 1)}1" t="inlineStr" s="1"><is><t xml:space="preserve">{xml_escape(_clean_xml_text(h))}</t></is></c>'
            for c, h in enumerate(headers)
        )
        sheet_rows.append(f'<row r="1" ht="26" customHeight="1">{hdr_cells}</row>')

    for r_idx, row in enumerate(rows, start=2):
        cells = []
        for c_idx in range(len(headers)):
            val = row[c_idx] if c_idx < len(row) else None
            cells.append(
                _cell_xml(
                    f"{_col_letter(c_idx + 1)}{r_idx}",
                    val,
                    force_text=(c_idx in text_cols),
                    centered=(c_idx in centered_cols),
                )
            )
        sheet_rows.append(f'<row r="{r_idx}">{"".join(cells)}</row>')

    last_col = _col_letter(num_cols)
    last_row = max(len(rows) + (1 if headers else 0), 1)
    auto_filter = f'<autoFilter ref="A1:{last_col}{last_row}"/>' if headers else ""
    rtl_attr = ' rightToLeft="1"' if rtl else ""
    freeze_xml = '<pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>' if headers else ""

    sheet_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f'<dimension ref="A1:{last_col}{last_row}"/>'
        "<sheetViews>"
        f'<sheetView workbookViewId="0"{rtl_attr}>{freeze_xml}</sheetView>'
        "</sheetViews>"
        '<sheetFormatPr defaultRowHeight="20"/>'
        f"<cols>{cols_xml}</cols>"
        f"<sheetData>{''.join(sheet_rows)}</sheetData>"
        f"{auto_filter}"
        "</worksheet>"
    )

    workbook_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
        ' xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        "<sheets>"
        f'<sheet name="{xml_escape(safe_sheet)}" sheetId="1" r:id="rId1"/>'
        "</sheets>"
        "</workbook>"
    )

    styles_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        '<numFmts count="1"><numFmt numFmtId="164" formatCode="#,##0.##"/></numFmts>'
        '<fonts count="2">'
        '<font><sz val="11"/><name val="Arial"/></font>'
        '<font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Arial"/></font>'
        "</fonts>"
        '<fills count="3">'
        '<fill><patternFill patternType="none"/></fill>'
        '<fill><patternFill patternType="gray125"/></fill>'
        '<fill><patternFill patternType="solid"><fgColor rgb="FF065F46"/></patternFill></fill>'
        "</fills>"
        '<borders count="2">'
        '<border><left/><right/><top/><bottom/><diagonal/></border>'
        '<border>'
        '<left style="thin"><color rgb="FFD1D5DB"/></left>'
        '<right style="thin"><color rgb="FFD1D5DB"/></right>'
        '<top style="thin"><color rgb="FFD1D5DB"/></top>'
        '<bottom style="thin"><color rgb="FFD1D5DB"/></bottom>'
        "</border>"
        "</borders>"
        '<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>'
        '<cellXfs count="4">'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment vertical="top" wrapText="1"/></xf>'
        '<xf numFmtId="0" fontId="1" fillId="2" borderId="1" xfId="0" applyFont="1" applyFill="1" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="center" wrapText="1"/></xf>'
        '<xf numFmtId="164" fontId="0" fillId="0" borderId="1" xfId="0" applyNumberFormat="1" applyBorder="1" applyAlignment="1"><alignment vertical="top"/></xf>'
        '<xf numFmtId="0" fontId="0" fillId="0" borderId="1" xfId="0" applyBorder="1" applyAlignment="1"><alignment horizontal="center" vertical="top" wrapText="1"/></xf>'
        "</cellXfs>"
        '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>'
        "</styleSheet>"
    )

    content_types_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-officedocument.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
        "</Types>"
    )

    root_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/>'
        "</Relationships>"
    )

    wb_rels_xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
        '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/>'
        "</Relationships>"
    )

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", content_types_xml.encode("utf-8"))
        zf.writestr("_rels/.rels", root_rels_xml.encode("utf-8"))
        zf.writestr("xl/workbook.xml", workbook_xml.encode("utf-8"))
        zf.writestr("xl/_rels/workbook.xml.rels", wb_rels_xml.encode("utf-8"))
        zf.writestr("xl/styles.xml", styles_xml.encode("utf-8"))
        zf.writestr("xl/worksheets/sheet1.xml", sheet_xml.encode("utf-8"))
    return buf.getvalue()
