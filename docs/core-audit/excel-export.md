# Zero-Dependency Excel (`.xlsx`) Export

## Purpose
Generates standards-compliant OOXML `.xlsx` workbooks in memory using only Python's standard library (`zipfile` + XML), supporting RTL Arabic/LTR English sheets, frozen headers, auto-filters, typed numeric formatting, and formula-injection protection.

## Where it lives
- `app/excel.py` (202 lines — `build_xlsx_bytes()`, `_clean_xml_text()`, `_col_letter()`, `_sanitize_sheet_name()`, `_cell_xml()`)
- Caller: `app/properties.py:export_properties_xlsx()` → `app/routes/properties.py` (`GET /api/properties/export`)
- Tests: `tests/test_hq_excel_export.py` (4 tests)

## How it works
- Accepts `sheet_name`, `headers: list[str]`, `rows: list[list[Any]]`, and `rtl: bool = False`.
- Sanitizes sheet names (`_INVALID_SHEET_CHARS`) and strips invalid XML C0 control characters (`_INVALID_XML_CHARS`).
- Renders numeric values as `t="n"` (`#,##0.##`) and all strings (including leading-zero phones or `=1+1`) as `t="inlineStr"` (`xml:space="preserve"`), preventing Excel formula execution.
- Estimates column widths from the first 500 rows (clamped 12–52 chars), configures `rightToLeft="1"` when `rtl=True`, adds frozen header pane + auto-filter, and writes minimal OOXML parts into an in-memory `zipfile.ZipFile` returning `bytes`.

## External dependencies
- **Libraries**: Pure Python stdlib (`io`, `re`, `zipfile`, `xml.sax.saxutils`). Zero third-party packages (`openpyxl`/`xlsxwriter` not needed).
- **Env vars / Secrets / External APIs**: None.

## Data & DB
- None — purely functional transformation (`data -> bytes`).

## Coupling
- **Imports from app**: **Zero**. Completely isolated module.
- **App imports from it**: Only `app/properties.py:export_properties_xlsx()`.
- **Hard-coded values**: Single worksheet only; styling constants (Arial 11pt, `#065F46` header fill, `#D1D5DB` border, width bounds 12–52, width sample window 500 rows).
- **Global state**: None.

## Configuration today
- **Call arguments**: `sheet_name`, `headers`, `rows`, `rtl`.
- **Hard-coded**: Colors, font, single-sheet layout, numeric format string, column-width bounds.

## Extraction rating (1-5 each, with a one-line justification)
- **Separability: 5/5** — Zero imports from `app/`, zero third-party dependencies, 202 pure functional lines.
- **Editability: 5/5** — Small, self-contained XML builder with clear helper functions and zero side effects.
- **Configurability: 3/5** — Supports RTL toggle, but header colors (`#065F46`), font, multi-sheet, and number formats are hard-coded.
- **Test coverage / verifiability: 4/5** — `tests/test_hq_excel_export.py` verifies RTL/LTR, formula-injection safety (`=1+1`), leading-zero preservation, and auth/field filtering (static audit did not run `pytest`).
- **Overall Core-readiness: 4.25/5**

## Extraction plan
1. Copy `app/excel.py` directly to `packages/py-core/basitix_core/export/xlsx.py`.
2. Add an optional `XlsxStyleConfig` (brand header fill color, font, number format, column width bounds) and optional multi-sheet support so CRM, POS (sales reports), and Teacher (gradebooks/attendance) can brand exports cleanly.
3. Proposed public interface:
   ```python
   @dataclass(frozen=True)
   class XlsxStyleConfig:
       header_fill_hex: str = "065F46"
       header_text_hex: str = "FFFFFF"
       border_hex: str = "D1D5DB"
       font_name: str = "Arial"
       font_size: int = 11
       number_format: str = "#,##0.##"
       min_col_width: int = 12
       max_col_width: int = 52

   def build_xlsx_bytes(sheet_name: str, headers: Sequence[str], rows: Sequence[Sequence[Any]],
                        *, rtl: bool = False, style: XlsxStyleConfig | None = None) -> bytes: ...
   ```
4. **Extension points**: `XlsxStyleConfig`, multi-sheet `WorkbookSpec`, streaming zip writer for very large exports (>50k rows).

## Risks & blockers
- **Memory footprint on large exports**: Builds the entire XML string and ZIP archive in memory (safe for current CRM row caps, but POS/Teacher exports with 50k+ rows would benefit from streaming).
- **CSV injection / formula safety**: Already mitigated for `.xlsx` by writing strings as `inlineStr`, though note `assigned_reach.py` separately builds CSV exports (`export_assigned_reach_csv`) without shared CSV formula-escaping helpers.

## Effort
**S** — Zero dependencies; literally a 15-minute lift-and-shift into `packages/py-core/`.
