// test_frontend_values.cjs - 화면 계산 함수 3개가 예전과 같은 값을 내는지 고정하는 특성화 테스트.
//
// 왜 필요한가:
//   자막 분할 방식 이름(generation-controls.js intervalLabel), 버튼 활성화 여부(controlState),
//   실시간 미리보기 타이핑 속도(live-typing.js typingRate)는 DOM 없이 계산되는 순수 로직이다.
//   앞의 둘은 리팩토링(줄바꿈·파일 분리) 전에 기록한 기대값(fixtures/frontend_values_baseline.json)과
//   비교해, 코드 모양이 바뀌어도 화면에 보이는 값이 그대로인지 확인한다. typingRate 는 기대 성질(바닥 속도,
//   묶음 사이 멈춤 없음)을 이 파일 안에서 직접 검사한다.
// 실행: tests 폴더에서 npm test(node:test). 서버·브라우저가 필요 없다.
//
// 방식:
//   frontend/*.js 파일에서 함수 선언을 이름으로 찾아 잘라 낸 뒤, Node vm에서 실행한다.
//   제품 코드를 고치거나 DOM을 만들지 않는다.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

// 앱 폴더와 frontend/ 의 모든 .js 소스. 함수가 어느 파일로 옮겨 가도 이름으로 찾게 전부 읽어 둔다.
const root = path.resolve(__dirname, '..');
const fixture = JSON.parse(fs.readFileSync(path.join(__dirname, 'fixtures/frontend_values_baseline.json'), 'utf8'));
const frontend = path.join(root, 'frontend');
const sources = fs.readdirSync(frontend)
  .filter(name => name.endsWith('.js'))
  .map(name => fs.readFileSync(path.join(frontend, name), 'utf8'));

/**
 * `function 이름(` 선언 하나를 소스에서 찾아 그 본문 끝 `}`까지 잘라 돌려준다.
 * 주의: 중괄호 개수만 세므로, 대상 함수 안 문자열·정규식에 `{` `}`가 있으면 잘못 자른다.
 *       지금 대상(intervalLabel, controlState, typingRate)에는 그런 문자열이 없다
 *       (generation-controls.js 의 두 함수 주석이 이 제약을 적어 둔다).
 * 입력: name - 함수 이름. 출력: 선언 전체 문자열. 못 찾거나 짝이 안 맞으면 assert 로 실패한다.
 */
function declaration(name) {
  const signature = 'function ' + name + '(';
  const source = sources.find(text => text.includes(signature));
  assert(source, 'Missing UI function: ' + name);
  const begin = source.indexOf(signature);
  const opening = source.indexOf('{', begin);
  // 여는 중괄호 다음부터 { 는 +1, } 는 -1. 깊이가 0 이 되는 자리가 함수 끝이다.
  let depth = 1;
  let end = opening + 1;
  while (depth && end < source.length) {
    depth += (source[end] === '{') - (source[end] === '}');
    end++;
  }
  assert.equal(depth, 0, 'Unclosed UI function: ' + name);
  return source.slice(begin, end);
}

// 잘라 낸 두 선언을 새 전역에서 실행하고 함수 객체를 꺼낸다. 다른 전역을 쓰면 여기서 ReferenceError 로 드러난다.
const code = ['intervalLabel', 'controlState'].map(declaration).join('\n');
const values = vm.runInNewContext(code + ';({intervalLabel, controlState})');

// 기준 fixture가 기록한 6개 플래그만 비교한다(controlState는 선택 모델도 함께 돌려준다).
const flags = state => {
  const {resetting, active, draft, available, ready, blocked} = values.controlState(state);
  return {resetting, active, draft, available, ready, blocked};
};
// JSON 비교에서 undefined가 사라지지 않도록 표식 객체로 바꾼다.
const normalize = value => JSON.parse(JSON.stringify(value, (_key, item) => item === undefined ? {undefined: true} : item));

// 분할 방식 이름: 값 없음·숫자·adaptive·time 조합이 기준 문구와 같은지.
test('segmentation labels preserve legacy and numeric modes', () => {
  assert.deepEqual(normalize(fixture.intervals.map(args => values.intervalLabel(...args))), fixture.expected.labels);
});

// 버튼 판단값: 불러오는 중·초기화 중·모델 준비 여부·값 없음(undefined) 조합이 기준과 같은지.
test('control flags preserve loading reset availability and undefined values', () => {
  assert.deepEqual(normalize(fixture.states.map(flags)), fixture.expected.controls);
});

// 모델 준비 여부는 '선택한' 모델 하나만 본다. Large 의 id 는 turbo(Faster Whisper Large-v3 Turbo)다.
test('availability follows the selected Small Medium or Large model', () => {
  for (const model of ['small', 'medium', 'turbo']) {
    const state = {...fixture.states[1], model, config: {models: ['small', 'medium', 'turbo'].map(id => ({id, available: id !== model}))}};
    assert.equal(values.controlState(state).available, false);
    state.config.models.find(item => item.id === model).available = true;
    assert.equal(values.controlState(state).available, true);
  }
});

// ─── 처리 중 실시간 미리보기 타이핑 속도(live-typing.js typingRate) ───
const typingRate = vm.runInNewContext(declaration('typingRate') + ';typingRate');

test('typing speed follows recognition speed and keeps a floor', () => {
  assert.equal(typingRate(0, 2, 0), 0);
  // 같은 글자 수라도 묶음이 자주 오면(빠른 GPU) 더 빨리 적는다.
  assert.ok(typingRate(120, 1, 0) > typingRate(120, 10, 0) * 5);
  // 거의 다 적었으면 최소 초당 4자로 마무리한다.
  assert.equal(typingRate(1, 30, 0), 4);
});

test('steady bursts are typed without a visible stop between them', () => {
  // 일정 간격(0.8·2·12초)마다 60자씩 오는 인식을 흉내 낸다. 첫 두 묶음 뒤에는 다음 묶음 전에 글자가 바닥나면 안 된다.
  // 1/60초(60fps 한 프레임)마다 속도 × 시간만큼 몫(budget)을 쌓고, 정수 글자만큼 적는다(live-typing.js 프레임 루프를 글자 몫 1 로 단순화한 계산).
  for (const interval of [0.8, 2, 12]) {
    const step = 1 / 60;
    let pending = 0;
    let budget = 0;
    let emptied = 0;
    for (let burst = 0; burst < 20; burst++) {
      pending += 60;
      for (let since = 0; since < interval; since += step) {
        budget += step * typingRate(pending, interval, since);
        const typed = Math.min(pending, Math.floor(budget));
        pending -= typed;
        budget -= typed;
        if (burst >= 2 && pending === 0) emptied += 1;
      }
    }
    assert.equal(emptied, 0, `interval ${interval}s`);
    assert.ok(pending < 60, `backlog stays under one burst at ${interval}s`);
  }
});
