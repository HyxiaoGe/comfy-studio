// node tests/dialogue_roundtrip.mjs —— 结构化对白编辑器的解析 / 序列化往返测试
import assert from 'node:assert/strict';
import {
  detectShotActors,
  estimateLoad,
  parseDialogue,
  recommendDuration,
  serializeDialogue,
} from '../frontend/src/data/dialogue.js';

const refs = [{ name: '老白' }, { name: '小粉' }, { name: '图库' }, { name: '叮叮叔' }];

const cases = [
  '[Character 3] -> [Character 4]: What is it Tio?',
  '[Character 1]: Jesse, look at the batter! | [Character 2] -> [Character 1]: Yo, Mr. White!',
  '[Character 2]: 你看这面糊的摊法！',
  'Just ambient line without speaker',
];
for (const c of cases) {
  const turns = parseDialogue(c, refs);
  assert.equal(serializeDialogue(turns), c, `roundtrip failed: ${c}`);
}

const t = parseDialogue('[Character 3] -> [Character 4]: What is it Tio?', refs);
assert.deepEqual(t, [{ speaker: 3, target: 4, text: 'What is it Tio?' }]);

// 中文名 / 全角冒号 / → 也能解析，并规范化输出
const zh = parseDialogue('图库 → 叮叮叔：What is it Tio?', refs);
assert.equal(serializeDialogue(zh), '[Character 3] -> [Character 4]: What is it Tio?');

// 空台词的轮次不输出
assert.equal(serializeDialogue([{ speaker: 1, target: null, text: '  ' }]), '');

// 词数与秒数提示，与 core/prompt_rules.recommend_duration 口径一致
assert.equal(estimateLoad('[Character 1]: one two three').enWords, 3);
assert.equal(
  recommendDuration('[Character 1]: one two three four five six seven eight nine ten eleven twelve thirteen fourteen', 5),
  6
);
assert.equal(recommendDuration('[Character 1]: Hi there friend', 4), 5);
assert.equal(recommendDuration('[Character 1]: Hi | [Character 2]: Yo', 5), 6);
assert.equal(recommendDuration('', 5), 5);

const actors = detectShotActors({ prompt: '[Character 1] smiles', sceneZh: '叮叮叔在旁边按铃', dialogue: '' }, refs);
assert.deepEqual([...actors].sort(), [1, 4]);

console.log('dialogue_roundtrip: all assertions passed');
