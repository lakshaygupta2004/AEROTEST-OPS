import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile, readdir, rm } from 'node:fs/promises';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';
import { build, validateBackendUrl } from './build.mjs';

const root = dirname(fileURLToPath(import.meta.url));
// Documentation-only hostname: validation never contacts this URL.
const testBackend = 'https://example.com/aerotest-build-verification-only';

test('accepts public HTTPS syntax and preserves a backend path', () => {
  assert.equal(validateBackendUrl(testBackend), testBackend);
  assert.equal(validateBackendUrl('https://EXAMPLE.COM:443/'), 'https://example.com/');
});

test('rejects absent, malformed, credential-bearing, non-HTTPS, and private destinations', () => {
  const rejected = [undefined, '', ' https://example.com', 'https://example.com ',
    'http://example.com', '//example.com', 'https:/example.com', 'javascript:alert(1)',
    'https://user:password@example.com', 'https://user@example.com', 'https://@example.com',
    'https://example.com?token=x', 'https://example.com?', 'https://example.com#section', 'https://example.com#',
    'https://example.com:8443', 'https://example.com\\@localhost', 'https://exa mple.com',
    'https://localhost', 'https://backend.localhost', 'https://backend', 'https://backend.local',
    'https://backend.internal', 'https://backend.lan', 'https://backend.home.arpa',
    'https://backend.test', 'https://backend.invalid', 'https://backend.example',
    'https://127.0.0.1', 'https://127.1', 'https://2130706433', 'https://0x7f000001',
    'https://10.0.0.1', 'https://172.16.0.1', 'https://192.168.1.1', 'https://169.254.169.254',
    'https://[::1]', 'https://[fd00::1]', 'https://[::ffff:127.0.0.1]', 'https://8.8.8.8',
    'https://-bad.example.com', 'https://bad_.example.com', 'https://example.com.',
  ];
  for (const value of rejected) assert.throws(() => validateBackendUrl(value), undefined, String(value));
});

test('build injects direct backend links and emits only relative, existing local assets', async () => {
  const outDir = join(root, '.verification-dist');
  try {
    await build({ backendUrl: testBackend, outDir });
    assert.deepEqual((await readdir(outDir)).sort(), ['index.html', 'poster.svg', 'styles.css']);
    const html = await readFile(join(outDir, 'index.html'), 'utf8');
    assert.ok(!html.includes('__BACKEND_URL__'));
    assert.equal(html.split(`href="${testBackend}"`).length - 1, 2);
    assert.ok(!/<script\b|<iframe\b|href="#"/iu.test(html));
    const ids = new Set([...html.matchAll(/\bid="([^"]+)"/gu)].map((match) => match[1]));
    for (const [, target] of html.matchAll(/\b(?:href|src)="([^"]+)"/gu)) {
      if (target.startsWith('#')) assert.ok(ids.has(target.slice(1)), `Missing anchor: ${target}`);
      else if (target.startsWith('https://')) {
        assert.ok([testBackend, 'https://github.com/lakshaygupta2004/AEROTEST-OPS'].includes(target));
      } else {
        assert.ok(target.startsWith('./'), `Non-relative asset: ${target}`);
        await readFile(join(outDir, target.slice(2)));
      }
    }
    assert.match(html, /<html lang="en">/u);
    assert.match(html, /<img[^>]+alt="[^"]+"/u);
    assert.equal((html.match(/<h1\b/gu) || []).length, 1);
    assert.match(html, /KEY7 fare-selection retention remains unverified/u);
    const svgBytes = await readFile(join(outDir, 'poster.svg'));
    assert.deepEqual(svgBytes, await readFile(join(root, 'poster.svg')), 'Build must preserve the SVG bytes exactly');
    const svg = new TextDecoder('utf-8', { fatal: true }).decode(svgBytes);
    assert.ok(!svg.includes('\u0000'), 'SVG must not contain NUL bytes');
    assert.match(svg, /^<svg\s+xmlns="http:\/\/www\.w3\.org\/2000\/svg"/u);
    assert.match(svg, /<\/svg>\s*$/u);
    assert.match(svg, /width="1200" height="630" viewBox="0 0 1200 630"/u);
    assert.ok(!/<script\b|<image\b|<foreignObject\b|(?:xlink:)?href=/iu.test(svg));
    await build({ backendUrl: 'https://example.com/a"b&c', outDir });
    const escaped = await readFile(join(outDir, 'index.html'), 'utf8');
    assert.ok(escaped.includes('href="https://example.com/a%22b&amp;c"'));
  } finally {
    await rm(outDir, { recursive: true, force: true });
  }
});
