# KeibaScraper design

[日本語](./architecture.ja.md) · [Usage](./../README.md) · [Record reference](./../Schema.md)

KeibaScraper is a Python SDK for retrieving JRA data for analysis. A user should be able to start in a single Jupyter notebook without running a server, setting up a database or signing up for a cloud service.

## A notebook workflow

1. **Choose a race.** Use `race_list` to find race IDs for a given date, or supply a known ID directly.
2. **Fetch data.** Use `load` to retrieve entries or odds. The SDK handles JRA requests and parsing and returns typed dictionaries.
3. **Run your own model.** Select the fields you need and optionally convert the records to a DataFrame. You choose the features, model, selections and stakes.
4. **Review an order (optional).** Create `order = ks.PatOrder(race_id, bets)` to check the race, markets, combinations and total stake offline.
5. **Query the account (optional).** Use `PatClient` to check the purchase limit and receipts. This development build disables live purchases.

Steps 1–4 require no credentials. All steps use the base installation.

## Where new features belong

| Concern | SDK | Caller |
|---|---|---|
| Retrieval | Fetch requested records and preserve published fields and source times | Choose when to fetch data and which history to keep |
| Analysis | Document fields, types and missing values | Prepare features, predict, evaluate and allocate a budget |
| Orders | Validate, preview, submit and check the status of a specified order | Decide whether to order and explicitly request submission |

For example, the SDK can fetch pre-race odds once. The caller decides whether to poll every meeting on a schedule or act on a change in odds.

## PAT responsibilities and verification

- `PatOrder` keeps the reviewed selections. Editing the input or the copy returned by `order.bets` leaves the order unchanged. The object is consumed when entry verification starts. Rerunning the creation cell makes another order. The caller handles reconciliation across orders.
- For security, members fund their own accounts on JRA's official site. The SDK uses the PIN only at login and releases its references to the credentials when the login attempt ends.
- Each `PatClient` owns a `requests.Session` separate from the public `Client`. The client disables redirects and automatic retries, checks the form, menu and purchase limit, and stops on unsupported pages. Exit clears cookies and session data. Server-side logout requirements await verification.
- Live order submission is disabled. The order flow validates the meeting, race, availability and runners, then reads the market, selections and amounts back from each encoded line and verifies the total. An uncertain receipt results in `unknown` and prevents reuse of the order.

An out-of-hours notice in EUC-JP, Shift_JIS or UTF-8, or an HTTP 403 response, stops the client before any authentication data is sent.

For simulated orders, the client reads back the prepared POST body and verifies the full race ID and each selection. It passes that same request to an in-memory adapter once. Only explicit rejection of every matching line yields `rejected`. Partial or missing decisions yield `unknown`. The JSON envelope and rejection criteria used in tests await confirmation against the live protocol.

### Demo and live verification

The [public PC demo](https://jra.jp/IPAT_TAIKEN/index.html) skips member authentication and creates receipts locally. The [developer checks](./../CONTRIBUTING.md#pat-checks) read the demo forms and sample JSON, use the purchase limit from the daily summary and reproduce the local receipt step. They send no credentials and do not update history. The live authentication, token updates and account queries have only been exercised with synthetic HTTP responses.

## Possible extensions

- **MCP support**, if added, would be an optional module calling the Python API. Its default scope would be read-only, on-demand access to public data, with no order permissions. Python users would need neither an MCP server nor its dependencies.
