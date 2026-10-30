'use strict';
// Playwright spec 이 함께 쓰는 검사용 서버 시작·종료 도우미.
// 각 spec 은 tests/run_*_browser.py --serve <폴더> <포트> 로 가짜 데이터 서버를 띄운다.
// 서버는 실제 앱(FastAPI)과 같은 화면·API 를 내되 모델 추론 없이 합성 영상·자막만 쓴다.
// /api/config 가 응답하면 준비된 것으로 보고, 그 전에 프로세스가 끝나면 server.log 내용을 오류로 던진다.
const fs = require('node:fs');
const path = require('node:path');
const cp = require('node:child_process');
const net = require('node:net');

const root = process.env.BANGUL_APP_ROOT || path.resolve(__dirname, '../..');

/** 운영체제에서 비어 있는 127.0.0.1 포트 하나를 받아 온다. */
function freePort() {
  return new Promise((resolve, reject) => {
    const probe = net.createServer();
    probe.once('error', reject);
    probe.listen(0, '127.0.0.1', () => {
      const port = probe.address().port;
      probe.close(() => resolve(port));
    });
  });
}

/**
 * 검사용 서버를 띄우고 /api/config 가 응답할 때까지 100 ms 간격으로 기다린다.
 * script: tests/ 아래 서버 스크립트 이름(예: 'run_review_browser.py').
 * dir: 호출자가 만든 작업 폴더. 서버 데이터와 server.log 가 여기에 생긴다.
 * port: 생략하면 빈 포트를 받는다. polls: 최대 확인 횟수(기본 300 = 약 30초).
 * 돌려주는 값 { proc, url, port, log, dir } 는 끝날 때 stopServer 에 넘긴다.
 */
async function startServer({ script, dir, port, polls = 300 }) {
  const python = process.env.BANGUL_TEST_PYTHON || 'python';
  const serverPort = port ?? await freePort();
  const logPath = path.join(dir, 'server.log');
  const log = fs.openSync(logPath, 'w');
  const proc = cp.spawn(python, ['-B', path.join(root, 'tests', script), '--serve', dir, String(serverPort)], {
    cwd: root,
    windowsHide: true,
    stdio: ['ignore', log, log]
  });
  const server = { proc, url: `http://127.0.0.1:${serverPort}`, port: serverPort, log, dir };
  try {
    for (let i = 0; i < polls; i++) {
      if (proc.exitCode !== null) {
        throw new Error(fs.readFileSync(logPath, 'utf8'));
      }
      try {
        if ((await fetch(server.url + '/api/config')).ok) {
          return server;
        }
      } catch {}
      await new Promise(resolve => setTimeout(resolve, 100));
    }
    throw new Error('fixture timeout\n' + fs.readFileSync(logPath, 'utf8'));
  } catch (error) {
    // 시작에 실패하면 호출자의 finally 에 닿기 전이므로 여기서 정리한다.
    stopServer(server);
    throw error;
  }
}

/** 아직 살아 있는 서버 프로세스를 끝내고 로그 파일을 닫는다. 두 번 불러도 안전하다. */
function stopServer(server) {
  if (!server) {
    return;
  }
  if (server.proc.exitCode === null) {
    server.proc.kill();
  }
  if (server.log !== undefined) {
    fs.closeSync(server.log);
    server.log = undefined;
  }
}

module.exports = { root, freePort, startServer, stopServer };
