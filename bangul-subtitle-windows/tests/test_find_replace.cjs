// test_find_replace.cjs - 찾아 바꾸기(frontend/find-replace.js)의 순수 함수 검사.
//
// 찾기는 글자 그대로(정규식 아님)·겹치지 않게 왼쪽부터, 바꾸기는 고른 위치만, 서버가 거부할 문구(빈 문구·글자 수 초과)는
// 걸러 내는지 고정한다. DOM 없이 Node vm 에서 모듈을 불러 window.FindReplace 의 함수만 부른다.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const source = fs.readFileSync(path.resolve(__dirname, '../frontend/find-replace.js'), 'utf8');
const context = { window: {}, document: { getElementById: () => null, addEventListener() {} } };
vm.runInNewContext(source, context);
const { matches, replaceAt, allowed } = context.window.FindReplace;
const plain = value => JSON.parse(JSON.stringify(value));

test('finds every literal occurrence in row order without overlaps', () => {
  const rows = [
    { id: 'a', text: '물을 가두는 땜처럼 용수땜도' },
    { id: 'b', text: '해당 없음' },
    { id: 'c', text: '땜땜땜' },
  ];
  assert.deepEqual(plain(matches(rows, '땜')), [
    { id: 'a', row: 0, index: 7 }, { id: 'a', row: 0, index: 13 },
    { id: 'c', row: 2, index: 0 }, { id: 'c', row: 2, index: 1 }, { id: 'c', row: 2, index: 2 },
  ]);
  assert.deepEqual(plain(matches(rows, '땜땜')), [{ id: 'c', row: 2, index: 0 }]);
  assert.deepEqual(plain(matches(rows, '')), []);
});

test('special characters are matched literally, not as a pattern', () => {
  const rows = [{ id: 'a', text: '값(1). 값11 값.' }];
  assert.deepEqual(plain(matches(rows, '(1).')), [{ id: 'a', row: 0, index: 1 }]);
  assert.deepEqual(plain(matches(rows, '.')), [{ id: 'a', row: 0, index: 4 }, { id: 'a', row: 0, index: 11 }]);
});

test('replaces only the chosen positions and keeps the others', () => {
  const text = '땜처럼 땜질 용수땜';
  assert.equal(replaceAt(text, [0, 9], '땜', '댐'), '댐처럼 땜질 용수댐');
  assert.equal(replaceAt(text, [9, 0], '땜', '댐'), '댐처럼 땜질 용수댐');
  assert.equal(replaceAt('땜땜', [0, 1], '땜', '댐댐'), '댐댐댐댐');
  assert.throws(() => replaceAt(text, [1], '땜', '댐'), /바뀌었습니다/);
});

test('rejects text the server would refuse', () => {
  assert.equal(allowed('댐'), true);
  assert.equal(allowed(' \n '), false);
  assert.equal(allowed('가'.repeat(10000)), true);
  assert.equal(allowed('가'.repeat(10001)), false);
});
