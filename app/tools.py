"""Tools (Stage 4+). All data is local in data/catalogue.json; no APIs are called."""
import json
import re
from pathlib import Path
from typing import Literal

import pandas as pd
from langchain_core.tools import tool
import matplotlib
import matplotlib.pyplot as plt

from app.rag import search_policies

CATALOGUE = json.loads(Path("data/catalogue.json").read_text())
TABLES: dict[str, pd.DataFrame] = {}      # table_id -> data fetched or computed in this session
PROVENANCE: dict[str, list[dict]] = {}    # table_id -> steps that produced it


# @tool
# def search_data_source(query: str) -> list[dict]:
#     """Find indicators matching a topic, e.g. "GDP", "population", "renewable energy"."""
#     words = query.lower().split()
#     return [{"code": code, "title": e["title"], "unit": e["unit"], "topic": e["topic"]}
#             for code, e in CATALOGUE.items()
#             if any(w in f"{e['title']} {e['topic']} {e['description']}".lower() for w in words)]

#stage 9
# An empty or “all” query lists every indicator.
# A query that matches nothing returns the full list with a note
@tool
def search_data_source(query: str = "") -> list[dict]:
    """Find indicators matching a topic, e.g. "GDP", "population", "renewable energy".
    If nothing matches (or the query is empty), every indicator is listed.
    Each result shows the latest year with a value for each country."""
    def describe(code, e):
        latest = {c: max((int(y) for y, v in vals.items() if v is not None), default=None)
                  for c, vals in e["values"].items()}
        return {"code": code, "title": e["title"], "unit": e["unit"], "latest_year": latest}

    words = query.lower().split()
    found = [describe(c, e) for c, e in CATALOGUE.items()
             if any(w in f"{c} {e['title']} {e['topic']} {e['description']}".lower() for w in words)]
    return found or [describe(c, e) for c, e in CATALOGUE.items()]


@tool
def fetch_dataset(code: str, countries: list[str], start_year: int, end_year: int) -> dict:
    """Get one indicator for ISO3 countries (e.g. ["SAU", "ARE", "QAT"]) and a year range.
    Returns a table_id to use with the other tools."""
    code, countries = code.upper(), [c.upper() for c in countries]
    entry = CATALOGUE.get(code)
    if entry is None:
        return {"error": f"No indicator {code}"}
    rows = [{"country": c, "year": int(y), "value": v}
            for c in countries for y, v in entry["values"].get(c, {}).items()
            if start_year <= int(y) <= end_year]
    if not rows:
        return {"error": f"No {code} data for {countries} in {start_year}-{end_year}"}
    table_id = f"{code}_{'-'.join(countries)}_{start_year}-{end_year}"
    TABLES[table_id] = pd.DataFrame(rows)
    PROVENANCE[table_id] = [{"step": "fetch", "code": code, "source": entry["source"],
                             "countries": countries, "years": [start_year, end_year]}]
    df = TABLES[table_id]
    return {"table_id": table_id, "title": entry["title"], "unit": entry["unit"],
            "rows": len(rows), "source": entry["source"], "note": entry.get("note", ""),
            "values": df.astype(object).where(df.notna(), None).to_dict("records")}


@tool
def inspect_dataframe(table_id: str) -> dict:
    """Check a table: years covered, missing values per country, and how it was produced."""
    df = TABLES.get(table_id)
    if df is None:
        return {"error": f"No table {table_id}. Fetch it first."}
    coverage = {c: {"years": [int(g.year.min()), int(g.year.max())],
                    "missing_years": g[g.value.isna()].year.tolist()}
                for c, g in df.groupby("country")}
    return {"table_id": table_id, "rows": len(df), "columns": list(df.columns),
            "coverage": coverage, "provenance": PROVENANCE[table_id]}


@tool
def run_pandas_analysis(table_ids: list[str],
                        operation: Literal["yoy_change", "total_change", "ratio", "summary"]) -> dict:
    """Run one predefined analysis and store the result as a new table.
    yoy_change: year-on-year % change per country (1 table).
    total_change: % change from first to last year per country (1 table).
    ratio: first table divided by second, e.g. GDP / population = GDP per capita (2 tables).
    summary: min, max and mean per country (1 table)."""
    if any(t not in TABLES for t in table_ids):
        return {"error": "Unknown table_id. Fetch the data first."}
    df = TABLES[table_ids[0]].sort_values(["country", "year"])
    if operation == "yoy_change":
        result = df.assign(yoy_change_pct=df.groupby("country").value.pct_change(fill_method=None) * 100)
    elif operation == "total_change":
        g = df.dropna().groupby("country").value
        result = ((g.last() / g.first() - 1) * 100).rename("total_change_pct").reset_index()
    elif operation == "ratio":
        if len(table_ids) != 2:
            return {"error": "ratio needs two table_ids: [numerator, denominator]"}
        m = df.merge(TABLES[table_ids[1]], on=["country", "year"], suffixes=("_a", "_b"))
        result = m.assign(value=m.value_a / m.value_b)[["country", "year", "value"]]
    else:
        result = df.groupby("country").value.agg(["min", "max", "mean"]).reset_index()
    result_id = f"{operation}_{len(TABLES)}"
    TABLES[result_id] = result
    PROVENANCE[result_id] = [s for t in table_ids for s in PROVENANCE[t]] + \
                            [{"step": operation, "inputs": table_ids}]
    return {"table_id": result_id, "result": result.round(2).to_dict("records")}


@tool
def generate_chart(table_id: str, title: str, column: str = "value") -> dict:
    """Draw a line chart (one line per country over the years) and save it as a PNG.
    Use column="yoy_change_pct" for yoy_change results."""
    matplotlib.use("Agg")


    df = TABLES.get(table_id)
    if df is None or not {"country", "year", column} <= set(df.columns):
        return {"error": f"Table {table_id} has no country/year/{column} columns to plot"}
    fig, ax = plt.subplots()
    fig.set_size_inches(8, 4.5)
    for country, g in df.groupby("country"):
        ax.plot(g.year, g[column], marker="o", label=country)
    ax.set(title=title, xlabel="Year") 
    ax.legend()
    path = Path("data/charts") / f"{table_id}.png"
    path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(path, dpi=120, bbox_inches="tight")
    plt.close(fig)
    return {"chart": str(path)}


@tool
def publish_report(title: str, content: str) -> dict:
    """Mock publish: save the report to data/published/. Use only after human approval."""
    name = re.sub(r"[^a-z0-9]+", "_", title.lower()).strip("_")[:50] or "report"
    path = Path("data/published") / f"{name}.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"# {title}\n\n{content}\n")
    return {"status": "published", "path": str(path)}

@tool
def export_table(code: str, countries: list[str], start_year: int, end_year: int, filename: str) -> dict:
    """Fetch one indicator and save it as a CSV file in data/exports/.
    This writes a file, so a human must approve it first. Use only when the user asks to export or save."""
    result = fetch_dataset.invoke({"code": code, "countries": countries,
                                   "start_year": start_year, "end_year": end_year})
    if "error" in result:
        return result
    df = TABLES[result["table_id"]]
    name = re.sub(r"[^A-Za-z0-9_.-]+", "_", filename).strip("_") or result["table_id"]
    if not name.lower().endswith(".csv"):
        name += ".csv"
    path = Path("data/exports") / name
    path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(path, index=False, encoding="utf-8")
    return {"status": "exported", "path": str(path), "rows": len(df)}


TOOLS = [search_data_source, fetch_dataset, inspect_dataframe, run_pandas_analysis,
         generate_chart, publish_report, export_table, search_policies] #stage 11

# Stage 11: these change something outside the conversation, so a human approves them first
WRITE_TOOLS = {"publish_report", "export_table"}



