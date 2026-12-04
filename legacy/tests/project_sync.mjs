// node tests/project_sync.mjs —— 前端「只提交改动」的差异计算
import assert from 'node:assert/strict';
import { deepEqual, diffPayload, toPayload } from '../frontend/src/data/projectSync.js';

const shot = (uid, extra = {}) => ({
  uid, prompt: `p-${uid}`, motion: 'zoom_in', duration: 5, filename: '', videoFilename: '', status: 'idle',
  videoStatus: 'idle', sceneZh: '', ...extra,
});
const state = (over = {}) => ({
  projectId: 'proj_1', title: '第1集', mode: 'video', dialogueMode: 'dialogue_zh', prefix: '35mm',
  negativePrompt: '', seed: 42, aspectValue: '768x1344', refImages: [{ id: 'r1', name: '老白' }],
  shots: [shot('a'), shot('b'), shot('c')], ...over,
});

// 没有改动
const base = toPayload(state());
assert.equal(diffPayload(base, toPayload(state())), null);
assert.equal(base.width, 768);

// 前端瞬态状态（排队 / 生成中）不会被当成改动提交
const transient = state();
transient.shots[1] = { ...transient.shots[1], videoStatus: 'queued', videoProgress: { pct: 10 } };
assert.equal(diffPayload(base, toPayload(transient)), null);

// 字段级改动
const edited = state({ title: '第1集·改' });
edited.shots[0] = { ...edited.shots[0], sceneZh: '老白抬头' };
assert.deepEqual(diffPayload(base, toPayload(edited)), {
  fields: { title: '第1集·改' },
  shots: { upsert: [{ uid: 'a', sceneZh: '老白抬头' }] },
});

// 新增到末尾 + 删除：不需要 order；中间插入才需要
const appended = state({ shots: [shot('a'), shot('c'), shot('d')] });
const d1 = diffPayload(base, toPayload(appended));
assert.deepEqual(d1.shots.delete, ['b']);
assert.equal(d1.shots.upsert.length, 1);
assert.equal(d1.shots.upsert[0].uid, 'd');
assert.equal(d1.shots.order, undefined);
const inserted = state({ shots: [shot('a'), shot('d'), shot('b'), shot('c')] });
assert.deepEqual(diffPayload(base, toPayload(inserted)).shots.order, ['a', 'd', 'b', 'c']);

// 清除混音：字段消失 → null
const withMix = toPayload(state({ shots: [shot('a', { sfxMix: { sfxName: '铃' } }), shot('b'), shot('c')] }));
assert.deepEqual(diffPayload(withMix, base).shots.upsert, [{ uid: 'a', sfxMix: null }]);

// 角色参考图是数组，按值比较
const refs = state({ refImages: [{ id: 'r1', name: '老白' }, { id: 'r2', name: '小粉' }] });
assert.deepEqual(Object.keys(diffPayload(base, toPayload(refs)).fields), ['ref_images']);

assert.ok(deepEqual({ a: [1, { b: null }] }, { a: [1, { b: undefined }] }));
assert.ok(!deepEqual([1, 2], [2, 1]));
console.log('project_sync ok');
