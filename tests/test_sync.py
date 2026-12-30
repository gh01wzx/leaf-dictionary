"""Two word lists become one: the code, the sealed line, and two collections that meet."""
from contextlib import closing
from datetime import timedelta
import os
from pathlib import Path
import socket
import tempfile
import threading
import unittest
from unittest.mock import patch

import helpers
import app
import sync

REAL_ADDRESSES = sync.addresses


def free_port():
    with closing(socket.socket()) as probe:
        probe.bind(('127.0.0.1', 0))
        return probe.getsockname()[1]


class CodeTests(unittest.TestCase):
    def test_a_code_is_six_digits_and_says_where(self):
        for address in ('192.168.1.49', '10.20.255.0', '172.16.0.255'):
            for _ in range(50):
                code = sync.make_code(address)
                self.assertRegex(code, r'^[0-9]{3} [0-9]{3}$')
                last, digits = sync.read_code(code)
                self.assertEqual((str(last), digits), (address.split('.')[3], code.replace(' ', '')))
        self.assertGreater(len({sync.make_code('10.0.0.1') for _ in range(50)}), 40, 'a new secret every time')

    def test_a_code_may_be_typed_carelessly(self):
        code = sync.make_code('192.168.1.10')
        wide = ''.join(chr(ord(letter) + 0xFEE0) for letter in code if letter != ' ')
        for typed in (code.replace(' ', ''), code.replace(' ', '-'), f'  {code}\n', ' '.join(code), wide):
            self.assertEqual(sync.read_code(typed), sync.read_code(code), typed)

    def test_what_is_no_code_is_refused_before_anything_is_sent(self):
        for typed in ('', '12345', 'abcdef', '同步码', '999999', '12e456'):
            with self.assertRaisesRegex(sync.SyncError, '再输一遍'):
                sync.read_code(typed)
        with self.assertRaisesRegex(sync.SyncError, '也更新'):
            sync.read_code('04RH-MNK9-F323')

    def test_the_other_computer_is_looked_for_beside_this_one_first(self):
        near, wide = sync.places(9, ['192.168.70.20', '192.168.70.21', '10.0.0.5'])
        self.assertEqual(near, ['192.168.70.9', '10.0.0.9'])
        self.assertEqual(len(wide), 30)
        self.assertIn('192.168.68.9', wide, 'a network of a mesh router, 192.168.68.0/22')
        self.assertFalse(set(near) & set(wide))

    def test_the_group_is_a_safe_prime(self):
        for number in (sync.PRIME, sync.PRIME // 2):
            self.assertTrue(all(pow(base, number - 1, number) == 1 for base in (2, 3, 5, 7)))
        self.assertEqual(sync.PRIME.bit_length(), 2048)

    def test_only_addresses_of_a_network_at_home_count(self):
        for address in sync.addresses():
            self.assertRegex(address, r'^(192\.168|10|172)\.')


class LineTests(unittest.TestCase):
    def pair(self, one='123456', other='123456'):
        here, there = socket.socketpair()
        for end in (here, there):
            end.settimeout(5)
            self.addCleanup(end.close)
        made = {}
        thread = threading.Thread(target=lambda: made.update(there=sync.Line(there, other, asking=False)))
        thread.start()
        made['here'] = sync.Line(here, one, asking=True)
        thread.join()
        return made['here'], made['there']

    def test_both_directions_and_nothing_readable_on_the_way(self):
        here, there = self.pair()
        here.send(b'reluctant ' * 50)
        raw = there.connection.recv(4096, socket.MSG_PEEK)
        self.assertNotIn(b'reluctant', raw)
        self.assertEqual(there.receive(), b'reluctant ' * 50)
        there.send({'added':3})
        self.assertEqual(here.news(), {'added':3})
        here.send(b'')
        self.assertEqual(there.receive(), b'')

    def test_another_code_a_change_and_a_repetition_are_refused(self):
        here, there = self.pair(other='123457')
        here.send(b'words')
        with self.assertRaises(PermissionError):
            there.receive()
        here, there = self.pair()
        here.send(b'words')
        size = 4 + 5 + 32
        raw = there.take(size)
        for wrong in (raw[:4] + bytes([raw[4] ^ 1]) + raw[5:], raw[:-1] + bytes([raw[-1] ^ 1])):
            here.connection.sendall(wrong)
            with self.assertRaises(PermissionError):
                there.receive()
            there.seen = 0
        here.connection.sendall(raw + raw)
        self.assertEqual(there.receive(), b'words')
        with self.assertRaises(PermissionError):
            there.receive()

    def test_a_number_that_fixes_the_key_is_refused(self):
        for number in (0, 1, sync.PRIME - 1, sync.PRIME, sync.PRIME + 1):
            here, there = socket.socketpair()
            with here, there:
                here.sendall(sync.HELLO + number.to_bytes(256, 'big'))
                with self.assertRaises(PermissionError):
                    sync.Line(there, '123456', asking=False)

    def test_nothing_long_is_read_before_the_code_is_proven(self):
        here, there = self.pair()
        here.send(b'x' * (sync.SMALL + 1))
        with self.assertRaises(PermissionError):
            there.receive()


class TwoComputers(helpers.TempData, unittest.TestCase):
    """The Mac is the folder of TempData, Windows a second one; both live in this process, one at a time."""

    def setUp(self):
        super().setUp()
        self.mac = app.DATA_DIR
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.windows = Path(folder.name)
        self.turn = threading.RLock()
        self.on(self.windows, app.initialize)
        for name, value in (('addresses', lambda: ['127.0.0.1']), ('PORT', free_port())):
            patcher = patch.object(sync, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.here, self.there = self.computer(self.mac), self.computer(self.windows)
        self.addCleanup(self.there.answer, {'action':'cancel'})

    def tearDown(self):
        for folder in (self.mac, self.windows):         # Windows removes no folder with an open file in it
            for handler in app.request_logger(folder).handlers:
                handler.close()
        app.request_logger.cache_clear()
        super().tearDown()

    def on(self, folder, work, *arguments):
        with self.turn:
            before, app.DATA_DIR = app.DATA_DIR, folder
            try:
                return work(*arguments)
            finally:
                app.DATA_DIR = before

    def computer(self, folder, about=None):
        return sync.Sync(about or app.word_sync.about, lambda: self.on(folder, app.sync_export),
                         lambda raw: self.on(folder, app.sync_merge, raw), app.sync_explain)

    def words(self, folder):
        def read():
            with app.connect() as db:
                return {row['word']:dict(row) for row in db.execute('SELECT * FROM cards WHERE deleted_at IS NULL')}
        return self.on(folder, read)

    def learn(self, folder, word, rating, days_ago=0):
        def work():
            with patch('app.now', return_value=app.now() - timedelta(days=days_ago)):
                saved = helpers.collect(word, context=f'A sentence with {word}.', source='a book')
                app.rate({'id':saved['id'], 'rating':rating, 'version':saved['card_json']})
        self.on(folder, work)

    def last(self, computer, *phases):
        state = {'id':None}
        for _ in range(20):
            state = computer.answer({'action':'wait', 'seen':state['id']})
            if state['phase'] in phases:
                return state
        self.fail(state)

    def meet(self):
        code = self.there.answer({'action':'offer'})['code']
        result = self.here.answer({'action':'join', 'code':code})
        return result, self.last(self.there, 'done', 'failed')

    def test_both_get_the_words_of_the_other_and_keep_their_own_progress(self):
        self.learn(self.windows, 'reluctant', 3, days_ago=3)
        self.learn(self.windows, 'bank', 1, days_ago=2)
        self.on(self.windows, helpers.collect, 'subtle')
        self.learn(self.mac, 'bank', 3)
        self.on(self.mac, helpers.collect, 'field')
        self.on(self.windows, app.update_settings, {'daily_goal':77})
        windows, mac = self.words(self.windows), self.words(self.mac)

        result, shown = self.meet()
        self.assertEqual((result['added'], result['given']), (2, 1))
        self.assertEqual((shown['phase'], shown['added'], shown['given']), ('done', 1, 2))
        both = {'reluctant', 'bank', 'subtle', 'field'}
        after = {folder:self.words(folder) for folder in (self.windows, self.mac)}
        self.assertEqual([set(each) for each in after.values()], [both, both])
        schedule = lambda card: {name:card[name] for name in ('card_json', 'due', 'streak', 'spelled', 'meaning', 'context', 'created')}
        self.assertEqual(schedule(after[self.mac]['reluctant']), schedule(windows['reluctant']), 'its progress came with it')
        self.assertEqual(schedule(after[self.windows]['bank']), schedule(windows['bank']))
        self.assertEqual(schedule(after[self.mac]['bank']), schedule(mac['bank']))
        self.assertEqual(self.on(self.mac, app.get_settings)['daily_goal'], 30, 'settings stay')
        self.assertTrue(list((self.mac / 'backups').glob('before-import-*')) and list((self.windows / 'backups').glob('before-import-*')))

        result, shown = self.meet()
        self.assertEqual((result['added'], result['given'], shown['added'], shown['given']), (0, 0, 0, 0))
        self.assertEqual({folder:self.words(folder) for folder in after}, after, 'a second time changes nothing')

    @unittest.skipUnless(os.environ.get('CI'), 'opens a port in the network, and Windows would ask the owner about it')
    def test_through_the_real_address_of_this_computer(self):
        self.on(self.windows, helpers.collect, 'bank')
        with patch.object(sync, 'addresses', REAL_ADDRESSES):
            self.assertTrue(sync.addresses(), 'no address in the network was found')
            result, shown = self.meet()
        self.assertEqual((result['added'], shown['phase']), (1, 'done'))

    def test_progress_of_the_present_protocol_comes_along(self):
        self.learn(self.windows, 'reluctant', 3, days_ago=3)
        self.on(self.windows, app.study_service.next)
        def state():
            with app.connect() as db:
                return [tuple(row) for row in db.execute('SELECT c.word,c.due,s.spell_day,s.spell_stage,s.card_uuid FROM cards c JOIN study_state s ON s.card_id=c.id')]
        before = self.on(self.windows, state)
        self.assertEqual(len(before), 1)
        self.meet()
        self.on(self.mac, app.study_service.next)
        self.assertEqual(self.on(self.mac, state), before)

    def test_a_removed_word_stays_removed_and_is_not_counted(self):
        for folder in (self.windows, self.mac):
            self.on(folder, helpers.collect, 'bank')
        def remove():
            with app.collection_write() as db:
                db.execute('UPDATE cards SET deleted_at=? WHERE word=?', (app.now().isoformat(), 'bank'))
        self.on(self.mac, remove)
        result, _ = self.meet()
        self.assertEqual((result['added'], result['given']), (0, 0))
        self.assertEqual((set(self.words(self.mac)), set(self.words(self.windows))), (set(), {'bank'}))

    def test_books_and_highlights_stay_where_they_are(self):
        with patch.object(app.books, 'export', side_effect=lambda db: {'books':[]}):
            self.assertNotIn('reading', app.decode_backup(app.sync_export())[0])

    def test_a_wrong_code_changes_nothing_and_three_close_the_door(self):
        self.on(self.windows, helpers.collect, 'bank')
        code = self.there.answer({'action':'offer'})['code']
        digits = int(code.replace(' ', ''))
        for step in range(1, sync.GUESSES + 1):          # the same address, another secret
            wrong = digits // sync.SECRETS * sync.SECRETS + (digits + step) % sync.SECRETS
            with self.assertRaisesRegex(sync.SyncError, '同步码不对或者已经过期'):
                self.here.answer({'action':'join', 'code':f'{wrong:06d}'})
        self.assertEqual(self.last(self.there, 'over')['phase'], 'over')
        with self.assertRaisesRegex(sync.SyncError, '连不上'):
            self.here.answer({'action':'join', 'code':code})
        self.assertEqual(self.words(self.mac), {})

    def test_strangers_and_a_line_that_breaks_do_not_end_the_offer(self):
        self.on(self.windows, helpers.collect, 'bank')
        code = self.there.answer({'action':'offer'})['code']
        for greeting in (b'', b'GET / HTTP/1.1\r\nHost: leaf\r\n\r\n'):
            with closing(socket.create_connection(('127.0.0.1', sync.PORT), timeout=5)) as stranger:
                stranger.sendall(greeting)
        self.assertEqual(self.here.answer({'action':'join', 'code':code})['added'], 1)

    def test_a_code_is_gone_after_its_time_after_cancel_and_after_a_new_one(self):
        with patch.object(sync, 'OPEN', .2):
            self.there.answer({'action':'offer'})
            self.assertEqual(self.last(self.there, 'over')['phase'], 'over')
        first = self.there.answer({'action':'offer'})['code']
        second = self.there.answer({'action':'offer'})['code']
        with self.assertRaises(sync.SyncError):
            self.here.answer({'action':'join', 'code':first})
        self.assertEqual(self.here.answer({'action':'join', 'code':second})['added'], 0)
        third = self.there.answer({'action':'offer'})['code']
        self.assertEqual(self.there.answer({'action':'cancel'})['phase'], 'off')
        with self.assertRaisesRegex(sync.SyncError, '连不上'):
            self.here.answer({'action':'join', 'code':third})

    def test_its_own_code_another_version_and_no_network(self):
        code = self.there.answer({'action':'offer'})['code']
        with self.assertRaisesRegex(sync.SyncError, '自己的同步码'):
            self.there.answer({'action':'join', 'code':code})
        with self.assertRaisesRegex(sync.SyncError, '版本不同'):
            self.computer(self.mac, {**app.word_sync.about, 'schema':99}).answer({'action':'join', 'code':code})
        self.assertIn('版本不同', self.last(self.there, 'failed')['error'])
        with patch.object(sync, 'addresses', list):
            for data in ({'action':'offer'}, {'action':'join', 'code':code}):
                with self.assertRaisesRegex(sync.SyncError, 'Wi-Fi'):
                    self.here.answer(data)

    def test_a_side_that_cannot_save_tells_the_other(self):
        self.on(self.windows, helpers.collect, 'bank')
        self.on(self.mac, helpers.collect, 'field')
        def full(raw):
            raise app.BackupFailure('磁盘已满。')
        self.there.merge = full
        code = self.there.answer({'action':'offer'})['code']
        with self.assertRaisesRegex(sync.SyncError, '另一台电脑没能完成：磁盘已满'):
            self.here.answer({'action':'join', 'code':code})
        self.assertEqual(self.last(self.there, 'failed')['error'], '磁盘已满。')
        self.assertEqual(set(self.words(self.mac)), {'field'})
        self.there, self.here.merge = self.computer(self.windows), full
        code = self.there.answer({'action':'offer'})['code']
        with self.assertRaises(app.BackupFailure):
            self.here.answer({'action':'join', 'code':code})
        state = self.last(self.there, 'failed')
        self.assertEqual((state['added'], '磁盘已满' in state['error']), (1, True))


if __name__ == '__main__':
    unittest.main()
