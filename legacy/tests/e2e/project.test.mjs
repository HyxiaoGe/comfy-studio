// 项目编辑：自动保存（只提交差异）、加镜 / 下移 / 删镜、刷新后保留、并发写入不被覆盖、步骤切换
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BASE, api, createProject, launch, waitFor } from './helpers.mjs';

const SCENE_PLACEHOLDER = /用大白话写这一镜/;
const shot = (uid, sceneZh) => ({ uid, prompt: `prompt ${uid}`, sceneZh, duration: 5, motion: 'zoom_in' });

test('编辑分镜后自动保存，刷新页面后仍在', async () => {
  const proj = await createProject({ title: '编辑测试', shots: [shot('shot_1', '第一镜'), shot('shot_2', '第二镜')] });
  const { browser, page, errors } = await launch();
  try {
    const patches = [];
    page.on('request', (r) => {
      if (r.method() === 'PATCH') patches.push(JSON.parse(r.postData() || '{}'));
    });
    await page.goto(`${BASE}/projects/${proj.id}/step/1`);
    const scene = page.getByPlaceholder(SCENE_PLACEHOLDER).first();
    await scene.waitFor();
    assert.equal(await scene.inputValue(), '第一镜');
    await scene.fill('午后四合院，老白抬头');
    await waitFor(async () => {
      const p = (await api('GET', `/api/projects/${proj.id}`)).project;
      return p.shots[0].sceneZh === '午后四合院，老白抬头';
    }, { message: '自动保存没有写入服务端' });
    // 只提交了改动的那一镜的那个字段（以及编辑带出的 promptDirty）
    const touched = patches.flatMap((b) => (b.shots?.upsert || []).map((u) => u.uid));
    assert.deepEqual([...new Set(touched)], ['shot_1']);
    await page.reload();
    await page.getByPlaceholder(SCENE_PLACEHOLDER).first().waitFor();
    assert.equal(await page.getByPlaceholder(SCENE_PLACEHOLDER).first().inputValue(), '午后四合院，老白抬头');
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('加镜、下移、删镜都会保存，并保持顺序', async () => {
  const proj = await createProject({ title: '镜头顺序', shots: [shot('shot_1', 'A'), shot('shot_2', 'B')] });
  const { browser, page, errors } = await launch();
  const uids = async () => (await api('GET', `/api/projects/${proj.id}`)).project.shots.map((s) => s.sceneZh);
  try {
    await page.goto(`${BASE}/projects/${proj.id}/step/1`);
    await page.getByPlaceholder(SCENE_PLACEHOLDER).first().waitFor();
    await page.getByTitle('下移').first().click();
    await waitFor(async () => (await uids()).join() === 'B,A', { message: '下移没有保存' });
    // 第一步一次只显示当前选中的一镜，删除的就是它
    const shown = await page.getByPlaceholder(SCENE_PLACEHOLDER).first().inputValue();
    const remaining = shown === 'A' ? 'B' : 'A';
    await page.getByTitle('删除此镜').first().click();
    await waitFor(async () => (await uids()).join() === remaining, { message: '删除没有保存' });
    await page.getByRole('button', { name: /新增镜/ }).first().click();
    await waitFor(async () => (await uids()).length === 2, { message: '加镜没有保存' });
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('浏览器拿着旧数据保存时，不会冲掉服务端刚写入的视频', async () => {
  const proj = await createProject({ title: '并发', shots: [shot('shot_1', '一'), shot('shot_2', '二')] });
  const { browser, page } = await launch();
  try {
    await page.goto(`${BASE}/projects/${proj.id}/step/1`);
    const scene = page.getByPlaceholder(SCENE_PLACEHOLDER).first();
    await scene.waitFor();
    await api('PATCH', `/api/projects/${proj.id}`, {
      shots: { upsert: [{ uid: 'shot_2', videoFilename: 'server_written.mp4', videoStatus: 'ready' }] },
    });
    await scene.fill('一（浏览器改）');
    const p = await waitFor(async () => {
      const cur = (await api('GET', `/api/projects/${proj.id}`)).project;
      return cur.shots[0].sceneZh === '一（浏览器改）' && cur;
    });
    assert.equal(p.shots[1].videoFilename, 'server_written.mp4');
  } finally {
    await browser.close();
  }
});

test('三个步骤之间切换，地址与页面同步，无前端报错', async () => {
  const proj = await createProject({ title: '步骤', shots: [shot('shot_1', '一')] });
  const { browser, page, errors } = await launch();
  try {
    await page.goto(`${BASE}/projects/${proj.id}/step/1`);
    const nav = page.getByRole('navigation', { name: '创作步骤' });
    await nav.waitFor();
    for (const [step, name] of [[2, /配音与视频/], [3, /剪辑与成片/], [1, /创意与剧本/]]) {
      await nav.getByRole('button', { name }).click();
      await page.waitForURL(new RegExp(`/projects/${proj.id}/step/${step}$`));
    }
    await page.getByRole('button', { name: /返回首页/ }).click();
    await page.waitForURL(`${BASE}/`);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('首页新建空白项目，进入第一步并已保存到服务端', async () => {
  const before = (await api('GET', '/api/projects')).projects.length;
  const { browser, page, errors } = await launch();
  try {
    await page.goto(`${BASE}/`);
    await page.getByRole('button', { name: /手动新建空白项目/ }).click();
    await page.waitForURL(/\/projects\/[^/]+\/step\/1$/);
    const pid = decodeURIComponent(page.url().split('/projects/')[1].split('/')[0]);
    await waitFor(async () => (await api('GET', '/api/projects')).projects.length === before + 1);
    assert.ok((await api('GET', `/api/projects/${pid}`)).project);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
