# KeibaScraper design

[日本語](./architecture.ja.md) · [Usage](./../README.md) · [Record reference](./../Schema.md)

KeibaScraper is a Python SDK for retrieving JRA data for analysis. A user should be able to start in a single Jupyter notebook without running a server, setting up a database or signing up for a cloud service.

## A notebook workflow

1. **Choose a race.** Use `race_list` to find race IDs for a given date, or supply a known ID directly.
2. **Fetch data.** Use `load` to retrieve entries or odds. The SDK handles JRA requests and parsing and returns typed dictionaries.
3. **Run your own model.** Select the fields you need and optionally convert the records to a DataFrame. You choose the features, model, selections and stakes.
4. **Review an order (optional).** Create `order = ks.PatOrder(race_id, bets)` to check the race, markets, combinations and total stake offline.
5. **Submit (optional).** In a separate cell, sign in with `PatClient` and call `pat.purchase(order)` only if you decide to purchase.

Steps 1–4 work without PAT credentials or a browser. Only step 5 and PAT account queries need the optional installation.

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
- Each `PatClient` handles one login. With an active event loop, as in Jupyter, a dedicated thread owns the browser. The public `Client` shares no cookies or caches with the browser. Entry verification disables retries and caching.
- `purchase(race_id, bets)` follows the same validation and screen checks. The client verifies every line again at the confirmation dialog. If the response after confirmation cannot be verified, it returns `unknown`. Check the official history without resubmitting because the order may have succeeded.
- Login disables saved details and verifies both the regular betting button and purchase limit. The client stops on agreements and re-entry prompts. `PatError` reports a fixed description of the stage. A background POST response or HTTP 200 alone cannot establish a session.

Automated tests use synthetic screens with external networking disabled. Before deposit support was removed, a member tested the desktop flow with a pre-funded account and verified login, purchase acceptance, a matching receipt in the history and the change in purchase limit. Chromium on Linux is outside [JRA's tested environments](https://www.jra.go.jp/dento/dousa.html).

### Why PAT uses a browser

`requests` manages cookies but does not run JavaScript. In the [official demo](https://jra.jp/IPAT_TAIKEN/index.html), JavaScript builds the initial login form. Sample receipt history is available as JSON. The browser generates the simulated regular betting response locally and the history stays unchanged. The demo alone cannot establish whether an HTTP client can authenticate, verify selections and stakes before submission, and identify an accepted order on the live service.

[Offline developer checks](./../CONTRIBUTING.md#local-checks) use `requests` to read saved demo data and cross-check the purchase limit, receipt history, receipt details and racecard. Synthetic exchanges exercise order and receipt checks for regular betting across eight markets. The public `PatClient` does not call this code.

## Possible extensions

- **MCP support**, if added, would be an optional module calling the Python API. Its default scope would be read-only, on-demand access to public data, with no order permissions. Python users would need neither an MCP server nor its dependencies.
