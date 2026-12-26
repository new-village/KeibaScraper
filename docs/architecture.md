# KeibaScraper design

[日本語](./architecture.ja.md) · [Usage](./../README.md) · [Record reference](./../Schema.md)

KeibaScraper is a Python SDK for retrieving JRA data for analysis. A user should be able to start in a single Jupyter notebook without running a server, setting up a database or signing up for a cloud service.

## A notebook workflow

1. **Choose a race.** Use `race_list` to find race IDs for a given date, or supply a known ID directly.
2. **Fetch data.** Use `load` to retrieve entries or odds. The SDK handles JRA requests and parsing and returns typed dictionaries.
3. **Run your own model.** Select the fields you need and optionally convert the records to a DataFrame. You choose the features, model, selections and stakes.
4. **Review and submit an order (proposed).** Review the race, bet type, combinations and total stake, then explicitly confirm submission.

The current public data API covers steps 1 and 2. Step 3 runs in the user's Python code. Step 4 describes a future design.

## Where new features belong

| Concern | SDK | Caller |
|---|---|---|
| Retrieval | Fetch requested records and preserve published fields and source times | Choose when to fetch data and which history to keep |
| Analysis | Document fields, types and missing values | Prepare features, predict, evaluate and allocate a budget |
| Orders (proposed) | Validate, preview, submit and check the status of a specified order | Decide whether to order and explicitly request submission |

For example, the SDK can fetch pre-race odds once. The caller decides whether to poll every meeting on a schedule or act on a change in odds.

## Possible extensions

- **A betting client (PAT)** would be separate from public data access. Preview and confirmation would be separate operations so rerunning a data or prediction cell could never place an order. A confirmation could be used only once. If submission has an unknown outcome, check acceptance before retrying. Keep credentials out of notebook output and logs.
- **MCP support**, if added, would be an optional module calling the Python API. Its default scope would be read-only, on-demand access to public data, with no order permissions. Python users would need neither an MCP server nor its dependencies.
