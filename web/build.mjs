import { copyFile, mkdir, readFile, writeFile } from 'node:fs/promises';
import { isIP } from 'node:net';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';

const root = dirname(fileURLToPath(import.meta.url));
const marker = '__BACKEND_URL__';

export function validateBackendUrl(value) {
  if (!value) throw new Error('BACKEND_URL is required. Set the actual public HTTPS Render backend URL in Vercel.');
  if (value !== value.trim() || /[\s\\?#]/u.test(value) || !value.startsWith('https://')) {
    throw new Error('BACKEND_URL must be an HTTPS URL without whitespace, backslashes, query, or fragment.');
  }
  let url;
  try { url = new URL(value); } catch { throw new Error('BACKEND_URL is not a valid URL.'); }
  const hostname = url.hostname.toLowerCase();
  const labels = hostname.split('.');
  const privateSuffix = /(^|\.)(localhost|local|internal|intranet|lan|home|home\.arpa|test|invalid|example|onion|arpa)$/u;
  if (url.protocol !== 'https:' || url.username || url.password || url.port ||
      value.slice('https://'.length).split('/')[0].includes('@') ||
      isIP(hostname) || hostname.includes(':') || hostname.length > 253 || labels.length < 2 ||
      labels.some((label) => !/^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/u.test(label)) ||
      !/^[a-z]{2,63}$/u.test(labels.at(-1)) || privateSuffix.test(hostname)) {
    throw new Error('BACKEND_URL must use a public DNS hostname, standard HTTPS port, and no credentials. IP addresses and private hostnames are not allowed.');
  }
  return url.href;
}

const escapeAttribute = (value) => value.replaceAll('&', '&amp;').replaceAll('"', '&quot;')
  .replaceAll("'", '&#39;').replaceAll('<', '&lt;').replaceAll('>', '&gt;');

export async function build({ backendUrl = process.env.BACKEND_URL, outDir = join(root, 'dist') } = {}) {
  const validated = validateBackendUrl(backendUrl);
  const template = await readFile(join(root, 'index.html'), 'utf8');
  if (!template.includes(marker)) throw new Error('Backend URL marker missing from index.html.');
  const html = template.replaceAll(marker, escapeAttribute(validated));
  await mkdir(outDir, { recursive: true });
  await Promise.all([
    writeFile(join(outDir, 'index.html'), html, 'utf8'),
    copyFile(join(root, 'styles.css'), join(outDir, 'styles.css')),
    copyFile(join(root, 'poster.svg'), join(outDir, 'poster.svg')),
  ]);
  return outDir;
}

if (process.argv[1] && import.meta.url === pathToFileURL(resolve(process.argv[1])).href) {
  try {
    await build();
    console.log('Built static site in web/dist. BACKEND_URL validated; no network requests made.');
  } catch (error) {
    console.error(`Build failed: ${error.message}`);
    process.exitCode = 1;
  }
}
