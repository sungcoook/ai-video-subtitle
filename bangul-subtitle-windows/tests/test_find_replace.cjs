// test_find_replace.cjs - 찾아 바꾸기(frontend/find-replace.js)의 순수 함수 검사.
//
// 찾기는 글자 그대로(정규식 아님)·겹치지 않게 왼쪽부터, 바꾸기는 고른 위치만, 서버가 거부할 문구(빈 문구·글자 수 초과)는
// 걸러 내는지 고정한다. DOM 없이 Node vm 에서 모듈을 불러 window.FindReplace 의 함수만 부른다.
// 왜: 찾기가 정규식으로 해석되거나 겹친 위치를 세면, 사용자가 고른 위치와 다른 곳이 바뀐다.
// 실행: tests 폴더에서 npm test(node:test, package.json 의 test 스크립트). Playwright·서버·브라우저가 필요 없다.
const assert = require('node:assert/strict'); // 기대값 비교
const fs = require('node:fs'); // 화면 모듈 소스 읽기
const path = require('node:path');
const vm = require('node:vm'); // 브라우저 대신 격리된 전역에서 모듈 실행
const test = require('node:test'); // Node 내장 테스트 실행기

// find-replace.js 는 IIFE 로 window.FindReplace 를 만들고 불러올 때 document.addEventListener(단축키)를 부르므로
// getElementById·addEventListener 만 빈 함수로 넣어 둔다.
const source = fs.readFileSync(path.resolve(__dirname, '../frontend/find-replace.js'), 'utf8');
const context = { window: {}, document: { getElementById: () => null, addEventListener() {} } };
vm.runInNewContext(source, context);
const { matches, replaceAt, allowed } = context.window.FindReplace;
// vm 안에서 만든 객체는 다른 realm 의 Object 라 deepEqual 이 실패할 수 있어 JSON 으로 이쪽 realm 객체로 바꾼다.
const plain = value => JSON.parse(JSON.stringify(value));

// 찾기는 행 순서·왼쪽부터, 찾은 자리 다음부터 이어 찾는다('땜땜땜'에서 '땜땜'은 한 번). 빈 검색어는 결과가 없다.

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

// '(' '.' 같은 정규식 특수 문자도 글자 그대로 찾아야 한다.
test('special characters are matched literally, not as a pattern', () => {
  const rows = [{ id: 'a', text: '값(1). 값11 값.' }];
  assert.deepEqual(plain(matches(rows, '(1).')), [{ id: 'a', row: 0, index: 1 }]);
  assert.deepEqual(plain(matches(rows, '.')), [{ id: 'a', row: 0, index: 4 }, { id: 'a', row: 0, index: 11 }]);
});

// 고른 위치만 바꾸고 위치 순서와 무관하게 같은 결과를 낸다. 고른 위치의 글자가 이미 바뀌었으면 오류로 멈춘다.
test('replaces only the chosen positions and keeps the others', () => {
  const text = '땜처럼 땜질 용수땜';
  assert.equal(replaceAt(text, [0, 9], '땜', '댐'), '댐처럼 땜질 용수댐');
  assert.equal(replaceAt(text, [9, 0], '땜', '댐'), '댐처럼 땜질 용수댐');
  assert.equal(replaceAt('땜땜', [0, 1], '땜', '댐댐'), '댐댐댐댐');
  assert.throws(() => replaceAt(text, [1], '땜', '댐'), /바뀌었습니다/);
});

// 공백뿐인 문구와 10000자 초과는 서버(Change.text 검사)가 거부하므로 화면에서 미리 막는다(MAX_TEXT_LENGTH = 10000).
test('rejects text the server would refuse', () => {
  assert.equal(allowed('댐'), true);
  assert.equal(allowed(' \n '), false);
  assert.equal(allowed('가'.repeat(10000)), true);
  assert.equal(allowed('가'.repeat(10001)), false);
});
