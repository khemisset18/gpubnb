import assert from 'node:assert/strict';
import test from 'node:test';
import type { FastifyReply, FastifyRequest } from 'fastify';
import { assertTrustedOrigin } from '../src/security.js';

const API = 'gpubnb.onrender.com';
const LINK = '/workspace-gateway/cmy7qiqk8003cig1ozfyjptsv/gpubnb-direct';

function allowed(change: { method?: string; url?: string; origin?: string; site?: string } = {}): boolean {
  const headers = { host: API, origin: change.origin ?? `https://${API}`, 'sec-fetch-site': change.site ?? 'same-origin' };
  const request = { method: change.method ?? 'POST', url: change.url ?? LINK, headers } as unknown as FastifyRequest;
  let status = 200;
  const reply = { code(value: number) { status = value; return this; }, send() { return this; } } as unknown as FastifyReply;
  const result = assertTrustedOrigin(request, reply, 'gpubnb.netlify.app');
  assert.equal(status, result ? 200 : 403);
  return result;
}

test('the page of a rented space may ask for its direct link', () => {
  assert.equal(allowed(), true);
});

test('the page of a rented space may write nowhere else', () => {
  for (const url of ['/auth/logout', '/workspace-gateway/abc/other', `${LINK}/x`, `${LINK}?a=1`, '/workspace-gateway/a/b/gpubnb-direct',
    '/workspace-gateway/../auth/gpubnb-direct', '/workspace-gateway/%2e%2e/gpubnb-direct']) assert.equal(allowed({ url }), false, url);
  for (const method of ['PUT', 'PATCH', 'DELETE']) assert.equal(allowed({ method }), false, method);
});

test('another site cannot ask for the direct link', () => {
  for (const origin of ['https://evil.example', `http://${API}`, `https://${API}.evil.example`, 'null']) assert.equal(allowed({ origin }), false, origin);
  for (const site of ['cross-site', 'same-site', '']) assert.equal(allowed({ site }), false, site);
});

test('the site itself keeps its access', () => {
  assert.equal(allowed({ url: '/auth/logout', origin: 'https://gpubnb.netlify.app', site: 'cross-site' }), true);
});
