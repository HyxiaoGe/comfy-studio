// 批量出视频：一镜失败不影响其他镜，「一键补全缺视频」只重跑失败的那一镜；导演 Agent 改戏后页面同步
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { BASE, api, createProject, launch, waitFor } from './helpers.mjs';

test('批量视频里一镜失败，其余照常出片；补全后三镜都有视频', async () => {
  const shots = [1, 2, 3].map((i) => ({
    uid: `shot_${i}`,
    prompt: i === 2 ? 'Wide shot E2E_FAIL_ONCE' : `Wide shot ${i}`,
    sceneZh: `第${i}镜`,
    duration: 5,
    motion: 'zoom_in',
  }));
  const proj = await createProject({ title: '批量出片', dialogue_mode: 'narration', shots });
  const { browser, page, errors } = await launch();
  try {
    await page.goto(`${BASE}/projects/${proj.id}/step/2`);
    await page.getByRole('button', { name: /批量生成动态视频/ }).click();
    await page.getByText(/完成 2\/3，1 镜失败/).first().waitFor({ timeout: 60000 });
    await page.getByText(/CUDA out of memory/).first().waitFor();
    let cur = (await api('GET', `/api/projects/${proj.id}`)).project;
    assert.deepEqual(cur.shots.map((s) => Boolean(s.videoFilename)), [true, false, true]);
    assert.equal(cur.shots[1].videoStatus, 'error');
    const firstVideos = cur.shots.map((s) => s.videoFilename);

    await page.getByRole('button', { name: /一键补全缺视频 \(1 镜\)/ }).click();
    cur = await waitFor(async () => {
      const p = (await api('GET', `/api/projects/${proj.id}`)).project;
      return p.shots.every((s) => s.videoFilename) && p;
    }, { timeout: 60000, message: '补全后仍有镜头没有视频' });
    // 已有视频的两镜没有被重跑
    assert.equal(cur.shots[0].videoFilename, firstVideos[0]);
    assert.equal(cur.shots[2].videoFilename, firstVideos[2]);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});

test('在导演助手里改戏，左侧分镜同步更新', async () => {
  const proj = await createProject({
    title: 'Agent 改戏',
    shots: [{ uid: 'shot_1', prompt: 'p', sceneZh: '原来的画面', duration: 5, motion: 'zoom_in' }],
  });
  const { browser, page, errors } = await launch();
  try {
    await page.goto(`${BASE}/projects/${proj.id}/step/1`);
    const box = page.getByPlaceholder(/说说你的审片意见/);
    await box.waitFor();
    await box.fill('台词没说完，加到6秒');
    await box.press('Enter');
    await page.getByText('好的，已按你的意见处理完毕。').first().waitFor({ timeout: 30000 });
    await waitFor(async () => (await page.getByPlaceholder(/用大白话写这一镜/).first().inputValue()) === '老白拍了一下桌子',
      { message: '左侧分镜没有刷新成 Agent 改后的画面' });
    const p = (await api('GET', `/api/projects/${proj.id}`)).project;
    assert.equal(p.shots[0].duration, 6);
    assert.deepEqual(errors, []);
  } finally {
    await browser.close();
  }
});
