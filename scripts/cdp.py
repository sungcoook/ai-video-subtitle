"""Minimal local Chrome DevTools client using Python's standard library.

Used only by QA; no browser automation packages or remote services required.
"""
import base64
import json
import os
import socket
import struct
from urllib.parse import urlsplit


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
        self.events = []

    def exact(self, n):
        chunks = bytearray()
        while len(chunks) < n:
            chunk = self.socket.recv(n-len(chunks))
            if not chunk:
                raise EOFError('DevTools connection closed')
            chunks.extend(chunk)
        return bytes(chunks)

    def send(self, data, opcode=1):
        payload = data.encode() if isinstance(data,str) else data
        mask = os.urandom(4)
        length = len(payload)
        head = bytes([0x80 | opcode])
        if length < 126:
            head += bytes([0x80 | length])
        elif length < 65536:
            head += b'\xfe' + struct.pack('!H',length)
        else:
            head += b'\xff' + struct.pack('!Q',length)
        self.socket.sendall(head + mask + bytes(value ^ mask[i%4] for i,value in enumerate(payload)))

    def receive(self):
        result = bytearray()
        while True:
            first, second = self.exact(2)
            length = second & 127
            if length == 126:
                length = struct.unpack('!H',self.exact(2))[0]
            elif length == 127:
                length = struct.unpack('!Q',self.exact(8))[0]
            mask = self.exact(4) if second & 128 else None
            payload = self.exact(length)
            if mask:
                payload = bytes(value ^ mask[i%4] for i,value in enumerate(payload))
            opcode = first & 15
            if opcode == 8:
                raise EOFError('DevTools WebSocket closed')
            if opcode == 9:
                self.send(payload,10)
                continue
            if opcode == 10:
                continue
            result.extend(payload)
            if first & 128:
                return json.loads(result.decode())

    def call(self, method, params=None):
        self.next_id += 1
        request_id = self.next_id
        self.send(json.dumps({'id':request_id,'method':method,'params':params or {}}))
        while True:
            message = self.receive()
            if message.get('id') == request_id:
                if 'error' in message:
                    raise RuntimeError(method + ': ' + json.dumps(message['error']))
                return message.get('result',{})
            self.events.append(message)

    def evaluate(self, expression):
        result = self.call('Runtime.evaluate',{'expression':expression,'returnByValue':True,'awaitPromise':True})
        if 'exceptionDetails' in result:
            # Do not print evaluated subtitle contents.
            raise RuntimeError('Browser JavaScript evaluation failed')
        return result.get('result',{}).get('value')

    def close(self):
        self.socket.close()
