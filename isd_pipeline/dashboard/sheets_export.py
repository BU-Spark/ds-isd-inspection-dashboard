"""Publish the dashboard exports to ONE Google Sheet for Power BI (sheets.enabled: true).

Power BI's Google Sheets connector reads a spreadsheet by URL, so the same spreadsheet is
updated in place on every run and its URL never changes. Each export becomes a tab
(requests_classified, on_time_summary, backlog, ...), plus:
  holidays   the ISD closure calendar (for the Power BI date table)
  sla        business days allowed per inspection type
  meta       when the data was refreshed, from which batch, and each division's as-of date

Permissions: the spreadsheet is created by the app, so the existing drive.file scope covers
both the Drive and the Sheets API calls. Nothing broader is requested. The Google Sheets API
must be enabled in the Cloud project (cli doctor checks it).

Mock mode writes the same tabs to a local .xlsx file in the mock Drive folder instead.
"""
from __future__ import annotations

import logging
import math
from datetime import date, datetime, timezone
from pathlib import Path

import pandas as pd

from isd_pipeline.ingestion.storage_base import StorageBackend
from isd_pipeline.settings import Settings

log = logging.getLogger(__name__)

SHEET_FOLDER = "dashboard_exports"
SHEET_KIND = {"kind": "powerbi_sheet"}
CHUNK_ROWS = 5000            # rows per values.update call (keeps each request well under the size limit)
MAX_CELLS = 10_000_000       # Google Sheets limit per spreadsheet


def tab_name(export_name: str) -> str:
    return export_name.rsplit(".", 1)[0][:100]


def build_tabs(exports: dict[str, pd.DataFrame], settings: Settings, *, batch_id: str,
               classified: pd.DataFrame | None = None) -> dict[str, pd.DataFrame]:
    """All tabs to publish, in order."""
    tabs = {tab_name(n): df for n, df in exports.items()}
    tabs["holidays"] = pd.read_csv(settings.config_dir / "holidays.csv", dtype=str, keep_default_na=False)
    tabs["sla"] = pd.read_csv(settings.config_dir / "sla.csv", dtype=str, keep_default_na=False)
    meta = [("refreshed_at_utc", datetime.now(timezone.utc).isoformat(timespec="seconds")),
            ("batch_id", batch_id), ("deployment", settings.deployment), ("mode", settings.mode)]
    if classified is not None and len(classified):
        for div, d in classified.groupby("division"):
            meta.append((f"as_of {div}", str(pd.Timestamp(d["as_of"].max()).date())))
    tabs["meta"] = pd.DataFrame(meta, columns=["key", "value"])
    return tabs


def _cell(v):
    if v is None or v is pd.NA or v is pd.NaT:
        return ""
    if isinstance(v, bool):
        return v
    if hasattr(v, "item") and not isinstance(v, (str, bytes)):
        try:
            v = v.item()
        except (ValueError, AttributeError):
            pass
    if isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return "" if math.isnan(v) else v
    if isinstance(v, pd.Timestamp):
        return v.strftime("%Y-%m-%d") if v == v.normalize() else v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    return str(v)


def to_values(df: pd.DataFrame) -> list[list]:
    """Header row + data rows as plain JSON values (numbers stay numbers, booleans stay booleans)."""
    rows = [[str(c) for c in df.columns]]
    for rec in df.astype(object).itertuples(index=False, name=None):
        rows.append([_cell(v) for v in rec])
    return rows


class SheetsPublisher:
    """Live: create-or-find the spreadsheet in Drive, then rewrite each tab with the Sheets API."""

    def __init__(self, sheets_service, storage: StorageBackend, title: str):
        self.sheets = sheets_service
        self.storage = storage
        self.title = title

    def find_or_create(self) -> str:
        found = self.storage.find_files(SHEET_FOLDER, app_properties=SHEET_KIND)
        if found:
            return found[-1].file_id
        return self.storage.create_spreadsheet(SHEET_FOLDER, self.title, SHEET_KIND).file_id

    def publish(self, tabs: dict[str, pd.DataFrame]) -> str:
        cells = sum((len(df) + 1) * max(1, len(df.columns)) for df in tabs.values())
        if cells > MAX_CELLS:
            raise RuntimeError(f"The data needs {cells:,} cells; Google Sheets allows {MAX_CELLS:,} per spreadsheet. "
                               "Drop old rows or switch Power BI to the CSV/SharePoint route.")
        sid = self.find_or_create()
        ss = self.sheets.spreadsheets()
        existing = {s["properties"]["title"]: s["properties"]["sheetId"]
                    for s in ss.get(spreadsheetId=sid, fields="sheets.properties").execute().get("sheets", [])}
        add = [{"addSheet": {"properties": {"title": t}}} for t in tabs if t not in existing]
        if add:
            reply = ss.batchUpdate(spreadsheetId=sid, body={"requests": add}).execute()
            for r in reply.get("replies", []):
                props = r["addSheet"]["properties"]
                existing[props["title"]] = props["sheetId"]
        values = {t: to_values(df) for t, df in tabs.items()}
        resize = [{"updateSheetProperties": {
            "properties": {"sheetId": existing[t], "gridProperties": {
                "rowCount": max(2, len(v)), "columnCount": max(1, len(v[0]))}},
            "fields": "gridProperties(rowCount,columnCount)"}} for t, v in values.items()]
        # Remove Google's default empty tab once our tabs exist.
        for title, sheet_id in existing.items():
            if title not in tabs and title in ("Sheet1", "Feuille 1", "Hoja 1"):
                resize.append({"deleteSheet": {"sheetId": sheet_id}})
        ss.batchUpdate(spreadsheetId=sid, body={"requests": resize}).execute()
        for t, v in values.items():
            ss.values().clear(spreadsheetId=sid, range=f"'{t}'").execute()
            for start in range(0, len(v), CHUNK_ROWS):
                ss.values().update(spreadsheetId=sid, range=f"'{t}'!A{start + 1}", valueInputOption="RAW",
                                   body={"values": v[start:start + CHUNK_ROWS]}).execute()
        return f"https://docs.google.com/spreadsheets/d/{sid}/edit"


class MockSheetsPublisher:
    """Mock: the same tabs in a local .xlsx next to the mock Drive exports."""

    def __init__(self, path: Path):
        self.path = Path(path)

    def publish(self, tabs: dict[str, pd.DataFrame]) -> str:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with pd.ExcelWriter(self.path, engine="openpyxl") as xw:
            for t, df in tabs.items():
                pd.DataFrame(to_values(df)[1:], columns=to_values(df)[0]).to_excel(xw, sheet_name=t[:31], index=False)
        return str(self.path)


def make_publisher(settings: Settings, storage: StorageBackend):
    if settings.is_mock:
        safe = "".join(c if c.isalnum() or c in " -_" else "_" for c in settings.sheets_title)
        return MockSheetsPublisher(settings.mock_drive_dir / settings.root_folder_name / SHEET_FOLDER / f"{safe}.xlsx")
    from googleapiclient.discovery import build

    from isd_pipeline.auth import load_credentials
    service = build("sheets", "v4", credentials=load_credentials(settings), cache_discovery=False)
    return SheetsPublisher(service, storage, settings.sheets_title)


def publish_to_sheets(settings: Settings, storage: StorageBackend, exports: dict[str, pd.DataFrame], *,
                      batch_id: str, classified: pd.DataFrame | None = None, publisher=None) -> str:
    """Publish all tabs; returns the spreadsheet URL (or the local file path in mock mode)."""
    tabs = build_tabs(exports, settings, batch_id=batch_id, classified=classified)
    publisher = publisher or make_publisher(settings, storage)
    return publisher.publish(tabs)
