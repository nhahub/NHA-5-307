// Offline syntax + identifier check of the Power Query (M) code of every table, using Microsoft's own parser.
// usage: node check_m.js <m_queries.json>      (json = {"Table name": "let ... in ..."})
const fs = require("fs");
const path = require("path");
const nm = process.env.MCHECK_NODE_MODULES || path.join(__dirname, "node_modules");
const PQP = require(path.join(nm, "@microsoft/powerquery-parser"));
const PQLS = require(path.join(nm, "@microsoft/powerquery-language-services"));
const { Type } = require(path.join(nm, "@microsoft/powerquery-parser/lib/powerquery-parser/language"));

const queries = JSON.parse(fs.readFileSync(process.argv[2], "utf8"));

// every dotted library member used in the code (Table.AddColumn, Int64.Type ...) is declared as a constant of type any,
// so only *local* names (step names, parameters, lambda variables) are checked for typos.
const dotted = new Set();
for (const code of Object.values(queries)) {
  for (const m of code.matchAll(/(?<![\w"#.\]])([A-Z][A-Za-z0-9]*\.[A-Z][A-Za-z0-9]*(?:\.[A-Z][A-Za-z0-9]*)*)/g)) dotted.add(m[1]);
}
// Verified standard-library members (checked by hand against the M library reference).  A name that is not in this list
// fails the check, so a typo such as Table.TransformColumnType can never slip through.
const KNOWN = new Set([
  "Date.AddDays", "Date.Day", "Date.DayOfWeek", "Date.EndOfMonth", "Date.From", "Date.Month", "Date.QuarterOfYear",
  "Date.StartOfMonth", "Date.StartOfWeek", "Date.StartOfYear", "Date.ToText", "Date.Year", "DateTime.LocalNow",
  "Day.Monday", "Duration.Days", "ExtraValues.Error", "Int64.Type", "List.AnyTrue", "List.Contains", "List.ContainsAny",
  "List.Dates", "List.Max", "List.Min", "List.Select", "List.Transform", "MissingField.UseNull", "Record.FieldOrDefault",
  "Splitter.SplitByNothing", "Sql.Database", "Table.AddColumn", "Table.FromList", "Table.RenameColumns",
  "Table.SelectColumns", "Table.TransformColumnTypes", "Table.TransformColumns", "Text.Contains", "Text.From",
  "Text.Lower", "Text.Proper", "Text.SplitAny", "Text.Trim",
]);
const unknownLib = [...dotted].filter(n => !KNOWN.has(n));
if (unknownLib.length) { console.log("FAIL library names not in the verified list:", unknownLib.join(", ")); process.exit(1); }
const defs = new Map();
for (const name of dotted) {
  defs.set(name, { kind: PQLS.Library.LibraryDefinitionKind.Constant, label: name, description: name,
    completionItemKind: 21, asPowerQueryType: Type.AnyInstance });
}
// bare (non dotted) library names we rely on
for (const name of ["ServerName", "DatabaseName"]) {
  defs.set(name, { kind: PQLS.Library.LibraryDefinitionKind.Constant, label: name, description: name,
    completionItemKind: 21, asPowerQueryType: Type.AnyInstance });
}
const library = { externalTypeResolver: () => undefined,
  libraryDefinitions: { dynamicLibraryDefinitions: () => new Map(), staticLibraryDefinitions: defs } };

const analysisSettings = {
  inspectionSettings: { ...PQP.DefaultSettings, isWorkspaceCacheAllowed: false, library, eachScopeById: undefined,
    typeStrategy: PQLS.TypeStrategy.Extended },
  isWorkspaceCacheAllowed: false, initialCorrelationId: undefined, traceManager: PQP.DefaultSettings.traceManager,
};
const validationSettings = PQLS.ValidationSettingsUtils.createValidationSettings(analysisSettings.inspectionSettings, { checkDiagnosticsOnParseError: false,
      checkForDuplicateIdentifiers: true, checkInvokeExpressions: false, checkUnknownIdentifiers: true,
      cancellationToken: undefined, source: "check_m" });

(async () => {
  let bad = 0;
  for (const [name, code] of Object.entries(queries)) {
    const doc = PQLS.textDocument("file:///" + encodeURIComponent(name) + ".pq", 1, code);
    const r = await PQLS.validate(doc, analysisSettings, validationSettings);
    if (r.kind !== "Ok" && !(PQP.ResultUtils && PQP.ResultUtils.isOk(r))) { console.log(`FAIL ${name}: validator error`, r.error && r.error.message); bad++; continue; }
    const v = r.value;
    const diags = v ? v.diagnostics : [];
    if (!v || v.hasSyntaxError || diags.length) {
      bad++;
      console.log(`FAIL ${name}: syntaxError=${v && v.hasSyntaxError}`);
      for (const d of diags) console.log(`   line ${d.range.start.line + 1}:${d.range.start.character + 1}  ${d.message}`);
    } else {
      console.log(`ok   ${name}  (${code.split("\n").length} lines, ${dotted.size} library names)`);
    }
  }
  process.exit(bad ? 1 : 0);
})().catch(e => { console.error(e); process.exit(2); });
