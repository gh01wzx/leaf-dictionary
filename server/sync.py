"""The word lists of two computers become one: over the Wi-Fi both are in, once, when the owner asks for it.

One computer shows a code, the other takes it. They then speak to each other directly, each sends its collection and
adds the words of the other. Leaf's own server stays on 127.0.0.1; this port is open only while a code is shown.

A code is twelve letters for 60 bits: the end of the address (16), a secret made for this one time (40), and a check for
slips of the pen (4). Both sides stretch the secret with scrypt and the random numbers of this connection into keys, so
that nothing on the way can read, change or replay what is sent. Anyone else in the network gets five guesses at 2**40.
"""
import errno
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import socket
import struct
import subprocess
import sys
import threading
from time import monotonic
import unicodedata

PORT = 49187
OPEN = 5 * 60            # seconds a code is good for
WAIT = 25                # seconds the page waits for news in one request
GUESSES = 5
HELLO = b'LEAFSYNC1\n'
LETTERS = '0123456789ABCDEFGHJKMNPQRSTVWXYZ'          # without I, L, O and U, which are read as something else
HOME = [ipaddress.ip_network(net) for net in ('192.168.0.0/16', '10.0.0.0/8', '172.16.0.0/12')]
SMALL, LARGE = 4096, 64 * 1024 * 1024 + 4096


class SyncError(ValueError):
    pass


# ------------------------------------------------------------------ where the computers are

def addresses():
    """This computer's addresses in a network at home or at work, the one in use first."""
    if sys.platform == 'darwin':          # a tunnel (VPN) has no broadcast address, a Wi-Fi has
        try:
            text = subprocess.run(['/sbin/ifconfig'], capture_output=True, text=True, timeout=5).stdout
        except (OSError, subprocess.SubprocessError):
            text = ''
        found = re.findall(r'\binet ([\d.]+) netmask \S+ broadcast', text)
    else:
        try:
            found = socket.gethostbyname_ex(socket.gethostname())[2]
        except OSError:
            found = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.connect(('10.255.255.255', 1))        # asks for the way there and sends nothing
            used = probe.getsockname()[0]
    except OSError:
        used = ''
    if sys.platform != 'darwin' and used:
        found.append(used)
    found = [address for address in dict.fromkeys(found) if any(ipaddress.ip_address(address) in net for net in HOME)]
    return sorted(found, key=lambda address: address != used)


# ------------------------------------------------------------------ the code

def check(value):
    return hashlib.sha256(b'leaf-code' + value.to_bytes(7, 'big')).digest()[0] >> 4


def make_code(address):
    value = int.from_bytes(ipaddress.ip_address(address).packed[2:], 'big') << 40 | secrets.randbits(40)
    value = value << 4 | check(value)
    text = ''.join(LETTERS[value >> 5 * place & 31] for place in reversed(range(12)))
    return '-'.join((text[:4], text[4:8], text[8:]))


def read_code(text):
    """(the end of the address, the secret) of a code as somebody typed it."""
    text = unicodedata.normalize('NFKC', text).upper().translate(str.maketrans('OIL', '011'))
    text = ''.join(letter for letter in text if letter.isalnum())
    value = 0
    for letter in text:
        value = value << 5 | max(0, LETTERS.find(letter))
    if len(text) != 12 or set(text) - set(LETTERS) or value & 15 != check(value >> 4):
        raise SyncError('同步码不对，请照着另一台电脑上显示的再输一遍。')
    value >>= 4
    return (value >> 40).to_bytes(2, 'big'), (value & (1 << 40) - 1).to_bytes(5, 'big')


# ------------------------------------------------------------------ one connection

class Line:
    """Sealed messages over one connection: SHAKE-256 as the key stream, HMAC-SHA256 over number and text."""

    def __init__(self, connection, secret, asking):
        self.connection = connection
        mine = secrets.token_bytes(16)
        connection.sendall(HELLO + mine)
        greeting = self.take(len(HELLO) + 16)
        if not greeting.startswith(HELLO):
            raise ConnectionError('not Leaf')
        theirs = greeting[len(HELLO):]
        keys = hashlib.scrypt(secret, salt=mine + theirs if asking else theirs + mine, n=2 ** 14, r=8, p=1, dklen=128)
        ours, others = (keys[:64], keys[64:]) if asking else (keys[64:], keys[:64])
        self.out, self.into, self.sent, self.seen = ours, others, 0, 0

    def take(self, size):
        parts = bytearray()
        while len(parts) < size:
            part = self.connection.recv(min(1 << 18, size - len(parts)))
            if not part:
                raise ConnectionError('closed')
            parts += part
        return bytes(parts)

    @staticmethod
    def turn(key, number, text):
        stream = hashlib.shake_256(key[:32] + number).digest(len(text))
        return (int.from_bytes(text, 'little') ^ int.from_bytes(stream, 'little')).to_bytes(len(text), 'little')

    def send(self, message):
        if not isinstance(message, bytes):
            message = json.dumps(message).encode()
        number = struct.pack('>Q', self.sent)
        self.sent += 1
        sealed = self.turn(self.out, number, message)
        self.connection.sendall(struct.pack('>I', len(sealed)) + sealed + hmac.digest(self.out[32:], number + sealed, 'sha256'))

    def receive(self, limit=SMALL):
        size, = struct.unpack('>I', self.take(4))
        if size > limit:
            raise PermissionError('too long')
        sealed, seal = self.take(size), self.take(32)
        number = struct.pack('>Q', self.seen)
        self.seen += 1
        if not hmac.compare_digest(seal, hmac.digest(self.into[32:], number + sealed, 'sha256')):
            raise PermissionError('another code')
        return self.turn(self.into, number, sealed)

    def news(self):
        message = json.loads(self.receive())
        if message.get('error'):
            raise SyncError('另一台电脑没能完成：' + str(message['error'])[:300])
        return message


class Sync:
    """`about`: what both must have in common; `export()`: this collection as bytes; `merge(bytes)`: how many words
    were new; `explain(error)`: what the owner reads when something of our own went wrong."""

    def __init__(self, about, export, merge, explain):
        self.about, self.export, self.merge, self.explain = about, export, merge, explain
        self.changed = threading.Condition()
        self.state, self.door = {'id':0, 'phase':'off'}, None

    def answer(self, data):
        action = data.get('action')
        if action == 'offer':
            return self.offer()
        if action == 'join':
            return self.join(str(data.get('code') or '')[:100])
        if action == 'cancel':
            return self.tell(None, phase='off')
        if action == 'wait':
            with self.changed:
                self.changed.wait_for(lambda: self.state['id'] != data.get('seen'), WAIT)
                return self.state
        raise ValueError('不支持的同步操作。')

    def tell(self, door, **news):
        """New state for the page. `door` says whose news it is: an offer that was replaced has nothing more to say."""
        with self.changed:
            if door is None:
                if self.door:
                    self.door.close()
                self.door = None
            elif door is not self.door:
                return self.state
            self.state = {'id':self.state['id'] + 1, **news}
            self.changed.notify_all()
            return self.state

    # -------------------------------------------------------------- the computer that shows the code

    def offer(self):
        found = addresses()
        if not found:
            raise SyncError('这台电脑没有连上 Wi-Fi，连上后再试。')
        self.tell(None, phase='off')
        door = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        try:
            if sys.platform != 'win32':        # on Windows this would let another program listen at the same place
                door.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            door.bind((found[0], PORT))
            door.listen(1)
        except OSError as error:
            door.close()
            raise SyncError('现在不能接收同步，请过一会儿再试，或者到另一台电脑上显示同步码。') from error
        code = make_code(found[0])
        with self.changed:
            self.door = door
        threading.Thread(target=self.wait_at, args=(door, read_code(code)[1]), daemon=True, name='leaf-sync').start()
        return self.tell(door, phase='waiting', code=code, minutes=OPEN // 60)

    def wait_at(self, door, secret):
        until, wrong = monotonic() + OPEN, 0
        try:
            while wrong < GUESSES and (left := until - monotonic()) > 0:
                door.settimeout(left)
                try:
                    connection, _ = door.accept()
                except OSError:                # the time is over, or the door was closed
                    break
                with connection:
                    try:
                        connection.settimeout(10)
                        line = Line(connection, secret, asking=False)
                        theirs = json.loads(line.receive())
                    except PermissionError:
                        wrong += 1
                        continue
                    except (OSError, ValueError):
                        continue
                    return self.give_and_take(door, line, theirs)
            self.tell(door, phase='over')
        finally:
            door.close()

    def give_and_take(self, door, line, theirs):
        """The other computer knows the code. It sends first; what it gets is this collection as it was before."""
        self.tell(door, phase='busy')
        added = None
        try:
            line.send(self.about)
            self.compare(theirs)
            line.connection.settimeout(180)
            theirs = line.receive(LARGE)
            try:
                mine = self.export()
                added = self.merge(theirs)
            except Exception as error:
                message = self.explain(error)
                line.send({'error':message})
                raise SyncError(message) from error
            line.send({'added':added})
            line.send(mine)
            self.tell(door, phase='done', added=added, given=line.news()['added'])
        except SyncError as error:
            self.tell(door, phase='failed', added=added, error=str(error))
        except (OSError, ValueError, KeyError):
            self.tell(door, phase='failed', added=added, error='和另一台电脑的连接断了，请再同步一次。')

    def compare(self, theirs):
        if theirs != self.about:
            raise SyncError('两台电脑上的 Leaf 版本不同，请先都更新到最新版。')

    # -------------------------------------------------------------- the computer that takes the code

    def join(self, typed):
        end, secret = read_code(typed)
        shown = self.state.get('code')
        if shown and read_code(shown) == (end, secret):
            raise SyncError('这是这台电脑自己的同步码，请到另一台电脑上输入。')
        found = addresses()
        if not found:
            raise SyncError('这台电脑没有连上 Wi-Fi，连上后再试。')
        self.tell(None, phase='off')
        connection = self.reach([str(ipaddress.ip_address(start + end)) for start in dict.fromkeys(ipaddress.ip_address(address).packed[:2] for address in found)])
        with connection:
            try:
                line = Line(connection, secret, asking=True)
                line.send(self.about)
                theirs = json.loads(line.receive())
            except (OSError, ValueError) as error:
                raise SyncError('同步码不对或者已经过期，请看另一台电脑上现在显示的同步码。') from error
            self.compare(theirs)
            mine = self.export()
            try:
                connection.settimeout(180)
                line.send(mine)
                given = line.news()['added']
                theirs = line.receive(LARGE)
            except (OSError, KeyError) as error:
                raise SyncError('和另一台电脑的连接断了，请再同步一次。') from error
            try:
                added = self.merge(theirs)
            except Exception as error:
                self.last(line, {'error':self.explain(error)})
                raise
            self.last(line, {'added':added})
            return {'phase':'done', 'added':added, 'given':given}

    @staticmethod
    def last(line, message):
        try:
            line.send(message)
        except OSError:                    # both lists are saved; only the other window does not hear of it
            pass

    @staticmethod
    def reach(places):
        blocked = False
        for place in places:
            try:
                connection = socket.create_connection((place, PORT), timeout=4)
                connection.settimeout(10)
                return connection
            except OSError as error:
                blocked |= error.errno == errno.EHOSTUNREACH
        message = '连不上另一台电脑。请确认两台连着同一个 Wi-Fi，那边的同步码还在显示。'
        if blocked and sys.platform == 'darwin':
            message += '也请看一下“系统设置 → 隐私与安全性 → 本地网络”，那里要允许 Leaf。'
        raise SyncError(message + '还不行就反过来：在这台显示同步码，到那台输入。')
