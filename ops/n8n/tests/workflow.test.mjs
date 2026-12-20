// Test the shipped graph and evaluate its expressions with synthetic input only.
// If n8n-workflow is installed, also exercise its own validator and evaluator.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createRequire } from 'node:module';
import test from 'node:test';
import { runInNewContext } from 'node:vm';

const workflow = JSON.parse(readFileSync(new URL('../workflows/forge-c-supervision.json', import.meta.url)));
const nodes = Object.fromEntries(workflow.nodes.map(n => [n.name, n]));
const destination = (name, index = 0) => workflow.connections[name].main[index][0].node;
const id = 'a'.repeat(24);
const sample = {incident_id: id, reason: 'factory_stalled', notify: true, log: 'private'};
const require = createRequire(import.meta.url);
let engine;
try { engine = require.resolve('n8n-workflow'); }
catch (error) { if (error.code !== 'MODULE_NOT_FOUND') throw error; }
const n8n = engine && require(engine);
if (n8n?.Expression.registerLegacyEvaluator) n8n.Expression.registerLegacyEvaluator(require('@n8n/tournament').Tournament);
const evaluator = n8n && new n8n.Expression();

function evaluate(expression, json) {
  const values = {$json: json, $: name => {
    assert.equal(name, 'Read assessment');
    return {first: () => ({json: sample})};
  }};
  if (evaluator) return evaluator.resolveSimpleParameterValue(expression, values);
  if (!expression.startsWith('=')) return expression;
  const code = expression.slice(1);
  const run = script => runInNewContext(script, values, {timeout: 100});
  if (code.startsWith('{{') && code.endsWith('}}')) return run(code.slice(2, -2));
  return code.replace(/{{(.*?)}}/g, (_, script) => run(script));
}

function routed(name, json) {
  return destination(name, evaluate(nodes[name].parameters.output, json));
}

test('inactive five-minute workflow has two triggers and two authenticated HTTP calls', () => {
  if (n8n) n8n.parseWorkflowStructure(workflow);
  assert.equal(workflow.active, false);
  assert.deepEqual(nodes['Every five minutes'].parameters.rule.interval, [{field:'minutes', minutesInterval:5}]);
  for (const name of ['Every five minutes','Check now']) assert.equal(destination(name), 'Read assessment');
  assert.equal(workflow.nodes.filter(n => n.type.endsWith('.httpRequest')).length, 2);
  for (const [name, method, path] of [['Read assessment','GET','assessment'], ['Request diagnosis','POST','diagnose']]) {
    const {parameters: p, onError} = nodes[name];
    assert.equal(p.url, 'http://forge-supervisor:8787/v1/' + path);
    assert.equal(p.method, method);
    assert.equal(p.authentication, 'genericCredentialType');
    assert.equal(p.genericAuthType, 'httpHeaderAuth');
    assert.equal(p.options.redirect.redirect.followRedirects, false);
    assert.equal(onError, 'continueErrorOutput');
    assert.equal(destination(name, 1), 'Gateway failure');
  }
  assert.equal(destination('Read assessment'), 'Route assessment');
  assert.equal(destination('Request diagnosis'), 'Check diagnosis');
  const body = evaluate(nodes['Request diagnosis'].parameters.jsonBody, sample);
  assert.deepEqual(JSON.parse(body), {incident_id: id});
});

test('healthy and suppressed events remain local, malformed data never requests diagnosis', () => {
  const route = values => routed('Route assessment', values);
  assert.equal(route({decision:'healthy', notify:false}), 'No notification');
  assert.equal(route({...sample, decision:'alert', notify:false}), 'No notification');
  assert.equal(route({...sample, decision:'alert'}), 'Incident summary');
  assert.equal(route({...sample, decision:'diagnose'}), 'Request diagnosis');
  for (const override of [{incident_id:'bad'}, {reason:'a\nprivate'}, {notify:'false'}, {decision:'other'}]) {
    assert.equal(route({...sample, decision:'diagnose', ...override}), 'Gateway failure');
  }
});

test('diagnosis status, correlation and cooldown are checked before notifying', () => {
  const route = values => routed('Check diagnosis', {...sample, ...values});
  for (const status of ['advisory','unavailable','budget_exhausted','disabled','stale']) {
    assert.equal(route({status}), 'Incident summary');
  }
  assert.equal(route({status:'duplicate', notify:false}), 'No notification');
  assert.equal(route({status:'advisory', incident_id:'b'.repeat(24)}), 'Gateway failure');
  assert.equal(route({status:'unrecognized'}), 'Gateway failure');
});

test('SMTP receives metadata or a fixed failure message, never logs or raw gateway errors', () => {
  const email = nodes['Notify operator'].parameters;
  assert.equal(email.emailFormat, 'text');
  assert.ok(email.toEmail.endsWith('@example.invalid'));
  for (const name of ['Incident summary', 'Gateway failure']) {
    const params = nodes[name].parameters;
    assert.equal(destination(name), 'Notify operator');
    assert.equal(params.includeOtherFields, false);
    const message = evaluate(params.assignments.assignments[0].value, sample);
    const text = evaluate(email.text, {message});
    assert.ok(text && !text.includes('private'));
    assert.equal(text.includes(id), name === 'Incident summary');
  }
});

test('Lisbon digest sends only valid numeric totals or a fixed failure message', () => {
  const digest = JSON.parse(readFileSync(new URL('../workflows/forge-c-digest.json', import.meta.url)));
  if (n8n) n8n.parseWorkflowStructure(digest);
  const items = Object.fromEntries(digest.nodes.map(n => [n.name, n.parameters]));
  assert.equal(digest.active, false);
  assert.equal(digest.settings.timezone, 'Europe/Lisbon');
  assert.deepEqual(items['Lisbon 08:00'].rule.interval, [{field:'days', daysInterval:1, triggerAtHour:8, triggerAtMinute:0}]);
  assert.equal(items['Read summary'].url, 'http://forge-supervisor:8787/v1/summary');
  assert.equal(items['Read summary'].genericAuthType, 'httpHeaderAuth');
  assert.equal(digest.connections['Read summary'].main[1][0].node, 'Summary unavailable');
  const data = {assessments_24h:201, healthy_24h:192, alerts_24h:9, attempts_24h:3,
    advisories_24h:2, unavailable_24h:1, budget_24h:0, attempts_7d:25, incidents_7d:37, log:'private'};
  function preview(json) {
    const index = evaluate(items['Validate totals'].output, json);
    const node = digest.connections['Validate totals'].main[index][0].node;
    const message = evaluate(items[node].assignments.assignments[0].value, json);
    return evaluate(items['Send digest'].text, {message});
  }
  assert.match(preview(data), /Assessments: 201/);
  assert.match(preview(data), /Incidents: 37/);
  assert.doesNotMatch(preview(data), /private/);
  for (const invalid of [{}, {...data, attempts_7d:'private'}, {...data, budget_24h:-1}]) {
    assert.match(preview(invalid), /summary unavailable/);
  }
});

test('only a recognized advisory check is shown in the operator email', () => {
  const expr = nodes['Incident summary'].parameters.assignments.assignments[0].value;
  const message = (status, next_check) => evaluate(expr, {...sample, status, next_check});
  assert.match(message('advisory', 'queue_age'), /Next check: queue_age/);
  assert.match(message('advisory', 'private'), /Next check: operator_review/);
  assert.match(message('unavailable', 'queue_age'), /Next check: operator_review/);
  assert.doesNotMatch(message('private', 'private'), /private/);
});

test('email retries stay bounded without repeating inference', () => {
  for (const file of ['forge-c-supervision', 'forge-c-digest']) {
    const doc = JSON.parse(readFileSync(new URL('../workflows/' + file + '.json', import.meta.url)));
    const email = doc.nodes.find(n => n.type.endsWith('.emailSend'));
    assert.equal(email.retryOnFail, true);
    assert.equal(email.maxTries, 3);
    assert.equal(email.waitBetweenTries, 3000);
    assert.ok(doc.nodes.filter(n => n.type.endsWith('.httpRequest')).every(n => !n.retryOnFail));
  }
});
