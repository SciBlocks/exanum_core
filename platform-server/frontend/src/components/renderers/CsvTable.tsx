import { useMemo, useState } from "react";
import {
  createColumnHelper,
  flexRender,
  getCoreRowModel,
  getPaginationRowModel,
  getSortedRowModel,
  useReactTable,
} from "@tanstack/react-table";
import type { SortingState } from "@tanstack/react-table";

type Row = Record<string, string>;

function parseCsv(text: string, delimiter: string): { columns: string[]; rows: Row[] } {
  const lines = text.replace(/\r\n/g, "\n").split("\n").filter((l) => l.length > 0);
  if (lines.length === 0) return { columns: [], rows: [] };
  const headers = lines[0].split(delimiter).map((h) => h.trim());
  const rows: Row[] = [];
  for (let i = 1; i < lines.length; i++) {
    const cells = lines[i].split(delimiter);
    const row: Row = {};
    for (let c = 0; c < headers.length; c++) {
      row[headers[c] || `col${c}`] = cells[c] ?? "";
    }
    rows.push(row);
  }
  return { columns: headers, rows };
}

export function CsvTable({ text, filename }: { text: string; filename: string }) {
  const delim = filename.toLowerCase().endsWith(".tsv") ? "\t" : ",";
  const { columns, rows } = useMemo(() => parseCsv(text, delim), [text, delim]);
  const [sorting, setSorting] = useState<SortingState>([]);

  const cols = useMemo(() => {
    const helper = createColumnHelper<Row>();
    return columns.map((name) =>
      helper.accessor((r) => r[name], {
        id: name || Math.random().toString(36).slice(2),
        header: name || "",
        cell: (info) => <span>{String(info.getValue() ?? "")}</span>,
      }),
    );
  }, [columns]);

  const table = useReactTable({
    data: rows,
    columns: cols,
    state: { sorting },
    onSortingChange: setSorting,
    getCoreRowModel: getCoreRowModel(),
    getSortedRowModel: getSortedRowModel(),
    getPaginationRowModel: getPaginationRowModel(),
    initialState: { pagination: { pageSize: 50 } },
  });

  return (
    <div className="renderer-csv">
      <div className="csv-meta">
        {rows.length} lignes · {columns.length} colonnes
      </div>
      <div className="csv-scroll">
        <table className="csv-table">
          <thead>
            {table.getHeaderGroups().map((hg) => (
              <tr key={hg.id}>
                {hg.headers.map((h) => (
                  <th
                    key={h.id}
                    onClick={h.column.getToggleSortingHandler()}
                    className={h.column.getCanSort() ? "sortable" : ""}
                  >
                    {flexRender(h.column.columnDef.header, h.getContext())}
                    {{ asc: " ↑", desc: " ↓" }[h.column.getIsSorted() as string] ?? ""}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr key={r.id}>
                {r.getVisibleCells().map((c) => (
                  <td key={c.id}>{flexRender(c.column.columnDef.cell, c.getContext())}</td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <div className="csv-pager">
        <button
          className="btn btn-ghost"
          onClick={() => table.previousPage()}
          disabled={!table.getCanPreviousPage()}
        >
          ←
        </button>
        <span>
          page {table.getState().pagination.pageIndex + 1} / {table.getPageCount()}
        </span>
        <button
          className="btn btn-ghost"
          onClick={() => table.nextPage()}
          disabled={!table.getCanNextPage()}
        >
          →
        </button>
      </div>
    </div>
  );
}
