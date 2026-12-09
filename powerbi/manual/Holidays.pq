let
    // Find the tab by name (any capitalisation). Prefer a sheet over a table of the same name.
    TabName = (r) => Text.Lower(Text.Trim(Text.From(Record.FieldOrDefault(r, "Name",
        Record.FieldOrDefault(r, "name", Record.FieldOrDefault(r, "Item", "")))))),
    Matches = Table.SelectRows(SheetTabs, each TabName(_) = "holidays"),
    Ranked = Table.Sort(Table.AddColumn(Matches, "_rank", each
        if Text.From(Record.FieldOrDefault(_, "ItemKind", "Sheet")) = "Sheet" then 0 else 1), {"_rank"}),
    Tab = if Table.IsEmpty(Ranked) then error Error.Record("Tab not found",
            "The sheet has no tab named holidays. Check the SheetUrl parameter (Transform data > Edit parameters). "
            & "Tabs found: " & Text.Combine(List.Transform(Table.ToRecords(SheetTabs), each TabName(_)), ", "))
        else Ranked{0}[Data],
    Headers = if List.Contains(Table.ColumnNames(Tab), "date") then Tab
        else Table.PromoteHeaders(Tab, [PromoteAllScalars = true]),
    Selected = Table.SelectColumns(Headers, {"date", "name"}, MissingField.UseNull),
    Blanks = Table.ReplaceValue(Selected, "", null, Replacer.ReplaceValue, {"date"}),
    Typed = Table.TransformColumnTypes(Blanks, {{"date", type date}, {"name", type text}}, "en-US")
in
    Typed
