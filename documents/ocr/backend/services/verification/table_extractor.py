"""Conservative extraction of table structure and repeated item rows."""

import html
import re
from html.parser import HTMLParser


_ALIASES = {
    "serial_number": ("sr no", "s no", "serial no", "item no", "no."),
    "order_number": ("order no", "customer order", "po no", "purchase order"),
    "part_number": ("part no", "part number", "material code", "item code"),
    "item_name": ("item name", "product name", "goods name"),
    "description": ("description", "goods description", "item description"),
    "quantity": ("quantity", "qty"),
    "uom": ("uom", "unit of measure", "unit"),
    "unit_price": ("unit price", "rate"),
    "amount": ("amount", "line total", "value"),
    "currency": ("currency",),
    "net_weight": ("net wt", "net weight"),
    "gross_weight": ("gross wt", "gross weight"),
    "packages": ("packages", "no of boxes", "number of packages"),
    "measurement": ("measurement", "m'ment", "volume"),
    "container_number": ("container no", "container number"),
}

_TOTAL_RE = re.compile(r"\b(grand\s+total|sub\s*total|total|invoice\s+total)\b", re.I)
_UNIT_RE = re.compile(r"^\s*[\d.,]+\s*(?:PCS?|KGS?|KG|NOS?|SETS?|BOX(?:ES)?)\s*$", re.I)


class _TableHTMLParser(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables = []
        self.table = None
        self.row = None
        self.cell = None
        self.cell_attrs = None
        self.in_cell = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "table":
            self.table = []
        elif tag == "tr" and self.table is not None:
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
            self.cell_attrs = attrs
            self.in_cell = True
        elif tag == "br" and self.in_cell:
            self.cell.append(" ")

    def handle_data(self, data):
        if self.in_cell:
            self.cell.append(data)

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self.cell is not None and self.row is not None:
            self.row.append({
                "text": _clean(" ".join(self.cell)),
                "attributes": dict(self.cell_attrs or {}),
            })
            self.cell = None
            self.cell_attrs = None
            self.in_cell = False
        elif tag == "tr" and self.row is not None and self.table is not None:
            self.table.append(self.row)
            self.row = None
        elif tag == "table" and self.table is not None:
            if self.table:
                self.tables.append(self.table)
            self.table = None


def _clean(value):
    return re.sub(r"\s+", " ", html.unescape(str(value or "")).replace("\xa0", " ")).strip()


def _span(cell, name):
    try:
        return max(1, min(int(cell.get("attributes", {}).get(name, 1)), 100))
    except (TypeError, ValueError):
        return 1


def _expand_spans(rows):
    grid = []
    origins = {}
    for row_index, row in enumerate(rows):
        while len(grid) <= row_index:
            grid.append([])
        column = 0
        for cell in row:
            while column < len(grid[row_index]) and grid[row_index][column] is not None:
                column += 1
            row_span = _span(cell, "rowspan")
            col_span = _span(cell, "colspan")
            origin = (row_index, column)
            origins[origin] = cell
            for rr in range(row_index, row_index + row_span):
                while len(grid) <= rr:
                    grid.append([])
                for cc in range(column, column + col_span):
                    while len(grid[rr]) <= cc:
                        grid[rr].append(None)
                    if grid[rr][cc] is None:
                        grid[rr][cc] = {
                            "text": cell["text"],
                            "source_row": row_index,
                            "source_column": column,
                            "merged": (rr, cc) != origin,
                        }
            column += col_span
    return [
        [cell if cell is not None else {"text": "", "source_row": None, "source_column": None, "merged": False}
         for cell in row]
        for row in grid
    ]


def _markdown_rows(content):
    lines = [line.strip() for line in str(content or "").splitlines() if "|" in line]
    rows = []
    for line in lines:
        cells = [_clean(cell) for cell in line.strip().strip("|").split("|")]
        if cells and all(re.fullmatch(r":?-{2,}:?", cell or "") for cell in cells):
            continue
        rows.append([{"text": cell, "attributes": {}} for cell in cells])
    return [rows] if rows else []


def _header_mapping(grid):
    best_index = None
    best_matches = 0
    best_cells = []
    for index, row in enumerate(grid[:8]):
        cells = [re.sub(r"[^a-z0-9 ]", " ", cell["text"].lower()) for cell in row]
        matches = sum(
            any(alias in text for alias in aliases)
            for text in cells
            for aliases in _ALIASES.values()
        )
        if matches > best_matches:
            best_index, best_matches, best_cells = index, matches, cells
    if best_index is None or best_matches < 2:
        return None, {}

    mapping = {}
    for key, aliases in _ALIASES.items():
        indexes = [
            index for index, text in enumerate(best_cells)
            if any(alias in text for alias in aliases)
        ]
        if indexes:
            mapping[key] = indexes[0]
    return best_index, mapping


def _extract_rows(grid, header_index, mapping, page, table_index):
    if header_index is None:
        return []
    records = []
    for row_index, row in enumerate(grid[header_index + 1:], start=header_index + 1):
        values = {
            key: row[column]["text"] if column < len(row) else ""
            for key, column in mapping.items()
        }
        flattened = " ".join(cell["text"] for cell in row).strip()
        if not flattened:
            records.append({
                "page": page,
                "table_index": table_index,
                "row_index": row_index,
                "row_type": "empty",
                "values": values,
                "missing_fields": list(mapping),
            })
            continue
        total_row = bool(_TOTAL_RE.search(flattened))
        description = values.get("description") or values.get("item_name") or ""
        quantity = values.get("quantity", "")
        serial = values.get("serial_number", "")
        has_item_content = bool(
            values.get("part_number")
            or values.get("order_number")
            or description
            or _UNIT_RE.fullmatch(quantity)
        )
        row_type = "total" if total_row else "item" if has_item_content else "other"
        missing = [key for key in mapping if not values.get(key, "").strip()]
        records.append({
            "page": page,
            "table_index": table_index,
            "row_index": row_index,
            "row_type": row_type,
            "values": values,
            "missing_fields": missing,
            "source_text": flattened,
        })
    return records


def parse_table_content(content, page=None, table_index=0):
    """Parse HTML/Markdown tables and return raw rows, span-aware grid, and item rows."""
    parser = _TableHTMLParser()
    try:
        parser.feed(str(content or ""))
        parser.close()
    except (ValueError, AssertionError):
        parser.tables = []

    raw_tables = parser.tables or _markdown_rows(content)
    tables = []
    for index, rows in enumerate(raw_tables):
        grid = _expand_spans(rows)
        header_index, mapping = _header_mapping(grid)
        tables.append({
            "page": page,
            "table_index": table_index + index,
            "rows": rows,
            "grid": grid,
            "header_row": header_index,
            "column_mapping": mapping,
            "item_rows": _extract_rows(grid, header_index, mapping, page, table_index + index),
            "parse_status": "structured" if header_index is not None else "rows_only",
        })
    return tables


def extract_item_rows(tables):
    """Return all non-total candidate item rows without dropping partial cells."""
    return [
        row
        for table in tables
        for row in table.get("item_rows", [])
        if row.get("row_type") in {"item", "empty", "total"}
    ]
