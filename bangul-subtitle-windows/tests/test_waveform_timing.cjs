// test_waveform_timing.cjs - 파형 진행률 보간(tick)이 확인된 진행률을 거꾸로 되돌리지 않는지 고정한다.
//
// 막는 과거 결함:
//   Chrome은 requestAnimationFrame 콜백에, 진행률 갱신 시각(item.since)보다 0.6ms 앞선
//   타임스탬프를 줄 수 있다. 그러면 보간 비율이 음수가 되어 표시 값이 50 → 49.47처럼 뒤로 갔다
//   (docs/REFACTORING.md 기록). file-waveforms.js의 tick은 비율을 0 이상으로 자른다.
//
// 방식: file-waveforms.js에서 `function tick(now)` 선언만 잘라 vm에서 실행한다.
// 실행: tests 폴더에서 npm test(node:test). 서버·브라우저가 필요 없다.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const test = require('node:test');

/**
 * 소스에서 `function 이름(` 선언을 찾아 중괄호 짝이 맞는 끝까지 잘라 돌려준다.
 * 주의: 중괄호 개수만 세므로 대상 함수 안 문자열·정규식에 { } 가 있으면 잘못 자른다(test_frontend_values.cjs 와 같은 방식).
 */
function declaration(source, name) {
  const begin = source.indexOf('function ' + name + '(');
  assert(begin >= 0, 'Missing function: ' + name);
  let depth = 1;
  let end = source.indexOf('{', begin) + 1;
  while (depth && end < source.length) {
    depth += (source[end] === '{') - (source[end] === '}');
    end++;
  }
  return source.slice(begin, end);
}

test('a RAF timestamp before the latest update cannot move confirmed progress backwards', () => {
  const source = fs.readFileSync(path.join(__dirname, '../frontend/file-waveforms.js'), 'utf8');
  // 101 ms 에 25 → 50 으로 바뀐 직후의 진행률 항목. since 는 갱신 시각(ms), from·target 은 보간 시작·끝 값.
  const item = {moving: true, since: 101, from: 25, target: 50, value: 25};
  const painted = [];
  // tick이 모듈 안에서 참조하는 이름만 가짜로 넣어 준다. EASE_MS 는 file-waveforms.js 의 값(650 ms)과 같아야
  // 아래 시각(426 = 중간, 751 = since + 650 끝)이 의미를 가진다.
  const context = {
    entries: new Map([['video', item]]),
    document: {hidden: false},
    frame: 0,
    EASE_MS: 650,
    paint: value => painted.push(value.value),
    requestAnimationFrame: () => 1,
  };
  const tick = vm.runInNewContext(declaration(source, 'tick') + ';tick', context);

  tick(100); // 실제 관측: 대기 중이던 프레임이 갱신보다 0.6ms 먼저 온다.
  assert.equal(item.value, 25);
  tick(426);
  assert(item.value > 25 && item.value < 50);
  tick(751);
  assert.equal(item.value, 50);
  assert.equal(item.moving, false);
  assert(painted.every((value, index) => index === 0 || value >= painted[index - 1]));
});
