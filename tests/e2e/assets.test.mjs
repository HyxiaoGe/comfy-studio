// 剧组资产库：上传定妆照 + 原声新建演员、编辑后保存、上传音效、删除
import { test } from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import { BASE, api, launch, waitFor } from './helpers.mjs';

// 1x1 PNG 与 0.2 秒静音 WAV
const PNG = Buffer.from(
  'iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==', 'base64');
// 6 秒 220Hz 正弦波（太短或全静音的音频会被原声提取拒绝）
function wav(sec = 6, rate = 16000) {
  const n = Math.floor(sec * rate);
  const b = Buffer.alloc(44 + n * 2);
  for (let i = 0; i < n; i++) b.writeInt16LE(Math.round(8000 * Math.sin((2 * Math.PI * 220 * i) / rate)), 44 + i * 2);
  b.write('RIFF', 0); b.writeUInt32LE(36 + n * 2, 4); b.write('WAVE', 8); b.write('fmt ', 12);
  b.writeUInt32LE(16, 16); b.writeUInt16LE(1, 20); b.writeUInt16LE(1, 22); b.writeUInt32LE(rate, 24);
  b.writeUInt32LE(rate * 2, 28); b.writeUInt16LE(2, 32); b.writeUInt16LE(16, 34); b.write('data', 36);
  b.writeUInt32LE(n * 2, 40);
  return b;
}
const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'cs_e2e_assets_'));
const pngPath = path.join(tmp, 'face.png');
const wavPath = path.join(tmp, 'voice.wav');
fs.writeFileSync(pngPath, PNG);
fs.writeFileSync(wavPath, wav());

async function openLibrary(page) {
  await page.goto(`${BASE}/`);
  await page.getByTitle('剧组资产库：演员库 & 音效库').click();
}

test('上传定妆照和原声新建演员，再改名保存', async () => {
  const before = (await api('GET', '/api/actors')).actors.length;
  const { browser, page, errors } = await launch();
  try {
    await openLibrary(page);
    await page.getByRole('button', { name: /新建演员/ }).click();
    await page.getByRole('tab', { name: /上传图片 \+ 音频/ }).click();
    await page.locator('input[type="file"][accept=".png,.jpg,.jpeg,.webp"]').setInputFiles(pngPath);
    await page.locator('input[type="file"][accept^=".wav"]').setInputFiles(wavPath);
    await page.getByPlaceholder(/角色名字/).fill('E2E 演员');
    await page.getByPlaceholder(/人设与口癖备注/).fill('冷静');
    // 等原声上传与提取完成（试听按钮出现）再保存
    await page.getByRole('button', { name: /试听/ }).first().waitFor({ timeout: 20000 });
    await page.getByRole('button', { name: /保存入库/ }).click();
    const actor = await waitFor(async () => {
      const list = (await api('GET', '/api/actors')).actors;
      return list.length === before + 1 && list.find((a) => a.name === 'E2E 演员');
    }, { message: '演员没有保存到服务端' });
    assert.ok(actor.imageUrl, '定妆照没有保存');
    assert.ok(actor.hasVoice || actor.audioUrl, '原声没有保存');

    // 回到列表后点开这个演员，改名保存
    await page.getByText('E2E 演员').first().click();
    await page.getByPlaceholder(/角色名字/).fill('E2E 演员·改');
    await page.getByRole('button', { name: /保存入库/ }).click();
    await waitFor(async () => (await api('GET', '/api/actors')).actors.some((a) => a.name === 'E2E 演员·改'),
      { message: '改名没有保存' });
    assert.equal((await api('GET', '/api/actors')).actors.length, before + 1, '编辑不应新建一条演员');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('上传音效并删除', async () => {
  const before = (await api('GET', '/api/sfx')).sfx.length;
  const { browser, page, errors } = await launch();
  try {
    await openLibrary(page);
    await page.getByRole('button', { name: /^音效库/ }).click();
    await page.getByPlaceholder(/新音效名称/).fill('E2E 拍桌');
    await page.locator('input[type="file"][accept*=".wav"]').first().setInputFiles(wavPath);
    await waitFor(async () => (await api('GET', '/api/sfx')).sfx.some((x) => x.name === 'E2E 拍桌'),
      { message: '音效没有保存' });
    page.once('dialog', (d) => d.accept());
    // 名字所在的那一行里的删除按钮
    const row = page.getByText('E2E 拍桌', { exact: true }).locator('xpath=ancestor::div[.//button[@title="删除"]][1]');
    await row.getByTitle('删除').click();
    await waitFor(async () => (await api('GET', '/api/sfx')).sfx.length === before, { message: '音效没有删除' });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
