// test_frontend_values.cjs - 화면 계산 함수 3개가 예전과 같은 값을 내는지 고정하는 특성화 테스트.
//
// 왜 필요한가:
//   경과 시간 표시, 자막 분할 방식 이름, 버튼 활성화 여부는 DOM 없이 계산되는 순수 로직이다.
//   리팩토링(줄바꿈·파일 분리) 전에 기록한 기대값(fixtures/frontend_values_baseline.json)과
//   비교해, 코드 모양이 바뀌어도 화면에 보이는 값이 그대로인지 확인한다.
//
// 방식:
//   frontend/*.js 파일에서 함수 선언을 이름으로 찾아 잘라 낸 뒤, Node vm에서 실행한다.
//   제품 코드를 고치거나 DOM을 만들지 않는다.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

const root = path.resolve(__dirname, '..');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/frontend_values_baseline.json'), 'utf8'));
const frontend = path.join(root, 'frontend');
const sources = fs.readdirSync(frontend)
  .filter(name => name.endsWith('.js'))
  .map(name => fs.readFileSync(path.join(frontend, name), 'utf8'));

/**
 * `function 이름(` 선언 하나를 소스에서 찾아 그 본문 끝 `}`까지 잘라 돌려준다.
 * 주의: 중괄호 개수만 세므로, 대상 함수 안 문자열·정규식에 `{` `}`가 있으면 잘못 자른다.
 *       지금 대상(processingTimeLabel, intervalLabel, controlState)에는 그런 문자열이 없다.
 */
function declaration(name) {
  const signature = 'function ' + name + '(';
  const source = sources.find(text => text.includes(signature));
  assert(source, 'Missing UI function: ' + name);
  const begin = source.indexOf(signature);
  const opening = source.indexOf('{', begin);
  let depth = 1;
  let end = opening + 1;
  while (depth && end < source.length) {
    depth += (source[end] === '{') - (source[end] === '}');
    end++;
  }
  assert.equal(depth, 0, 'Unclosed UI function: ' + name);
  return source.slice(begin, end);
}

const code = ['processingTimeLabel', 'intervalLabel', 'controlState'].map(declaration).join('\n');
const values = vm.runInNewContext(code + ';({processingTimeLabel, intervalLabel, controlState})');

// 기준 fixture가 기록한 6개 플래그만 비교한다(controlState는 선택 모델도 함께 돌려준다).
const flags = state => {
  const {resetting, active, draft, available, ready, blocked} = values.controlState(state);
  return {resetting, active, draft, available, ready, blocked};
};
// JSON 비교에서 undefined가 사라지지 않도록 표식 객체로 바꾼다.
const normalize = value => JSON.parse(JSON.stringify(value, (_key, item) => item === undefined ? {undefined: true} : item));

test('elapsed labels preserve finite checks and minute formatting', () => {
  assert.deepEqual(normalize(fixture.jobs.map(values.processingTimeLabel)), fixture.expected.times);
});

test('segmentation labels preserve legacy and numeric modes', () => {
  assert.deepEqual(normalize(fixture.intervals.map(args => values.intervalLabel(...args))), fixture.expected.labels);
});

test('control flags preserve loading reset availability and undefined values', () => {
  assert.deepEqual(normalize(fixture.states.map(flags)), fixture.expected.controls);
});

test('availability follows the selected Small Medium or Large model', () => {
  for (const model of ['small', 'medium', 'turbo']) {
    const state = {...fixture.states[1], model, config: {models: ['small', 'medium', 'turbo'].map(id => ({id, available: id !== model}))}};
    assert.equal(values.controlState(state).available, false);
    state.config.models.find(item => item.id === model).available = true;
    assert.equal(values.controlState(state).available, true);
  }
});
