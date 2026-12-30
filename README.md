# hubspot-2027-check

HubSpot has five deadlines in 2027. Two of them break calls: design manager serverless functions stop running on February 1, and the OAuth v1 endpoints start returning errors on February 16. On the other three, support ends: v4 APIs on March 30, Projects 2025.2 in March, and every v1-v3 API plus legacy public and private apps in September. Unsupported calls may keep working for a while, but HubSpot no longer fixes them, and Marketplace apps on them lose certification or can be delisted. This script lists the places in your code that hit one of these deadlines, with the date and what to move to.

One Python file, no dependencies, Python 3.8 or newer.

Run against the `example/` folder in this repo, on December 30, 2026:

```
$ python hubspot_check.py example

Deadline 2027-02-01 (33 days left): 2 hit(s)
  cms-theme/my-theme/api.functions/serverless.json:1:1  design manager function folder
    ->  a function in a developer project (served from /hs/serverless/)
      note: functions in this folder stop running; HubSpot can't migrate them for you
  cms-theme/my-theme/templates/home.html:4:10  /_hcms/api/
    ->  /hs/serverless/ in a developer project
      note: design manager functions stop running; requests to /_hcms/api/ fail

Deadline 2027-02-16 (48 days left): 2 hit(s)
  crm-sync/src/auth.ts:6:50  /oauth/v1/token  ->  POST /oauth/2026-03/token
      note: send every parameter as a form-encoded body field, not in the query string
  crm-sync/src/auth.ts:15:18  oauth access token get (SDK)
    ->  POST /oauth/2026-03/token/introspect
      note: the latest release, 14.1.3 (npm, 2026-11-02), still sends this call to
            /oauth/v1/access-tokens/{token}; updating the SDK does not fix it today:
            switch to the SDK's oauth.v3.advancedApi client or call the new endpoint
            directly

Deadline March 2027: 1 hit(s)
    (HubSpot gives no day; counted from 2027-03-01, 61 days left)
  card-extension/hsproject.json:4:23  platformVersion 2025.2
    ->  platformVersion 2026.09
      note: supported through March 2027

Deadline 2027-03-30 (90 days left): 1 hit(s)
  crm-sync/src/deals.ts:8:24  /crm/v4/  ->  date-based version 2026-09

Deadline September 2027: 4 hit(s)
    (HubSpot gives no day; counted from 2027-09-01, 245 days left)
  crm-sync/package.json:5:5  @hubspot/api-client ^13.4.0
    ->  direct calls to date-based 2026-09 endpoints
      note: the latest release, 14.1.3 (npm, 2026-11-02), still builds v3, v4 and
            /oauth/v1 paths, so every call made through it is a legacy call
  crm-sync/scripts/export_lists.py:9:45  /contacts/v1/  ->  date-based version 2026-09
      note: the path shape can change; some v1 and v2 endpoints have no date-based
            equivalent yet
  crm-sync/src/auth.ts:6:50  OAuth app without hsproject.json
    ->  a Projects-based app (hs app migrate)
      note: if this is a public app created before June 23, 2026, it is a legacy app: it
            loses support and becomes eligible for Marketplace delisting
  crm-sync/src/deals.ts:4:24  /crm/v3/  ->  /crm/objects/2026-09/deals
      note: same contract per HubSpot's migration guide; confirm the full new URL

Sources (checked 2026-12-30):
  https://developers.hubspot.com/changelog/deprecating-support-for-hubspot-v4-apis
  https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when
  https://developers.hubspot.com/changelog/sunsetting-design-manager-serverless-functions-and-older-node.js-runtimes-for-custom-code-actions
  https://developers.hubspot.com/docs/api-reference/legacy/authentication/oauth-tokens/v1/migration-guide
  https://developers.hubspot.com/docs/api-reference/legacy/migration-guide
  https://developers.hubspot.com/docs/apps/developer-platform/build-apps/migrate-an-app/overview

Not visible in code: Node.js 20 custom code actions in workflows, legacy private apps,
and runtime calls. Check Development > Migrations and Development > Legacy apps in
HubSpot.
platformVersion: HubSpot's pages disagree on the current platformVersion: the legacy
changelog says 2026.09, the migrate-an-app guide says 2026.03. Both run Node.js 24, so
neither is flagged here; target 2026.09 for new work.
  https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when
  https://developers.hubspot.com/docs/apps/developer-platform/build-apps/migrate-an-app/overview
```

## The official SDKs are part of the problem

The latest `@hubspot/api-client` (14.1.3 on npm, released November 2, 2026) and `hubspot-api-client` (13.0.0 on PyPI, same day) still send token requests to `/oauth/v1/token`, associations to `/crm/v4/`, workflow actions to `/automation/v4/` and almost everything else to v3. Code that calls `hubspot.oauth.tokensApi.create(...)` has no `/v1/` anywhere in it and still starts getting errors on February 16. Both SDKs also ship an `oauth.v3` client (`oauth.v3.advancedApi`, in Python `oauth.v3.advanced_api`) with token, introspect and revoke calls on `/oauth/v3/`; HubSpot sunsets only v1 on February 16 and recommends `/oauth/2026-03` for v3 users too, so moving your OAuth calls to it is a way out without leaving the SDK. The script reports these calls by their SDK names, and the SDK itself as a dependency, so they don't hide behind the library.

## What changes on each date

| Deadline | What stops or loses support | Move to | How much work |
|---|---|---|---|
| Feb 1, 2027 | Design manager serverless functions; requests to `/_hcms/api/` fail | A function in a developer project, served from `/hs/serverless/` | A rebuild per function, plus every template and module that calls it. HubSpot can't migrate them for you. [hubspot-serverless-migrate](https://github.com/DmitruNS/hubspot-serverless-migrate) does the mechanical part. |
| Feb 16, 2027 | `POST /oauth/v1/token`, `GET /oauth/v1/access-tokens/{token}`, `GET` and `DELETE /oauth/v1/refresh-tokens/{token}` | `/oauth/2026-03/token`, `/token/introspect`, `/token/revoke` | Token exchange is a path change with form-encoded parameters. Introspection returns a new response model, so code reading token metadata changes too. |
| March 2027 (no day given) | Developer projects on `platformVersion` 2025.2 | 2026.09 | `hs project migrate`, then redeploy. 2025.1, 2023.2 and 2023.1 are already sunset: builds and deploys on them are blocked. |
| Mar 30, 2027 | v4 APIs (`/crm/v4/`, `/automation/v4/`) | Date-based version 2026-09 | Path and sometimes request shape. Marketplace apps on unsupported versions can be denied certification. |
| September 2027 (no day given) | v1, v2 and v3 APIs, including `/oauth/v3/`; legacy public apps (created before June 23, 2026); legacy private apps | Date-based version 2026-09; Projects-based apps | Many v3 endpoints only change path, for example `/crm/v3/objects/contacts` to `/crm/objects/2026-09/contacts`. Some v1 and v2 endpoints have no date-based equivalent yet. After this date, Marketplace apps still calling v1-v4 lose certification, and apps on the legacy architecture become eligible for delisting. |

Where HubSpot gives only a month, the script counts days from the 1st, so `--fail-within` errs early rather than late.

Sources, all read on December 30, 2026:
- [Sunsetting design manager serverless functions](https://developers.hubspot.com/changelog/sunsetting-design-manager-serverless-functions-and-older-node.js-runtimes-for-custom-code-actions)
- [Migrate from the OAuth v1 API](https://developers.hubspot.com/docs/api-reference/legacy/authentication/oauth-tokens/v1/migration-guide)
- [HubSpot v4 APIs going unsupported in March 2027](https://developers.hubspot.com/changelog/deprecating-support-for-hubspot-v4-apis)
- [Legacy APIs and apps: what's going unsupported and when](https://developers.hubspot.com/changelog/legacy-apis-and-legacy-apps-whats-going-unsupported-and-when)
- [Legacy API migration guide](https://developers.hubspot.com/docs/api-reference/legacy/migration-guide)
- [Determine your migration path](https://developers.hubspot.com/docs/apps/developer-platform/build-apps/migrate-an-app/overview)

HubSpot's pages disagree on the current `platformVersion`: the legacy changelog says 2026.09, the migration path guide says 2026.03. The serverless changelog says both run Node.js 24, so the script flags neither and suggests 2026.09 for new work. If a page changes, open an issue and I'll update the rules.

## What it can't see

- Node.js 20 custom code actions in workflows. They live in HubSpot, not in your repository. Since November 17, 2026 they can't be saved; they still run, and moving them to Node.js 24 means rewriting callback-style handlers.
- Whether a private app is a legacy one. Check Development > Legacy apps in your HubSpot account.
- API calls built at runtime from variables, bare paths in a file that never names HubSpot (for example, when the base URL lives in another file), and calls made by tools outside the repo. HubSpot's own list is in Development > Migrations > APIs, and it counts runtime calls.

The "OAuth app without hsproject.json" line is a hint, not a verdict: HubSpot's guide says an app without `hsproject.json` isn't on the projects framework, but only a public app created before June 23, 2026 counts as a legacy public app.

## Usage

```
python hubspot_check.py                     # scan the current folder
python hubspot_check.py src theme           # scan several paths
python hubspot_check.py . --json            # machine-readable output
python hubspot_check.py . --fail-within 30  # exit 1 if a deadline is within 30 days, or already passed
```

It reads source, config, template and docs files (`.js`, `.ts`, `.py`, `.php`, `.html`, `.json`, `.yaml`, `.env` and others) and skips `node_modules`, `vendor`, virtualenvs and build folders. URLs on `api.hubapi.com`, `api.hubspot.com` and regional hosts like `api-eu1.hubapi.com` are always checked. Bare paths such as `"/crm/v3/objects"` and SDK calls are checked only in files that name HubSpot (a HubSpot URL, an `@hubspot/...` or `hubspot` import, or the word itself), so a Stripe or Google Analytics path in the next file stays quiet.

In a terminal, long lines wrap to its width, and a finding that doesn't fit puts its replacement on the next line, under `->`. Piped or redirected output keeps one finding per line, so `grep` and logs see whole lines. The example above is an 88-column terminal.

Tested on five public HubSpot repositories (oauth-quickstart-nodejs, cms-theme-boilerplate, hubspot-project-components, ui-extensions-examples, sample-workflow-custom-code): 49 hits, each one a real HubSpot call, dependency or project setting.

### In CI

```yaml
# .github/workflows/hubspot-2027.yml
name: hubspot-2027
on: [push, pull_request]
jobs:
  check:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v7
      - run: curl -fsSLO https://raw.githubusercontent.com/DmitruNS/hubspot-2027-check/main/hubspot_check.py
      - run: python3 hubspot_check.py . --fail-within 30
```

## Tests

```
python -m unittest -v test_hubspot_check
```

## Need it done before the date?

I can do the migration for a fixed price: OAuth moved to `/oauth/2026-03`, v3 and v4 calls moved to 2026-09, the project upgraded or the legacy app migrated, each path tested against a HubSpot test account before the deadline. Open an issue titled "Migration help" with the scan output, and I'll reply with a price and a date.

Fixed prices, the $49 audit and how ordering works are on one page: https://crewzo.dev/hubspot/

## License

MIT
