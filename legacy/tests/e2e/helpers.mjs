// E2E 公共工具：浏览器启动、后端 API 调用。
import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const { chromium } = require('playwright');

export const BASE = process.env.E2E_BASE;
if (!BASE) throw new Error('请通过 tests/e2e/run.py 运行（需要 E2E_BASE）');

export async function api(method, path, body) {
  const r = await fetch(BASE + path, {
    method,
    headers: body ? { 'Content-Type': 'application/json' } : {},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await r.json();
  if (!r.ok) throw new Error(`${method} ${path} → ${r.status} ${JSON.stringify(data)}`);
  return data;
}

export async function createProject(over = {}) {
  const data = await api('POST', '/api/projects', { title: 'E2E 项目', mode: 'video', ...over });
  return data.project;
}

export async function launch() {
  const channel = process.env.E2E_BROWSER === 'chromium' ? undefined : 'chrome';
  const browser = await chromium.launch({ channel, headless: process.env.E2E_HEADED !== '1' });
  const context = await browser.newContext({ viewport: { width: 1440, height: 900 } });
  const page = await context.newPage();
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  return { browser, context, page, errors };
}

export async function waitFor(fn, { timeout = 30000, interval = 200, message = '条件未满足' } = {}) {
  const deadline = Date.now() + timeout;
  let last;
  while (Date.now() < deadline) {
    last = await fn();
    if (last) return last;
    await new Promise((r) => setTimeout(r, interval));
  }
  throw new Error(`${message}（${timeout}ms 超时）`);
}
