// Power Query for the Requests table (Home > Transform data > New source > Blank query)
// Needs two other queries: SheetUrl (a text parameter) and SheetTabs (see SheetTabs.pq).
let
    // Find the tab by name (any capitalisation). Prefer a sheet over a table of the same name.
    TabName = (r) => Text.Lower(Text.Trim(Text.From(Record.FieldOrDefault(r, "Name",
        Record.FieldOrDefault(r, "name", Record.FieldOrDefault(r, "Item", "")))))),
    Matches = Table.SelectRows(SheetTabs, each TabName(_) = "requests_classified"),
    Ranked = Table.Sort(Table.AddColumn(Matches, "_rank", each
        if Text.From(Record.FieldOrDefault(_, "ItemKind", "Sheet")) = "Sheet" then 0 else 1), {"_rank"}),
    Tab = if Table.IsEmpty(Ranked) then error Error.Record("Tab not found",
            "The sheet has no tab named requests_classified. Check the SheetUrl parameter (Transform data > Edit parameters). "
            & "Tabs found: " & Text.Combine(List.Transform(Table.ToRecords(SheetTabs), each TabName(_)), ", "))
        else Ranked{0}[Data],
    Headers = if List.Contains(Table.ColumnNames(Tab), "inspection_request_id") then Tab
        else Table.PromoteHeaders(Tab, [PromoteAllScalars = true]),
    Selected = Table.SelectColumns(Headers, {"inspection_request_id", "match_key", "inspector", "ward", "call_datetime", "ap_number", "address", "insp_type", "work_group", "fulfilled_late", "is_red", "division", "source_email_id", "source_attachment_id", "source_filename", "ingested_at", "source_row_number", "ingestion_batch_id", "first_seen_report_date", "last_seen_report_date", "seen_report_dates", "n_reports", "first_note_date", "ever_red", "dedupe_mark", "review_flag", "review_reason", "call_date", "sla_business_days", "due_date", "as_of", "is_open", "last_seen_latest_possible", "status", "is_late", "is_judged", "business_days_late", "business_days_open", "font_mismatch", "mismatch_reason", "dq_flags", "record_source", "export_batch_id", "export_source_files"}, MissingField.UseNull),
    Blanks = Table.ReplaceValue(Selected, "", null, Replacer.ReplaceValue, {"call_datetime", "is_red", "source_row_number", "first_seen_report_date", "last_seen_report_date", "n_reports", "first_note_date", "ever_red", "review_flag", "call_date", "sla_business_days", "due_date", "as_of", "is_open", "last_seen_latest_possible", "is_late", "is_judged", "business_days_late", "business_days_open", "font_mismatch"}),
    Typed = Table.TransformColumnTypes(Blanks, {{"inspection_request_id", type text}, {"match_key", type text}, {"inspector", type text}, {"ward", type text}, {"call_datetime", type datetime}, {"ap_number", type text}, {"address", type text}, {"insp_type", type text}, {"work_group", type text}, {"fulfilled_late", type text}, {"is_red", type logical}, {"division", type text}, {"source_email_id", type text}, {"source_attachment_id", type text}, {"source_filename", type text}, {"ingested_at", type text}, {"source_row_number", Int64.Type}, {"ingestion_batch_id", type text}, {"first_seen_report_date", type date}, {"last_seen_report_date", type date}, {"seen_report_dates", type text}, {"n_reports", Int64.Type}, {"first_note_date", type date}, {"ever_red", type logical}, {"dedupe_mark", type text}, {"review_flag", type logical}, {"review_reason", type text}, {"call_date", type date}, {"sla_business_days", Int64.Type}, {"due_date", type date}, {"as_of", type date}, {"is_open", type logical}, {"last_seen_latest_possible", type date}, {"status", type text}, {"is_late", type logical}, {"is_judged", type logical}, {"business_days_late", Int64.Type}, {"business_days_open", Int64.Type}, {"font_mismatch", type logical}, {"mismatch_reason", type text}, {"dq_flags", type text}, {"record_source", type text}, {"export_batch_id", type text}, {"export_source_files", type text}}, "en-US")
in
    Typed
