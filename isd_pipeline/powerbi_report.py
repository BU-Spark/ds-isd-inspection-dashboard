"""The Power BI report pages (PBIR format), generated so they always match the data model.

Two reports share one semantic model (powerbi_project.py):
  ISD Permit Inspection.Report                 for ISD's day-to-day use
  ISD Permit Inspection - Presentation.Report  the same pages plus "Methodology & Validation" first

Every visual reads the live model (the Google Sheet), never typed-in numbers. Rates come from the
model's measures, so the dashboard and `cli powerbi-check` always agree. Layout: 1280 x 720 pages,
a 16 px margin and 12 px gaps. Colors follow one validated palette (theme below): a division always
has the same color, blue is the pipeline's rule, orange is ISD's red font.
"""
from __future__ import annotations

import hashlib
import json

PAGE_W, PAGE_H = 1280, 720
M, GAP = 16, 12                       # page margin, gap between visuals
CONTENT_W = PAGE_W - 2 * M

SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definition"
VISUAL_SCHEMA = f"{SCHEMA}/visualContainer/2.13.0/schema.json"
PAGE_SCHEMA = f"{SCHEMA}/page/2.1.0/schema.json"
PAGES_SCHEMA = f"{SCHEMA}/pagesMetadata/1.1.0/schema.json"
REPORT_SCHEMA = f"{SCHEMA}/report/3.3.0/schema.json"
VERSION_SCHEMA = f"{SCHEMA}/versionMetadata/1.0.0/schema.json"
PBIR_SCHEMA = "https://developer.microsoft.com/json-schemas/fabric/item/report/definitionProperties/2.0.0/schema.json"

BASE_THEME = "Fluent2-CY26SU11"
THEME_FILE = "ISD_Permit_Inspection_Theme.json"

# Validated palette (dataviz reference palette, light mode, checked with validate_palette.js).
BLUE, ORANGE, AQUA, YELLOW = "#2a78d6", "#eb6834", "#1baf7a", "#eda100"
INK, INK_2, MUTED, GRID, AXIS = "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
SURFACE, PLANE, HEADER_BG = "#ffffff", "#f4f4f1", "#0d366b"
DIVISION_COLORS = {"Building": BLUE, "Electric": ORANGE, "Plumbing/Gas": AQUA}
RULE_COLOR, RED_FONT_COLOR = BLUE, ORANGE

T = "Requests"


# ---------------------------------------------------------------------------
# Small builders for the PBIR query language
# ---------------------------------------------------------------------------
def lit(value) -> dict:
    if isinstance(value, bool):
        v = "true" if value else "false"
    elif isinstance(value, int):
        v = f"{value}L"
    elif isinstance(value, float):
        v = f"{value}D"
    else:
        v = "'" + str(value).replace("'", "''") + "'"
    return {"expr": {"Literal": {"Value": v}}}


def num(value: float) -> dict:
    return {"expr": {"Literal": {"Value": f"{value}D"}}}


def color(hex_: str) -> dict:
    return {"solid": {"color": {"expr": {"Literal": {"Value": f"'{hex_}'"}}}}}


def col(prop: str, entity: str = T) -> dict:
    return {"Column": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}


def meas(prop: str, entity: str = T) -> dict:
    return {"Measure": {"Expression": {"SourceRef": {"Entity": entity}}, "Property": prop}}


def C(prop: str, entity: str = T, label: str | None = None) -> tuple:
    return ("c", entity, prop, label)


def Ms(prop: str, label: str | None = None) -> tuple:
    return ("m", T, prop, label)


def _field(spec: tuple) -> dict:
    kind, entity, prop, _ = spec
    return col(prop, entity) if kind == "c" else meas(prop, entity)


def _projection(spec: tuple) -> dict:
    kind, entity, prop, label = spec
    p = {"field": _field(spec), "queryRef": f"{entity}.{prop}", "nativeQueryRef": prop}
    if kind == "c":
        p["active"] = True
    if label:
        p["displayName"] = label
    return p


def _uid(*parts) -> str:
    return hashlib.sha1("|".join(map(str, parts)).encode()).hexdigest()[:20]


def in_filter(prop: str, values: list, entity: str = T, name: str = "") -> dict:
    """A basic filter: prop is one of values."""
    return {
        "name": name or _uid("f", entity, prop, *values),
        "field": col(prop, entity),
        "type": "Categorical",
        "filter": {
            "Version": 2,
            "From": [{"Name": "r", "Entity": entity, "Type": 0}],
            "Where": [{"Condition": {"In": {
                "Expressions": [{"Column": {"Expression": {"SourceRef": {"Source": "r"}}, "Property": prop}}],
                "Values": [[lit(v)["expr"]] for v in values],
            }}}],
        },
        "howCreated": "User",
    }


def not_in_filter(prop: str, values: list, entity: str = T, name: str = "") -> dict:
    """A basic filter: prop is anything except values."""
    f = in_filter(prop, values, entity, name or _uid("nf", entity, prop, *values))
    cond = f["filter"]["Where"][0]["Condition"]
    f["filter"]["Where"][0]["Condition"] = {"Not": {"Expression": cond}}
    return f


EMAIL_ONLY = in_filter("record_source", ["email_reports"], name="emailreportsonly0001")


def _category_colors(prop: str, colors: dict[str, str]) -> list[dict]:
    return [{"properties": {"fill": color(c)},
             "selector": {"data": [{"scopeId": {"Comparison": {
                 "ComparisonKind": 0, "Left": col(prop),
                 "Right": {"Literal": {"Value": "'" + k.replace("'", "''") + "'"}}}}}]}}
            for k, c in colors.items()]


def _measure_colors(colors: dict[str, str]) -> list[dict]:
    return [{"properties": {"fill": color(c)}, "selector": {"metadata": f"{T}.{m}"}} for m, c in colors.items()]


# ---------------------------------------------------------------------------
# Visuals
# ---------------------------------------------------------------------------
class Page:
    def __init__(self, key: str, title: str, subtitle: str, *, email_only: bool = True):
        self.key, self.title, self.subtitle = key, title, subtitle
        self.name = _uid("page", key)
        self.filters = [EMAIL_ONLY] if email_only else []
        self.visuals: list[dict] = []
        self.header()

    # -- container ---------------------------------------------------------
    def add(self, vtype: str, x, y, w, h, *, roles: dict | None = None, title: str | None = None,
            subtitle: str | None = None, objects: dict | None = None, container: dict | None = None,
            filters: list | None = None, sort: list | None = None) -> dict:
        i = len(self.visuals)
        name = _uid(self.key, i, vtype)
        visual: dict = {"visualType": vtype}
        if roles:
            visual["query"] = {"queryState": {r: {"projections": [_projection(s) for s in specs]}
                                              for r, specs in roles.items()}}
            if sort:
                visual["query"]["sortDefinition"] = {
                    "sort": [{"field": _field(s), "direction": d} for s, d in sort], "isDefaultSort": False}
        if objects:
            visual["objects"] = objects
        vco = dict(container or {})
        if title is not None:
            vco["title"] = [{"properties": {"show": lit(True), "text": lit(title)}}]
            if subtitle:
                vco["subTitle"] = [{"properties": {"show": lit(True), "text": lit(subtitle)}}]
        elif vtype not in ("textbox",):
            vco.setdefault("title", [{"properties": {"show": lit(False)}}])
        if vco:
            visual["visualContainerObjects"] = vco
        visual["drillFilterOtherVisuals"] = True
        v = {"$schema": VISUAL_SCHEMA, "name": name,
             "position": {"x": x, "y": y, "z": i * 100, "height": h, "width": w, "tabOrder": i * 100},
             "visual": visual}
        if filters:
            v["filterConfig"] = {"filters": filters}
        self.visuals.append(v)
        return v

    # -- building blocks -----------------------------------------------------
    def header(self):
        """Dark title band across the top."""
        paragraphs = [
            {"textRuns": [{"value": self.title,
                           "textStyle": {"fontWeight": "bold", "fontSize": "18pt", "color": "#ffffff"}}]},
            {"textRuns": [{"value": self.subtitle, "textStyle": {"fontSize": "10pt", "color": "#cde2fb"}}]},
        ]
        band = {"background": [{"properties": {"show": lit(True), "color": color(HEADER_BG),
                                               "transparency": num(0)}}],
                "border": [{"properties": {"show": lit(False)}}],
                "padding": [{"properties": {"top": num(6), "left": num(12), "right": num(12), "bottom": num(4)}}]}
        self.add("textbox", 0, 0, PAGE_W, 64,
                 objects={"general": [{"properties": {"paragraphs": paragraphs}}]}, container=band)

    def as_of(self, y: int = 76):
        """The latest emailed report date, at the right end of the slicer row."""
        w = 200
        self.add("cardVisual", PAGE_W - M - w, y, w, SLICER_H, roles={"Data": [Ms("Data as of label", "Data as of")]},
                 objects={"value": [{"properties": {"fontSize": num(16)}, "selector": {"id": "default"}}]})

    def slicer(self, x, y, w, field: tuple, label: str, *, mode: str = "Dropdown", h: int | None = None):
        h = h or SLICER_H
        objects = {"data": [{"properties": {"mode": lit(mode)}}],
                   "header": [{"properties": {"show": lit(True), "text": lit(label)}}]}
        if mode == "Dropdown":
            objects["selection"] = [{"properties": {"selectAllCheckboxEnabled": lit(True)}}]
        self.add("slicer", x, y, w, h, roles={"Values": [field]}, objects=objects)

    def standard_slicers(self, y: int = 76, *, inspector: bool = False, insp_type: bool = True,
                         dates: bool = True):
        x = M
        self.slicer(x, y, 220, C("division"), "Division")
        x += 220 + GAP
        if inspector:
            self.slicer(x, y, 260, C("Inspector name"), "Inspector")
            x += 260 + GAP
        if insp_type:
            self.slicer(x, y, 260, C("insp_type"), "Inspection type")
            x += 260 + GAP
        if dates:
            self.slicer(x, y, 360, C("Date", "Calendar"), "Call date", mode="Between")
        self.as_of(y)

    def cards(self, y: int, items: list[tuple[str, str]], h: int = 96):
        n = len(items)
        w = (CONTENT_W - GAP * (n - 1)) / n
        for i, (measure, label) in enumerate(items):
            self.add("cardVisual", round(M + i * (w + GAP), 2), y, round(w, 2), h,
                     roles={"Data": [Ms(measure, label)]})

    def text(self, x, y, w, h, heading: str, lines: list[str]):
        paragraphs = [{"textRuns": [{"value": heading, "textStyle": {"fontWeight": "bold", "fontSize": "12pt",
                                                                     "color": INK}}]}]
        for line in lines:
            paragraphs.append({"textRuns": [{"value": line, "textStyle": {"fontSize": "10pt", "color": INK_2}}]})
        self.add("textbox", x, y, w, h, objects={"general": [{"properties": {"paragraphs": paragraphs}}]},
                 container={"background": [{"properties": {"show": lit(True), "color": color(SURFACE),
                                                           "transparency": num(0)}}],
                            "padding": [{"properties": {"top": num(12), "left": num(14), "right": num(14)}}]})

    def bar(self, x, y, w, h, category: tuple, values: list[tuple], title: str, *, subtitle: str | None = None,
            column: bool = False, colors: dict | None = None, color_by: str | None = None, percent: bool = False,
            sort_desc: tuple | None = None, filters: list | None = None, labels_only: bool = False):
        objects: dict = {"labels": [{"properties": {"show": lit(True)}}]}
        if labels_only:
            # values carried by the bar labels; extra room on the right so 100% labels aren't clipped
            objects["valueAxis"] = [{"properties": {"show": lit(False), "start": num(0), "end": num(1.15)}}]
        elif percent:
            objects["valueAxis"] = [{"properties": {"start": num(0), "end": num(1)}}]
        if color_by and colors:
            objects["dataPoint"] = _category_colors(color_by, colors)
        elif colors:
            objects["dataPoint"] = _measure_colors(colors)
        if len(values) > 1:
            objects["legend"] = [{"properties": {"show": lit(True), "position": lit("Top")}}]
        sort = [(sort_desc, "Descending")] if sort_desc else None
        return self.add("clusteredColumnChart" if column else "clusteredBarChart", x, y, w, h,
                        roles={"Category": [category], "Y": values}, title=title, subtitle=subtitle,
                        objects=objects, sort=sort, filters=filters)

    def line(self, x, y, w, h, category: tuple, values: list[tuple], title: str, *, subtitle: str | None = None,
             series: tuple | None = None, colors: dict | None = None, percent: bool = True):
        roles = {"Category": [category], "Y": values}
        objects: dict = {"legend": [{"properties": {"show": lit(True), "position": lit("Top")}}]}
        if series:
            roles["Series"] = [series]
            if colors:
                objects["dataPoint"] = _category_colors(series[2], colors)
        elif colors:
            objects["dataPoint"] = _measure_colors(colors)
        if percent:
            objects["valueAxis"] = [{"properties": {"start": num(0), "end": num(1)}}]
        return self.add("lineChart", x, y, w, h, roles=roles, title=title, subtitle=subtitle, objects=objects)

    def table(self, x, y, w, h, columns: list[tuple], title: str, *, subtitle: str | None = None,
              sort_desc: tuple | None = None, filters: list | None = None):
        sort = [(sort_desc, "Descending")] if sort_desc else None
        return self.add("tableEx", x, y, w, h, roles={"Values": columns}, title=title, subtitle=subtitle,
                        sort=sort, filters=filters)

    def matrix(self, x, y, w, h, rows: tuple, columns: tuple | None, values: list[tuple], title: str,
               subtitle: str | None = None, sort_desc: tuple | None = None):
        roles = {"Rows": [rows], "Values": values}
        if columns:
            roles["Columns"] = [columns]
        sort = [(sort_desc, "Descending")] if sort_desc else None
        return self.add("pivotTable", x, y, w, h, roles=roles, title=title, subtitle=subtitle, sort=sort)

    # -- output --------------------------------------------------------------
    def files(self, base: str) -> dict[str, str]:
        page = {"$schema": PAGE_SCHEMA, "name": self.name, "displayName": self.title,
                "displayOption": "FitToPage", "height": PAGE_H, "width": PAGE_W}
        if self.filters:
            page["filterConfig"] = {"filters": self.filters}
        out = {f"{base}/pages/{self.name}/page.json": _dump(page)}
        for v in self.visuals:
            out[f"{base}/pages/{self.name}/visuals/{v['name']}/visual.json"] = _dump(v)
        return out


def _dump(obj) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False) + "\n"


# ---------------------------------------------------------------------------
# Pages
# ---------------------------------------------------------------------------
RULE_NOTE = "On time = closed within 2 business days of the call (City holidays excluded), or a contact note by then."
SLICER_H = 68
TOP = 76 + SLICER_H + GAP                      # first row under the slicers
BODY_H = PAGE_H - M - TOP


def overview() -> Page:
    p = Page("overview", "Inspection timeliness: overview", RULE_NOTE + " Emailed reports only.")
    p.standard_slicers()
    p.cards(TOP, [("On-time %", "On-time %"), ("Judged", "Judged requests"), ("Late", "Late"),
                  ("Open-overdue backlog", "Open & overdue"), ("Open, not due", "Open, not due yet")])
    y = TOP + 96 + GAP
    h = PAGE_H - M - y
    p.line(M, y, 760, h, C("Week start", "Calendar"), [Ms("On-time %")], "On-time % by week",
           subtitle="Week of the call date", series=C("division"), colors=DIVISION_COLORS)
    rx, rw = M + 760 + GAP, CONTENT_W - 760 - GAP
    half = (h - GAP) / 2
    p.bar(rx, y, rw, half, C("division"), [Ms("On-time %")], "On-time % by division",
          colors=DIVISION_COLORS, color_by="division", percent=True)
    p.bar(rx, y + half + GAP, rw, half, C("division"), [Ms("Open-overdue backlog", "Open & overdue")],
          "Open & overdue requests by division", colors=DIVISION_COLORS, color_by="division")
    return p


def weekly() -> Page:
    p = Page("weekly", "Weekly performance", "How each week's requests turned out, by the week they were called in.")
    p.standard_slicers()
    left = 800
    top_h = 290
    p.line(M, TOP, left, top_h, C("Week start", "Calendar"), [Ms("On-time %")], "On-time % by week and division",
           series=C("division"), colors=DIVISION_COLORS)
    p.bar(M, TOP + top_h + GAP, left, BODY_H - top_h - GAP, C("Week start", "Calendar"),
          [Ms("On time", "On time"), Ms("Late", "Late")], "Requests judged each week", column=True,
          colors={"On time": BLUE, "Late": ORANGE})
    p.matrix(M + left + GAP, TOP, CONTENT_W - left - GAP, BODY_H, C("Week start", "Calendar"), C("division"),
             [Ms("On-time %"), Ms("Judged")], "Week by division",
             subtitle="Weeks with fewer than 10 judged requests are noisy")
    return p


def inspectors() -> Page:
    p = Page("inspectors", "Inspectors", "Ranked only with 10 or more judged requests. Click a bar to filter the table.")
    p.standard_slicers()
    left = 470
    p.bar(M, TOP, left, BODY_H, C("Inspector name"), [Ms("On-time % (10+ judged)", "On-time %")],
          "On-time % by inspector", subtitle="Fewer than 10 judged requests, or no inspector assigned: left out",
          percent=True, labels_only=True, sort_desc=Ms("On-time % (10+ judged)"),
          filters=[not_in_filter("Inspector name", ["(no inspector assigned)"])])
    p.matrix(M + left + GAP, TOP, CONTENT_W - left - GAP, BODY_H, C("Inspector name", label="Inspector"), None,
             [Ms("Judged"), Ms("On time"), Ms("On-time %"), Ms("Late"),
              Ms("Open-overdue backlog", "Open & overdue"), Ms("Median business days late (late)", "Median days late"),
              Ms("Font mismatches", "Red font corrected"), Ms("Sample", "Low n?")],
             "Inspector details", subtitle="Most judged first. Low n = fewer than 10 judged: read the rate with care",
             sort_desc=Ms("Judged"))
    return p


def inspector_detail() -> Page:
    p = Page("inspector_detail", "Inspector detail",
             "Pick one inspector. With nobody picked, the page shows everyone.")
    p.slicer(M, 76, 320, C("Inspector name"), "Inspector")
    p.slicer(M + 320 + GAP, 76, 220, C("division"), "Division")
    p.slicer(M + 320 + GAP + 220 + GAP, 76, 360, C("Date", "Calendar"), "Call date", mode="Between")
    p.as_of()
    p.cards(TOP, [("On-time %", "On-time %"), ("Judged", "Judged requests"), ("Late", "Late"),
                  ("Open-overdue backlog", "Open & overdue"),
                  ("Median business days late (late)", "Median days late")])
    y = TOP + 96 + GAP
    h = PAGE_H - M - y
    left = 560
    half = (h - GAP) / 2
    p.line(M, y, left, half, C("Week start", "Calendar"), [Ms("On-time %")], "On-time % by week",
           colors={"On-time %": RULE_COLOR})
    p.bar(M, y + half + GAP, left, half, C("insp_type"), [Ms("On-time %")], "On-time % by inspection type",
          percent=True, sort_desc=Ms("Judged"))
    p.table(M + left + GAP, y, CONTENT_W - left - GAP, h,
            [C("Status label", label="Status"), C("call_date", label="Called"), C("due_date", label="Due"),
             C("business_days_late", label="Business days late"), C("insp_type", label="Type"),
             C("ap_number", label="Permit"), C("address", label="Address")],
            "Late and overdue requests", sort_desc=C("business_days_late"),
            filters=[in_filter("status", ["late", "open_overdue"])])
    return p


def backlog() -> Page:
    p = Page("backlog", "Backlog and data quality",
             "Open & overdue = still open on the latest report and past its due date.")
    p.standard_slicers(inspector=True, insp_type=False, dates=False)
    p.cards(TOP, [("Open-overdue backlog", "Open & overdue"),
                  ("Median business days late (backlog)", "Median days overdue"),
                  ("Unknown (report gap)", "Closed in a report gap"),
                  ("Review queue", "Needs manual match"), ("Data-quality flags", "Data-quality flags")])
    y = TOP + 96 + GAP
    h = PAGE_H - M - y
    left = 380
    p.bar(M, y, left, h, C("Inspector name"), [Ms("Open-overdue backlog", "Open & overdue")],
          "Open & overdue by inspector", sort_desc=Ms("Open-overdue backlog"), colors={"Open-overdue backlog": ORANGE})
    p.table(M + left + GAP, y, CONTENT_W - left - GAP, h,
            [C("division", label="Division"), C("Inspector name", label="Inspector"), C("call_date", label="Called"),
             C("due_date", label="Due"), C("business_days_late", label="Business days overdue"),
             C("insp_type", label="Type"), C("ap_number", label="Permit"), C("address", label="Address")],
            "Open & overdue requests (oldest first)", sort_desc=C("business_days_late"),
            filters=[in_filter("status", ["open_overdue"])])
    return p


def long_term() -> Page:
    p = Page("long_term", "Long-term trend",
             "History sheets (ISD's red font) before the emailed reports; the pipeline's rule after.",
             email_only=False)
    p.slicer(M, 76, 220, C("division"), "Division")
    p.slicer(M + 220 + GAP, 76, 360, C("Date", "Calendar"), "Call date", mode="Between")
    p.as_of()
    p.cards(TOP, [("History on-time %", "History on-time %"), ("History requests", "History requests"),
                  ("On-time %", "Emailed on-time %"),
                  ("Requests from email reports", "Emailed requests")])
    y = TOP + 96 + GAP
    h = PAGE_H - M - y
    left = 820
    p.line(M, y, left, h, C("Month", "Calendar"), [Ms("History on-time %", "History (red font)"),
                                                   Ms("On-time %", "Emailed reports (rule)")],
           "On-time % by month", subtitle="Two methods: compare the shape, not the level",
           colors={"History on-time %": RED_FONT_COLOR, "On-time %": RULE_COLOR})
    rx, rw = M + left + GAP, CONTENT_W - left - GAP
    half = (h - GAP) / 2
    p.bar(rx, y, rw, half, C("division"), [Ms("History on-time %")], "History on-time % by division",
          colors=DIVISION_COLORS, color_by="division", percent=True)
    p.text(rx, y + half + GAP, rw, half, "Reading this page", [
        "History requests come from the City's history sheets and are judged by ISD's own red font "
        "(it doesn't say when a request closed).",
        "From the first emailed report on, requests are judged by the business-day rule.",
        "The 2024–25 Building sheet has about one row per request; later sheets one row per day, so "
        "volumes before and after 10/2025 aren't comparable."])
    return p


def methodology() -> Page:
    p = Page("methodology", "Methodology & validation",
             "Why ISD's red font isn't a reliable late flag, and what the business-day rule changes.")
    p.standard_slicers(insp_type=False)
    p.cards(TOP, [("Red-font on-time %", "Red font on-time %"), ("On-time %", "Rule on-time %"),
                  ("Rule vs red font (pts)", "Difference (points)"),
                  ("Font mismatches", "Requests corrected"), ("Judged", "Judged requests")])
    y = TOP + 96 + GAP
    h = PAGE_H - M - y
    w1, w2 = 470, 380
    p.bar(M, y, w1, h, C("division"), [Ms("Red-font on-time %", "Red font"), Ms("On-time %", "Business-day rule")],
          "On-time % by division: red font vs rule", column=True, percent=True,
          colors={"Red-font on-time %": RED_FONT_COLOR, "On-time %": RULE_COLOR})
    p.bar(M + w1 + GAP, y, w2, h, C("Mismatch reason label"), [Ms("Font mismatches", "Requests")],
          "Why the red font and the rule differ", sort_desc=Ms("Font mismatches"),
          colors={"Font mismatches": ORANGE}, filters=[in_filter("font_mismatch", [True])])
    p.text(M + w1 + GAP + w2 + GAP, y, CONTENT_W - w1 - w2 - 2 * GAP, h, "How the rule works", [
        "Due date: 2 business days after the call. Weekends and City holidays don't count.",
        "On time: closed by the due date, or the inspector left a contact note by then.",
        "Judged: on time, on time (contacted), late, or still open past the due date.",
        "Not judged: open and not yet due, or closed during missing reports.",
        "The red font appears to count calendar days, so weekends and holidays turn on-time requests red.",
        "Check: ISD estimated 50–57% on time; compare with the rule's rate above.",
        "Same requests, same dates: only the late rule differs."])
    return p


DEPLOYMENT_PAGES = (overview, weekly, inspectors, inspector_detail, backlog, long_term)
PRESENTATION_PAGES = (methodology,) + DEPLOYMENT_PAGES


# ---------------------------------------------------------------------------
# Theme and report files
# ---------------------------------------------------------------------------
def theme() -> dict:
    border = {"show": True, "color": {"solid": {"color": GRID}}, "radius": 8}
    return {
        "name": "ISD Permit Inspection",
        "dataColors": [BLUE, ORANGE, AQUA, YELLOW, "#e87ba4", "#008300", "#6250d6", "#e34948"],
        "foreground": INK, "foregroundNeutralSecondary": INK_2, "foregroundNeutralTertiary": MUTED,
        "background": SURFACE, "backgroundLight": PLANE, "backgroundNeutral": AXIS,
        "tableAccent": BLUE, "good": "#0ca30c", "neutral": "#fab219", "bad": "#d03b3b",
        "maximum": "#104281", "center": "#9ec5f4", "minimum": "#cde2fb",
        "textClasses": {
            "callout": {"fontSize": 26, "fontFace": "Segoe UI Semibold", "color": INK},
            "title": {"fontSize": 12, "fontFace": "Segoe UI Semibold", "color": INK},
            "header": {"fontSize": 11, "fontFace": "Segoe UI Semibold", "color": INK},
            "label": {"fontSize": 10, "fontFace": "Segoe UI", "color": INK_2},
        },
        "visualStyles": {
            "page": {"*": {
                "background": [{"color": {"solid": {"color": PLANE}}, "transparency": 0}],
                "outspace": [{"color": {"solid": {"color": PLANE}}, "transparency": 0}],
            }},
            "*": {"*": {
                "background": [{"show": True, "color": {"solid": {"color": SURFACE}}, "transparency": 0}],
                "border": [border],
                "dropShadow": [{"show": False}],
                "padding": [{"top": 8, "bottom": 8, "left": 12, "right": 12}],
                "title": [{"show": True, "fontColor": {"solid": {"color": INK}}, "fontSize": 12,
                           "fontFamily": "Segoe UI Semibold"}],
                "subTitle": [{"fontColor": {"solid": {"color": MUTED}}, "fontSize": 9}],
                "valueAxis": [{"gridlineShow": True, "gridlineColor": {"solid": {"color": GRID}},
                               "gridlineThickness": 1, "labelColor": {"solid": {"color": MUTED}},
                               "titleColor": {"solid": {"color": MUTED}}, "showAxisTitle": False}],
                "categoryAxis": [{"gridlineShow": False, "labelColor": {"solid": {"color": MUTED}},
                                  "showAxisTitle": False}],
                "legend": [{"labelColor": {"solid": {"color": INK_2}}, "fontSize": 9}],
                "labels": [{"color": {"solid": {"color": INK_2}}, "fontSize": 9}],
                "visualHeader": [{"show": True}],
            }},
            "lineChart": {"*": {"lineStyles": [{"strokeWidth": 2, "showMarker": True, "markerSize": 4}]}},
            "cardVisual": {"*": {
                "value": [{"$id": "default", "fontSize": 24, "fontColor": {"solid": {"color": INK}}}],
                "label": [{"$id": "default", "position": "aboveValue", "fontSize": 10,
                           "fontColor": {"solid": {"color": INK_2}}}],
                "outline": [{"$id": "default", "show": False}],
                "borderCustom": [{"$id": "default", "show": False}],
                "padding": [{"top": 6, "bottom": 6, "left": 12, "right": 12}]}},
            "slicer": {"*": {"header": [{"fontColor": {"solid": {"color": INK_2}}, "textSize": 10}],
                              "items": [{"textSize": 10}]}},
            "tableEx": {"*": {"grid": [{"gridHorizontal": True, "gridHorizontalColor": {"solid": {"color": GRID}},
                                         "gridVertical": False, "rowPadding": 4}],
                               "columnHeaders": [{"fontColor": {"solid": {"color": INK}},
                                                  "backColor": {"solid": {"color": PLANE}}}]}},
            "pivotTable": {"*": {"columnHeaders": [{"fontColor": {"solid": {"color": INK}},
                                                    "backColor": {"solid": {"color": PLANE}}}],
                                  "rowHeaders": [{"fontColor": {"solid": {"color": INK_2}}}]}},
            "textbox": {"*": {"background": [{"show": False}], "border": [{"show": False}]}},
        },
    }


def report_files(report_dir: str, model_dir: str, pages, base_theme_json: str) -> dict[str, str]:
    """All files of one report folder (PBIR). pages: page factories, in order."""
    built = [f() for f in pages]
    d = f"{report_dir}/definition"
    version = {"visual": "2.13.0", "report": "3.3.0", "page": "2.1.0"}
    out = {
        f"{report_dir}/definition.pbir": _dump({"$schema": PBIR_SCHEMA, "version": "4.0",
                                                 "datasetReference": {"byPath": {"path": f"../{model_dir}"}}}),
        f"{d}/version.json": _dump({"$schema": VERSION_SCHEMA, "version": "2.0.0"}),
        f"{d}/report.json": _dump({
            "$schema": REPORT_SCHEMA,
            "themeCollection": {
                "baseTheme": {"name": BASE_THEME, "reportVersionAtImport": version, "type": "SharedResources"},
                "customTheme": {"name": THEME_FILE, "reportVersionAtImport": version, "type": "RegisteredResources"},
            },
            "objects": {"outspacePane": [{"properties": {"expanded": lit(False)}}]},
            "resourcePackages": [
                {"name": "SharedResources", "type": "SharedResources",
                 "items": [{"name": BASE_THEME, "path": f"BaseThemes/{BASE_THEME}.json", "type": "BaseTheme"}]},
                {"name": "RegisteredResources", "type": "RegisteredResources",
                 "items": [{"name": THEME_FILE, "path": THEME_FILE, "type": "CustomTheme"}]},
            ],
            "settings": {"useStylableVisualContainerHeader": True, "exportDataMode": "AllowSummarized",
                         "defaultDrillFilterOtherVisuals": True, "allowChangeFilterTypes": True,
                         "useEnhancedTooltips": True,
                         "defaultDisplayUnitsToNone": True},
        }),
        f"{d}/pages/pages.json": _dump({"$schema": PAGES_SCHEMA, "pageOrder": [p.name for p in built],
                                        "activePageName": built[0].name}),
        f"{report_dir}/StaticResources/RegisteredResources/{THEME_FILE}": _dump(theme()),
        f"{report_dir}/StaticResources/SharedResources/BaseThemes/{BASE_THEME}.json": base_theme_json,
    }
    for p in built:
        out.update(p.files(d))
    return out
