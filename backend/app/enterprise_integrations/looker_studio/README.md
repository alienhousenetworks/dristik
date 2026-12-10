# Dristik — Looker Studio Community Connector

This is the source of a Looker Studio Community Connector for the Dristik BI feeds (schema v1). It is not a
published connector in the Looker Studio gallery: deploy it to your own Google account (or ask Dristik for the
organisation deployment link).

## Deploy

1. Open https://script.google.com and create a project.
2. In Project settings, tick "Show appsscript.json". Replace `Code.gs` and `appsscript.json` with these files.
3. Deploy → **Test deployments** → install the head deployment, or **New deployment** for a versioned one (Looker Studio uses the
   head deployment). Copy the deployment ID.
4. Open `https://lookerstudio.google.com/datasources/create?connectorId=<DEPLOYMENT_ID>`.

## Authenticate

* **API key (default):** in Dristik, Integrations Center → BI Integrations → Create key with the `bi:read`
  scope. Paste it when Looker Studio asks for a key. The key carries a project allow-list, a role ceiling, an
  expiry, a rate limit and a daily row quota; revoking it stops the data source immediately.
* **OAuth 2.0:** an organisation admin creates a confidential OAuth client (redirect URI
  `https://script.google.com/macros/d/<SCRIPT_ID>/usercallback`). In the Apps Script project set the script
  properties `AUTH_TYPE=OAUTH2`, `OAUTH_CLIENT_ID` and `OAUTH_CLIENT_SECRET`. Each viewer then signs in to Dristik.

## Behaviour

* Date range is required and passed to Dristik (`end` is exclusive, so the connector adds one day).
* Rows are paged 10,000 at a time. Errors are shown in Looker Studio with the Dristik message.
* Rates, shares and positions use average aggregation in Looker Studio. For exact rates, keep the dataset's own
  grouping (date × engine, date × competitor) rather than re-aggregating.
* Refresh: Looker Studio's data freshness setting controls how often it asks again; Dristik caches identical
  requests for five minutes.
