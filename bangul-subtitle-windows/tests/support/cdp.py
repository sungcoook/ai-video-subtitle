"""표준 라이브러리만으로 만든 최소 로컬 Chrome DevTools(CDP) 클라이언트.

QA 스크립트(run_*_browser.py)에서만 쓴다. 브라우저 자동화 패키지나 원격 서비스 없이
로컬 Chrome 의 DevTools WebSocket 에 직접 붙어 명령을 보내고 결과를 받는다.
WebSocket 프레임(RFC 6455)은 클라이언트 쪽 마스킹·분할 프레임·ping/pong 만 처리한다.
"""
import base64
import json
import os
import socket
import struct
from urllib.parse import urlsplit


def _apply_mask(payload, mask):
    """WebSocket 마스크 4바이트를 순환하며 XOR 한다(마스킹과 해제가 같은 연산)."""
    return bytes(value ^ mask[index % 4] for index, value in enumerate(payload))


class CDP:
    def __init__(self, url):
        parsed = urlsplit(url)
        self.socket = socket.create_connection((parsed.hostname, parsed.port), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.socket.sendall((f'GET {parsed.path} HTTP/1.1\r\nHost: {parsed.netloc}\r\n'
                             f'Upgrade: websocket\r\nConnection: Upgrade\r\nSec-WebSocket-Key: {key}\r\n'
                             'Sec-WebSocket-Version: 13\r\n\r\n').encode())
        header = b''
        while not header.endswith(b'\r\n\r\n'):
            header += self.socket.recv(1)
        if b' 101 ' not in header:
            raise RuntimeError('DevTools WebSocket handshake failed')
        self.next_id = 0
        # 응답을 기다리는 동안 도착한 이벤트(Page.loadEventFired 등)를 쌓아 둔다.
        self.events = []

    def exact(self, size):
        """정확히 size 바이트를 다 받을 때까지 읽는다."""
        chunks = bytearray()
        while len(chunks) < size:
            chunk = self.socket.recv(size - len(chunks))
            if not chunk:
                raise EOFError('DevTools connection closed')
            chunks.extend(chunk)
        return bytes(chunks)

    def send(self, data, opcode=1):
        payload = data.encode() if isinstance(data, str) else data
        mask = os.urandom(4)
        length = len(payload)
        head = bytes([0x80 | opcode])
        # 클라이언트가 보내는 프레임은 항상 마스크 비트(0x80)를 켠다.
        if length < 126:
            head += bytes([0x80 | length])
        elif length < 65536:
            head += b'\xfe' + struct.pack('!H', length)
        else:
            head += b'\xff' + struct.pack('!Q', length)
        self.socket.sendall(head + mask + _apply_mask(payload, mask))

    def receive(self):
        """분할 프레임을 이어 붙여 JSON 메시지 하나를 돌려준다. ping 에는 pong 으로 답한다."""
        result = bytearray()
        while True:
            first, second = self.exact(2)
            length = second & 127
            if length == 126:
                length = struct.unpack('!H', self.exact(2))[0]
            elif length == 127:
                length = struct.unpack('!Q', self.exact(8))[0]
            mask = self.exact(4) if second & 128 else None
            payload = self.exact(length)
            if mask:
                payload = _apply_mask(payload, mask)
            opcode = first & 15
            if opcode == 8:
                raise EOFError('DevTools WebSocket closed')
            if opcode == 9:
                self.send(payload, 10)
                continue
            if opcode == 10:
                continue
            result.extend(payload)
            if first & 128:
                return json.loads(result.decode())

    def call(self, method, params=None):
        self.next_id += 1
        request_id = self.next_id
        self.send(json.dumps({'id': request_id, 'method': method, 'params': params or {}}))
        while True:
            message = self.receive()
            if message.get('id') == request_id:
                if 'error' in message:
                    raise RuntimeError(method + ': ' + json.dumps(message['error']))
                return message.get('result', {})
            self.events.append(message)

    def evaluate(self, expression):
        result = self.call('Runtime.evaluate', {'expression': expression, 'returnByValue': True,
                                                'awaitPromise': True})
        if 'exceptionDetails' in result:
            # 평가한 자막 내용이 로그에 새지 않도록 예외 상세는 출력하지 않는다.
            raise RuntimeError('Browser JavaScript evaluation failed')
        return result.get('result', {}).get('value')

    def close(self):
        self.socket.close()
