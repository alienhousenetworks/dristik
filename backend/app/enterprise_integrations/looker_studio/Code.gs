/**
 * Dristik — Looker Studio Community Connector.
 *
 * Reads Dristik BI datasets (schema v1) from __DRISTIK_API_BASE__/bi-feeds/v1.
 * Authentication: a Dristik API key with the bi:read scope (default), or OAuth 2.0 when the script properties
 * AUTH_TYPE=OAUTH2, OAUTH_CLIENT_ID and OAUTH_CLIENT_SECRET are set (a confidential client created by an
 * organisation admin in Dristik → Integrations Center → BI Integrations).
 */
var cc = DataStudioApp.createCommunityConnector();
var API_BASE = '__DRISTIK_API_BASE__';
var FEED = API_BASE + '/bi-feeds/v1';
var PAGE_SIZE = 10000;

function authType_() {
  return PropertiesService.getScriptProperties().getProperty('AUTH_TYPE') === 'OAUTH2' ? 'OAUTH2' : 'KEY';
}

// ---------------------------------------------------------------------------- authentication
function getAuthType() {
  var t = authType_() === 'OAUTH2' ? cc.AuthType.OAUTH2 : cc.AuthType.KEY;
  return cc.newAuthTypeResponse().setAuthType(t).setHelpUrl(API_BASE.replace(/\/api\/v1$/, '') + '/integrations/center?view=bi').build();
}

function oauthService_() {
  var p = PropertiesService.getScriptProperties();
  return OAuth2.createService('dristik')
    .setAuthorizationBaseUrl(API_BASE + '/oauth2/authorize')
    .setTokenUrl(API_BASE + '/oauth2/token')
    .setClientId(p.getProperty('OAUTH_CLIENT_ID'))
    .setClientSecret(p.getProperty('OAUTH_CLIENT_SECRET'))
    .setScope('bi:read')
    .setPropertyStore(PropertiesService.getUserProperties())
    .setCallbackFunction('authCallback');
}

function authCallback(request) {
  var ok = oauthService_().handleCallback(request);
  return HtmlService.createHtmlOutput(ok ? 'Connected to Dristik. You can close this tab.' : 'Dristik sign-in was denied.');
}

function get3PAuthorizationUrls() {
  return oauthService_().getAuthorizationUrl();
}

function token_() {
  if (authType_() === 'OAUTH2') {
    return oauthService_().getAccessToken();
  }
  return PropertiesService.getUserProperties().getProperty('dristik.key');
}

function isAuthValid() {
  if (authType_() === 'OAUTH2') {
    return oauthService_().hasAccess();
  }
  var key = PropertiesService.getUserProperties().getProperty('dristik.key');
  return !!key && validateKey_(key);
}

function validateKey_(key) {
  var res = UrlFetchApp.fetch(FEED + '/whoami', {headers: {Authorization: 'Bearer ' + key}, muteHttpExceptions: true});
  return res.getResponseCode() === 200;
}

function setCredentials(request) {
  var key = request.key;
  if (!key || !validateKey_(key)) {
    return {errorCode: 'INVALID_CREDENTIALS'};
  }
  PropertiesService.getUserProperties().setProperty('dristik.key', key);
  return {errorCode: 'NONE'};
}

function resetAuth() {
  if (authType_() === 'OAUTH2') {
    oauthService_().reset();
  }
  PropertiesService.getUserProperties().deleteProperty('dristik.key');
}

function isAdminUser() {
  return false;
}

// ---------------------------------------------------------------------------- HTTP
function fail_(text, debug) {
  cc.newUserError().setText(text).setDebugText(debug || text).throwException();
}

function get_(url) {
  var res = UrlFetchApp.fetch(url, {headers: {Authorization: 'Bearer ' + token_(), Accept: 'application/json'}, muteHttpExceptions: true});
  var code = res.getResponseCode();
  var body = {};
  try {
    body = JSON.parse(res.getContentText());
  } catch (e) {
    fail_('Dristik returned an unexpected response (' + code + ').', res.getContentText().slice(0, 500));
  }
  if (code === 401) {
    fail_('Dristik rejected the credentials (expired or revoked). Re-authorise the data source.', JSON.stringify(body));
  }
  if (code === 403) {
    fail_('Your Dristik role or credential cannot read this dataset: ' + ((body.error || {}).message || ''), JSON.stringify(body));
  }
  if (code === 429) {
    fail_('Dristik usage limit reached: ' + ((body.error || {}).message || 'try again later') + '.', JSON.stringify(body));
  }
  if (code >= 400) {
    fail_('Dristik error: ' + ((body.error || {}).message || code), JSON.stringify(body));
  }
  return body;
}

// ---------------------------------------------------------------------------- configuration and schema
function getConfig(request) {
  var config = cc.getConfig();
  config.newInfo().setId('info').setText('Choose a Dristik project and dataset. Data respects your Dristik role and the credential\'s project access.');
  var projects = get_(FEED + '/projects').projects || [];
  var p = config.newSelectSingle().setId('project_id').setName('Project').setAllowOverride(true);
  projects.forEach(function (x) {
    p.addOption(config.newOptionBuilder().setLabel(x.name + ' (' + x.domain + ')').setValue(x.project_id));
  });
  var datasets = get_(FEED + '/datasets').datasets || [];
  var d = config.newSelectSingle().setId('dataset').setName('Dataset').setAllowOverride(true);
  datasets.forEach(function (x) {
    if (x.allowed) {
      d.addOption(config.newOptionBuilder().setLabel(x.label).setValue(x.key));
    }
  });
  config.setDateRangeRequired(true);
  return config.build();
}

function fields_(dataset) {
  var types = cc.FieldType;
  var agg = cc.AggregationType;
  var fields = cc.getFields();
  var schema = get_(FEED + '/datasets/' + encodeURIComponent(dataset) + '/schema');
  schema.columns.forEach(function (c) {
    var f = c.kind === 'metric' ? fields.newMetric() : fields.newDimension();
    f.setId(c.name).setName(c.label).setDescription(c.description || '');
    if (c.type === 'DATE') {
      f.setType(types.YEAR_MONTH_DAY);
    } else if (c.type === 'DATETIME') {
      f.setType(types.YEAR_MONTH_DAY_SECOND);
    } else if (c.type === 'BOOLEAN') {
      f.setType(types.BOOLEAN);
    } else if (c.kind === 'metric') {
      f.setType(c.unit === '%' ? types.PERCENT : types.NUMBER);
      // counts add up; rates, shares and positions are averaged across rows (exact rates need the source grouping)
      var additive = c.unit !== '%' && !/position|rank/.test(c.name);
      f.setAggregation(additive ? agg.SUM : agg.AVG);
    } else {
      f.setType(types.TEXT);
    }
  });
  fields.setDefaultDimension(schema.date_column);
  return {fields: fields, schema: schema};
}

function getSchema(request) {
  return {schema: fields_(request.configParams.dataset).fields.build()};
}

// ---------------------------------------------------------------------------- data
function nextDay_(ymd) {
  var d = new Date(ymd + 'T00:00:00Z');
  d.setUTCDate(d.getUTCDate() + 1);
  return d.toISOString().slice(0, 10);
}

function format_(col, v) {
  if (v === null || v === undefined) {
    return null;
  }
  if (col.type === 'DATE') {
    return String(v).slice(0, 10).replace(/-/g, '');
  }
  if (col.type === 'DATETIME') {
    return String(v).replace(/[-T:]/g, '').slice(0, 14);
  }
  if (col.kind === 'metric' && col.unit === '%') {
    return Number(v) / 100;
  }
  return v;
}

function getData(request) {
  var cfg = request.configParams;
  var built = fields_(cfg.dataset);
  var requested = built.fields.forIds(request.fields.map(function (f) { return f.name; }));
  var byName = {};
  built.schema.columns.forEach(function (c) { byName[c.name] = c; });
  var names = request.fields.map(function (f) { return f.name; });
  var base = FEED + '/projects/' + encodeURIComponent(cfg.project_id) + '/datasets/' + encodeURIComponent(cfg.dataset) + '/rows' +
    '?start=' + request.dateRange.startDate + '&end=' + nextDay_(request.dateRange.endDate) +
    '&fields=' + encodeURIComponent(names.join(',')) + '&page_size=' + PAGE_SIZE;
  var rows = [];
  var token = null;
  for (var i = 0; i < 100; i++) {
    var page = get_(base + (token ? '&page_token=' + encodeURIComponent(token) : ''));
    (page.rows || []).forEach(function (r) {
      rows.push({values: names.map(function (n) { return format_(byName[n], r[n]); })});
    });
    token = page.next_page_token;
    if (!token) {
      break;
    }
  }
  return {schema: requested.build(), rows: rows};
}
