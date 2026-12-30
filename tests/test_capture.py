"""Collecting words while reading: the card service, the browser link, the hotkey, books and WeRead."""
import io
import json
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error
import urllib.request
import zipfile

from helpers import TempData, app, collect, full_row
import book_formats
import books
import browser_link
import capture
import connections
import hotkey
import weread

SENTENCE = 'The house and its possessions were sold.'
PAGE = {'source':'Emma · Chapter I', 'url':'https://example.com/emma?utm_source=x&id=3#part'}


def lookup(word, **more):
    return app.capture_service.lookup({'word':word, **more})


class CardTests(TempData, unittest.TestCase):
    def test_a_new_word_is_saved_with_its_sentence_and_source(self):
        card = lookup('possessions')
        self.assertEqual((card['word'], card['saved']), ('possession', None))
        self.assertIn('复数', card['form'])
        self.assertTrue(card['gist'] and len(card['senses']) > 1 and all(sense['text'] for sense in card['senses']))
        saved = app.capture_service.save({'word':card['word'], 'sentence':SENTENCE, **PAGE})
        self.assertEqual((saved['new'], saved['saved']['sentences']), (True, [SENTENCE]))
        detail = app.card_detail(saved['saved']['id'], include_explanation=True)
        self.assertEqual([(e['context'], e['source'], e['url']) for e in detail['encounters']],
                         [(SENTENCE, PAGE['source'], 'https://example.com/emma?id=3')])
        # Nothing was asked: the reviews go by the core meaning, and the sheet can still choose one sense.
        self.assertIsNone(detail['study']['selected'])
        self.assertGreater(len(detail['study']['options']), 1)
        self.assertEqual(lookup('possessions')['saved']['sentences'], [SENTENCE])

    def test_undo_takes_a_new_word_out_again(self):
        saved = app.capture_service.save({'word':'reluctant', 'sentence':'He was reluctant to go.'})
        app.undo_collection(saved['undo'])
        self.assertIsNone(lookup('reluctant')['saved'])

    def test_a_studied_word_takes_a_new_sentence_and_keeps_its_schedule(self):
        saved = collect('bank')
        app.rate({'id':saved['id'], 'rating':3, 'version':saved['card_json']})
        before = full_row(saved['id'])
        self.assertEqual(lookup('bank')['saved']['sentences'], [])
        for _ in range(2):                                   # the same sentence is kept once
            answer = app.capture_service.save({'word':'bank', 'sentence':'We sat on the bank.', 'source':'Emma'})
        after = full_row(saved['id'])
        self.assertEqual((answer['new'], answer['undo'], answer['saved']['sentences']), (False, None, ['We sat on the bank.']))
        self.assertEqual((before['card_json'], before['due']), (after['card_json'], after['due']))

    def test_a_card_counts_as_a_lookup_of_the_collected_word(self):
        saved = collect('frenzy')
        lookup('frenzies')
        with app.connect() as db:
            rows = db.execute('SELECT card_id FROM study_lookups').fetchall()
        self.assertEqual([row[0] for row in rows], [saved['id']])

    def test_words_not_in_the_dictionary_and_possessives(self):
        self.assertFalse(lookup('qwrtzxv')['found'])
        self.assertEqual(lookup("neighbour's")['word'], 'neighbour')
        gently = lookup('gently')
        self.assertEqual((gently['word'], gently['base']['word']), ('gently', 'gentle'))
        self.assertEqual(lookup('possessions', exact=True)['word'], 'possessions')

    def test_passages_and_links_are_cleaned(self):
        self.assertEqual(capture.clean_passage('an extra-\r\nordinary\u00a0 day,\r\nindeed '), 'an extraordinary day, indeed')
        self.assertEqual(capture.clean_link('javascript:alert(1)'), '')
        self.assertEqual(capture.clean_link('https://a.b/c?x=1&utm_medium=y'), 'https://a.b/c?x=1')
        self.assertEqual(capture.clean_link('leaf:book/0123456789abcdef/3/41'), 'leaf:book/0123456789abcdef/3/41')

    def test_links_travel_in_a_backup(self):
        app.capture_service.save({'word':'reluctant', 'sentence':'He was reluctant.', **PAGE})
        payload = json.loads(json.dumps(app.export_backup(2)))
        app.validate_backup(payload)
        with app.connect() as db:
            db.execute('DELETE FROM source_links')
            capture.merge_links(db, payload['source_links'])
            self.assertEqual(capture.links(db), [{'source':PAGE['source'], 'url':'https://example.com/emma?id=3'}])
        payload['source_links'][0]['url'] = 'javascript:alert(1)'
        with self.assertRaises(ValueError):
            app.validate_backup(payload)


class ServerTests(TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.server = app.Server(('127.0.0.1', 0), app.Handler)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        super().tearDown()

    def post(self, path, data, token, origin=None):
        headers = {'Content-Type':'application/json', 'X-Leaf-Token':token, **({'Origin':origin} if origin else {})}
        request = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}/api/{path}', data=json.dumps(data).encode(), headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=20) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.load(error)

    def test_the_extension_reaches_the_card_routes_and_nothing_else(self):
        ours, other = browser_link.EXTENSION_ORIGIN, 'chrome-extension://' + 'a' * 32
        self.assertEqual(self.post('capture-lookup', {'word':'bank'}, app.CAPTURE_TOKEN, ours)[0], 200)
        for path, token, origin in (('capture-lookup', app.TOKEN, ours), ('capture-lookup', app.CAPTURE_TOKEN, other),
                                    ('capture-lookup', app.CAPTURE_TOKEN, 'https://evil.example'), ('capture-lookup', app.TOKEN, other),
                                    ('capture-lookup', app.CAPTURE_TOKEN, None), ('quit', app.CAPTURE_TOKEN, ours),
                                    ('settings', app.CAPTURE_TOKEN, ours), ('weread', app.CAPTURE_TOKEN, ours), ('capture-lookup', '', ours)):
            self.assertEqual(self.post(path, {}, token, origin)[0], 403, (path, origin))

    def test_disconnecting_ends_the_access_at_once(self):
        old = app.CAPTURE_TOKEN
        with mock.patch.object(browser_link, 'disconnect'), mock.patch.object(browser_link, 'registered', return_value=''):
            self.assertEqual(self.post('browser-link', {'on':False}, app.TOKEN)[0], 200)
        self.assertEqual(self.post('capture-lookup', {'word':'bank'}, old, browser_link.EXTENSION_ORIGIN)[0], 403)
        self.assertEqual(self.post('capture-lookup', {'word':'bank'}, app.CAPTURE_TOKEN, browser_link.EXTENSION_ORIGIN)[0], 200)

    def test_ping_records_the_extension(self):
        self.post('capture-ping', {'version':'1.0.0'}, app.CAPTURE_TOKEN, browser_link.EXTENSION_ORIGIN)
        self.assertEqual(app.connection_info()['browser']['seen']['version'], '1.0.0')
        self.post('capture-ping', {'version':'<b>'}, app.CAPTURE_TOKEN, browser_link.EXTENSION_ORIGIN)
        self.assertEqual(app.connection_info()['browser']['seen']['version'], '1.0.0')
        for browser in ('edge', 'chrome', 'netscape'):
            self.post('capture-ping', {'version':'1.2.5', 'browser':browser}, app.CAPTURE_TOKEN, browser_link.EXTENSION_ORIGIN)
        self.assertEqual(app.connection_info()['browser']['seen']['in'], {'edge':'1.2.5', 'chrome':'1.2.5'})

    def test_connecting_opens_the_guide_in_that_browser(self):
        with mock.patch.object(browser_link, 'browsers', return_value={'edge':'msedge.exe'}), mock.patch.object(browser_link, 'connect') as connect, \
             mock.patch.object(browser_link, 'open_page') as opened, mock.patch.object(app, '_server', self.server):
            self.assertEqual(self.post('browser-link', {'on':True, 'browser':'chrome'}, app.TOKEN)[0], 400)
            connect.assert_not_called()
            self.assertEqual(self.post('browser-link', {'on':True, 'browser':'edge'}, app.TOKEN)[0], 200)
        self.assertEqual(opened.call_args.args, ('edge', f'http://127.0.0.1:{self.server.server_port}/install?in=edge'))
        self.assertTrue((browser_link.extension_folder(app.DATA_DIR) / 'manifest.json').exists())

    def test_the_extension_can_send_a_page_and_a_file_to_the_shelf(self):
        words = ' '.join(['The clerk walked along the harbour and wondered about the tide.'] * 12)
        page = {'url':'https://example.com/story', 'html':f'<html><head><title>Tides</title></head><body><article><h1>Tides</h1><p>{words}</p><p>{words}</p></article></body></html>'}
        status, added = self.post('capture-page', page, app.CAPTURE_TOKEN, browser_link.EXTENSION_ORIGIN)
        self.assertEqual((status, added['title']), (200, 'Tides'))
        address = f'http://127.0.0.1:{self.server.server_port}/api/'
        for path, status in (('capture-file?name=story.txt', 200), ('book-import?name=story.txt', 403)):
            request = urllib.request.Request(address + path, data=words.encode(), headers={'X-Leaf-Token':app.CAPTURE_TOKEN, 'Origin':browser_link.EXTENSION_ORIGIN})
            try:
                with urllib.request.urlopen(request) as response:
                    self.assertEqual(response.status, status)
            except urllib.error.HTTPError as error:
                with error:
                    self.assertEqual(error.code, status)
        self.assertEqual({book['title'] for book in app.bookshelf.shelf()['books']}, {'Tides', 'story'})

    def test_the_small_window_waits_for_the_next_text(self):
        seen = self.post('capture-next', {}, app.TOKEN)[1]['id']
        threading.Timer(.2, app.inbox.put, ('two\nwords', 'Emma')).start()
        item = self.post('capture-next', {'after':seen}, app.TOKEN)[1]
        self.assertEqual((item['id'], item['text'], item['source']), (seen + 1, 'two words', 'Emma'))

    def test_an_uploaded_book_can_be_read(self):
        raw = 'Chapter 1\n\nThe first day.\n\nChapter 2\n\nThe second day.'.encode()
        request = urllib.request.Request(f'http://127.0.0.1:{self.server.server_port}/api/book-import?name=My%20days.txt', data=raw, headers={'X-Leaf-Token':app.TOKEN})
        with urllib.request.urlopen(request) as response:
            added = json.load(response)
        self.assertEqual((added['title'], added['new']), ('My days', True))
        with urllib.request.urlopen(f"http://127.0.0.1:{self.server.server_port}/api/book-chapter?id={added['id']}&n=1") as response:
            self.assertEqual([block['h'] for block in json.load(response)['blocks']], ['Chapter 2', 'The second day.'])


class PresenceTests(unittest.TestCase):
    def presence(self, **more):
        stopped = threading.Event()
        for name, value in (('GRACE', .1),):
            original = getattr(app.Presence, name)
            setattr(app.Presence, name, value)
            self.addCleanup(setattr, app.Presence, name, original)
        return app.Presence(stopped.set, **more), stopped

    def test_a_recent_card_keeps_leaf_running_after_the_window_closes(self):
        presence, stopped = self.presence()
        presence.update('a', 'open')
        presence.hold(60)
        presence.update('a', 'closed')
        self.assertFalse(stopped.wait(.4))
        presence.until = 0
        presence.update('a', 'open')
        presence.update('a', 'closed')
        self.assertTrue(stopped.wait(2))

    def test_the_hotkey_keeps_leaf_running(self):
        on = [True]
        presence, stopped = self.presence(resident=lambda: on[0])
        presence.update('a', 'open')
        presence.update('a', 'closed')
        self.assertFalse(stopped.wait(.4))
        on[0] = False
        presence.update('a', 'open')
        presence.update('a', 'closed')
        self.assertTrue(stopped.wait(2))


class BrowserLinkTests(unittest.TestCase):
    def test_messages(self):
        sink = io.BytesIO()
        browser_link.write_message(sink, {'type':'wake', 'word':'意思'})
        sink.seek(0)
        self.assertEqual(browser_link.read_message(sink), {'type':'wake', 'word':'意思'})
        self.assertIsNone(browser_link.read_message(sink))
        with self.assertRaises(ValueError):
            browser_link.read_message(io.BytesIO(struct.pack('=I', 10 ** 8)))

    def test_only_browser_calls_are_host_calls(self):
        self.assertTrue(browser_link.is_host_call([browser_link.EXTENSION_ORIGIN + '/', '--parent-window=0']))
        self.assertTrue(browser_link.is_host_call([r'C:\browser\com.leaf.dictionary.firefox.json', browser_link.FIREFOX_ID]), 'Firefox')
        self.assertFalse(browser_link.is_host_call(['--background', '--port', '49183']))

    def test_the_extension_has_the_id_leaf_trusts(self):
        import base64
        import hashlib
        manifest = json.loads((browser_link.EXTENSION_SOURCE / 'manifest.json').read_text(encoding='utf-8'))
        digest = hashlib.sha256(base64.b64decode(manifest['key'])).hexdigest()[:32]
        self.assertEqual(''.join(chr(97 + int(digit, 16)) for digit in digest), browser_link.EXTENSION_ID)

    def test_the_extension_is_kept_up_to_date_in_the_data_folder(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            self.assertEqual(browser_link.extension_version(folder), '')
            browser_link.install(folder)
            copy = browser_link.extension_folder(folder)
            for path in browser_link.EXTENSION_SOURCE.rglob('*'):
                if path.is_file():
                    self.assertEqual((copy / path.relative_to(browser_link.EXTENSION_SOURCE)).read_bytes(), path.read_bytes())
            self.assertRegex(browser_link.extension_version(folder), r'^\d+\.\d+\.\d+$')
            (copy / 'content.js').write_text('old', encoding='utf-8')
            browser_link.install(folder)
            self.assertNotEqual((copy / 'content.js').read_text(encoding='utf-8'), 'old')
            with mock.patch.object(browser_link, 'EXTENSION_SOURCE', folder / 'nothing'), self.assertRaises(ValueError):
                browser_link.install(folder)

    def test_firefox_gets_a_copy_in_its_own_words(self):
        with tempfile.TemporaryDirectory() as temp:
            folder = Path(temp)
            with mock.patch.object(browser_link, 'browsers', return_value={'edge':'x'}):
                browser_link.install(folder)
            self.assertFalse(browser_link.firefox_folder(folder).exists(), 'only where there is a Firefox')
            with mock.patch.object(browser_link, 'browsers', return_value={'firefox':'x'}):
                browser_link.install(folder)
            chrome, firefox = (json.loads((place / 'manifest.json').read_text(encoding='utf-8'))
                               for place in (browser_link.extension_folder(folder), browser_link.firefox_folder(folder)))
            names = [sorted(path.relative_to(place).as_posix() for path in place.rglob('*')) for place in (browser_link.extension_folder(folder), browser_link.firefox_folder(folder))]
            self.assertEqual(*names)
        self.assertEqual(firefox['background'], {'scripts':['background.js']})
        self.assertEqual(firefox['browser_specific_settings']['gecko']['id'], browser_link.FIREFOX_ID)
        self.assertNotIn('upgrade-insecure-requests', firefox['content_security_policy']['extension_pages'])
        self.assertFalse({'key', 'minimum_chrome_version'} & set(firefox))
        for same in ('version', 'permissions', 'host_permissions', 'content_scripts', 'commands'):
            self.assertEqual(firefox[same], chrome[same])

    def test_who_may_use_the_key_of_the_extension(self):
        for origin in (browser_link.EXTENSION_ORIGIN, 'moz-extension://0a1b2c3d-1111-2222-3333-0123456789ab'):
            self.assertTrue(browser_link.from_extension(origin), origin)
        for origin in (None, '', 'https://example.com', 'chrome-extension://' + 'a' * 32, 'moz-extension://example.com', 'moz-extension://0a1b2c3d-1111-2222-3333-0123456789ab.example.com', 'null'):
            self.assertFalse(browser_link.from_extension(origin), origin)

    def test_every_browser_can_be_found_and_has_its_guide(self):
        guide = (Path(browser_link.BUNDLE) / 'web' / 'install.js').read_text(encoding='utf-8')
        for ident, browser in browser_link.BROWSERS.items():
            self.assertRegex(guide, rf"\b{ident}: \['{browser.name}', '[a-z]+:")
            self.assertTrue(browser.app and browser.support, ident)
            self.assertEqual(bool(browser.program), bool(browser.registry), ident)
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(Path, 'home', return_value=Path(temp)), mock.patch.object(browser_link.sys, 'platform', 'darwin'):
            for browser in browser_link.BROWSERS.values():
                (Path(temp) / 'Applications' / browser.app).mkdir(parents=True)
            self.assertEqual(set(browser_link.browsers()), set(browser_link.BROWSERS))
            browser_link.connect(Path(temp) / 'data', 49183)
            manifests = {path.parent.parent.relative_to(Path(temp) / 'Library' / 'Application Support').as_posix():json.loads(path.read_text(encoding='utf-8'))
                         for path in Path(temp).rglob('com.leaf.dictionary.json')}
            self.assertEqual(set(manifests), {browser.support for browser in browser_link.BROWSERS.values()})
            self.assertEqual({name for name, manifest in manifests.items() if 'allowed_extensions' in manifest}, {'Mozilla'})
            browser_link.disconnect(Path(temp) / 'data')
            self.assertFalse(list(Path(temp).rglob('com.leaf.dictionary.json')))

    @unittest.skipUnless(sys.platform == 'win32', 'registry')
    def test_connect_and_disconnect(self):
        import winreg
        root = r'Software\LeafTests'
        places = {ident:browser._replace(registry=root + '\\' + ('Mozilla' if ident == 'firefox' else 'Chrome')) for ident, browser in browser_link.BROWSERS.items()}
        self.addCleanup(lambda: [winreg.DeleteKey(winreg.HKEY_CURRENT_USER, path) for path in (root + r'\Mozilla', root + r'\Chrome', root)])
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(browser_link, 'BROWSERS', places), \
                mock.patch.object(browser_link, 'browsers', return_value={'firefox':'firefox.exe', 'brave':'brave.exe'}):
            folder = Path(temp)
            self.assertEqual(browser_link.registered(folder), '')
            browser_link.connect(folder, 49183)
            firefox = json.loads(Path(browser_link._registry_value(root + r'\Mozilla')).read_text(encoding='utf-8'))
            self.assertEqual((firefox['allowed_extensions'], firefox['name']), ([browser_link.FIREFOX_ID], 'com.leaf.dictionary'))
            self.assertNotIn('allowed_origins', firefox)
            program = browser_link.registered(folder)
            self.assertTrue(program.endswith('leaf-host.bat') and Path(program).exists())
            manifest = json.loads((folder / 'browser' / 'com.leaf.dictionary.json').read_text(encoding='utf-8'))
            self.assertEqual(manifest['allowed_origins'], [browser_link.EXTENSION_ORIGIN + '/'])
            browser_link.disconnect(folder)
            self.assertEqual(browser_link.registered(folder), '')

    @unittest.skipIf(sys.platform == 'win32', 'the manifest folders of macOS')
    def test_connect_on_a_mac(self):
        with tempfile.TemporaryDirectory() as temp, mock.patch.object(Path, 'home', return_value=Path(temp)):
            browser_link.connect(Path(temp) / 'data', 49183)
            self.assertTrue(browser_link.registered(Path(temp) / 'data').endswith('leaf-host.sh'))
            browser_link.disconnect(Path(temp) / 'data')
            self.assertEqual(browser_link.registered(Path(temp) / 'data'), '')


class ConnectionTests(unittest.TestCase):
    def test_a_secret_is_not_stored_as_text(self):
        with tempfile.TemporaryDirectory() as temp:
            connections.change(Path(temp), weread_key=connections.protect('wrk-secret-123'), other=1)
            self.assertNotIn('secret', connections.settings_file(Path(temp)).read_text(encoding='utf-8'))
            self.assertEqual(connections.reveal(connections.read(Path(temp))['weread_key']), 'wrk-secret-123')
            connections.change(Path(temp), weread_key=None)
            self.assertEqual(connections.read(Path(temp)), {'other':1})
        self.assertEqual(connections.reveal('dpapi:bm90IG91cnM='), '')
        for stored in ('keychain:0123456789abcdef', 'keychain:', 'keychain:a -w b'):
            self.assertEqual(connections.reveal(stored), '')
        self.assertEqual(connections.reveal(''), '')


    @unittest.skipUnless(sys.platform == 'darwin', 'the keychain of a Mac')
    def test_a_mac_keeps_the_secret_in_a_keychain(self):
        with tempfile.TemporaryDirectory() as temp:
            chain = str(Path(temp) / 'a test.keychain')
            subprocess.run(['security', 'create-keychain', '-p', 'test', chain], check=True)
            self.addCleanup(subprocess.run, ['security', 'delete-keychain', chain], capture_output=True)
            with mock.patch.object(connections, '_keychain', connections.use_keychain), mock.patch.object(connections, 'KEYCHAIN', (chain,)):
                stored = connections.protect('wrk-secret-123')
                self.assertRegex(stored, r'^keychain:[0-9a-f]{16}$')
                self.assertEqual(connections.reveal(stored), 'wrk-secret-123')
                connections.forget(stored)
                self.assertEqual(connections.reveal(stored), '')
                with mock.patch.object(connections.subprocess, 'run', side_effect=OSError), self.assertRaisesRegex(ValueError, '钥匙串'):
                    connections.protect('wrk-secret-123')
            subprocess.run(['security', 'delete-keychain', chain], check=True)

    def test_settings_survive_being_read_while_they_change(self):
        """Windows refuses to replace a file that is open: a change got lost, or was built on nothing and dropped the rest."""
        with tempfile.TemporaryDirectory() as temp:
            folder, going, empty = Path(temp), threading.Event(), []
            connections.change(folder, weread_key='kept')
            def outside():                                  # another program, without Leaf's lock
                while not going.is_set():
                    try:
                        connections.settings_file(folder).read_bytes()
                    except PermissionError:
                        pass
                    going.wait(.002)
            readers = [threading.Thread(target=outside), threading.Thread(target=lambda: [connections.read(folder) or empty.append(1) for _ in range(400)])]
            for reader in readers:
                reader.start()
            for number in range(60):
                connections.change(folder, number=number)
            going.set()
            for reader in readers:
                reader.join()
            self.assertEqual((connections.read(folder), empty), ({'weread_key':'kept', 'number':59}, []))
            with mock.patch.object(connections, '_patiently', side_effect=PermissionError), self.assertRaises(PermissionError):
                connections.change(folder, number=60)       # unreadable: nothing is written over it
            self.assertEqual(connections.read(folder)['weread_key'], 'kept')


class HotkeyTests(TempData, unittest.TestCase):
    def test_titles(self):
        for title, expected in (('Emma.pdf - WPS Office', 'Emma'), ('News - The Guardian - 个人 - Microsoft\u200b Edge', 'News - The Guardian'),
                                ('*notes.txt - 记事本', 'notes'), ('', '')):
            self.assertEqual(hotkey.clean_title(title), expected)

    def test_bad_choices_are_refused(self):
        for data in ({'on':'yes'}, {'key':'ctrl+c'}):
            with self.assertRaises(ValueError):
                app.change_hotkey(data)
        for data in ({'login':1}, {'stay':'yes'}, {}, {'other':True}):
            with self.assertRaises(ValueError):
                app.change_background(data)

    @unittest.skipUnless(hotkey.AVAILABLE, 'Windows only')
    def test_the_icon_beside_the_clock_has_a_picture_for_every_scale(self):
        ico = (app.BUNDLE / 'icons' / 'leaf.ico').read_bytes()
        for side, taken in ((16, 16), (20, 20), (24, 24), (30, 32), (32, 32), (40, 40), (56, 64), (400, 256)):
            picture = hotkey.icon_picture(ico, side)
            self.assertEqual((picture[:4], int.from_bytes(picture[16:20], 'big')), (b'\x89PNG', taken))
            icon = hotkey.user32.CreateIconFromResourceEx(picture, len(picture), True, 0x00030000, side, side, 0)
            self.assertTrue(icon)

    @unittest.skipUnless(hotkey.AVAILABLE, 'Windows only')
    def test_the_window_stays_on_the_screen(self):
        for pointer in ((10, 10), (1900, 1060), (960, 540), (-1900, 500)):
            area = (-1920, 0, 0, 1040) if pointer[0] < 0 else (0, 0, 1920, 1040)
            x, y, width, height = hotkey.place(area, pointer, (460, 660))
            self.assertTrue(area[0] <= x and x + width <= area[2] and area[1] <= y and y + height <= area[3], pointer)
            self.assertFalse(x < pointer[0] < x + width, 'not over the word')

    @unittest.skipUnless(hotkey.AVAILABLE, 'Windows only')
    def test_the_clipboard_comes_back_as_it_was(self):
        """In a window station of its own, so the clipboard of whoever runs the tests is not touched."""
        code = '''
import ctypes, sys
sys.path.insert(0, sys.argv[1])
import hotkey as h
user = ctypes.WinDLL('user32', use_last_error=True)
user.CreateWindowStationW.restype = ctypes.c_void_p
user.SetProcessWindowStation.argtypes = [ctypes.c_void_p]
station = user.CreateWindowStationW(None, 0, 0x37F, None)
if not station or not user.SetProcessWindowStation(station):
    print('SKIP'); raise SystemExit
html = h.user32.RegisterClipboardFormatW('HTML Format')
before = [(13, 'old 文字\\0'.encode('utf-16-le')), (html, b'<b>old</b>')]
h.restore_clipboard(before)
kept = h.save_clipboard()
with h.Clipboard() as board:
    h.user32.EmptyClipboard(); board.put(13, 'selected\\0'.encode('utf-16-le'))
with h.Clipboard() as board:
    assert board.text() == 'selected'
h.restore_clipboard(kept)
with h.Clipboard() as board:
    assert board.text() == 'old 文字', board.text()
    assert board.data(html).rstrip(b'\\0') == b'<b>old</b>'
h.restore_clipboard([])
with h.Clipboard() as board:
    assert board.formats() == []
print('OK')
'''
        import subprocess
        done = subprocess.run([sys.executable, '-X', 'utf8', '-c', code, str(Path(hotkey.__file__).parent)], capture_output=True, text=True, timeout=30)
        if done.stdout.strip() == 'SKIP':
            self.skipTest('no separate window station here')
        self.assertEqual(done.stdout.strip(), 'OK', done.stderr)


def epub(*, encrypted=False, broken=False):
    """A small EPUB 3 with a nav, a picture, an inline footnote and markup that must not reach the page."""
    target = io.BytesIO()
    with zipfile.ZipFile(target, 'w') as book:
        book.writestr('mimetype', 'application/epub+zip')
        book.writestr('META-INF/container.xml', '<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OPS/book.opf"/></rootfiles></container>')
        if encrypted:
            book.writestr('META-INF/encryption.xml', '<encryption xmlns:e="http://www.w3.org/2001/04/xmlenc#"><e:EncryptedData><e:CipherData><e:CipherReference URI="OPS/text/one%20a.xhtml"/></e:CipherData></e:EncryptedData></encryption>')
        book.writestr('OPS/book.opf', '''<package xmlns="http://www.idpf.org/2007/opf" xmlns:dc="http://purl.org/dc/elements/1.1/"><metadata><dc:title>A Small  Book</dc:title><dc:creator>Jane Doe</dc:creator></metadata>
<manifest><item id="n" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="a" href="text/one%20a.xhtml" media-type="application/xhtml+xml"/><item id="b" href="text/two.xhtml" media-type="application/xhtml+xml"/><item id="p" href="pic/x.png" media-type="image/png"/></manifest>
<spine><itemref idref="a"/><itemref idref="b"/><itemref idref="missing"/></spine></package>''')
        book.writestr('OPS/nav.xhtml', '''<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><body><nav epub:type="toc"><ol><li><a href="text/one%20a.xhtml">One</a><ol><li><a href="text/one%20a.xhtml#mid">Middle</a></li></ol></li><li><a href="text/two.xhtml">Two</a></li></ol></nav></body></html>''')
        book.writestr('OPS/text/one a.xhtml', '''<?xml version="1.0" encoding="utf-8"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>no</title><style>p{}</style></head><body onload="x()">
<h1>One</h1><p>He said <i>no</i>,
 <b onclick="x()">twice</b> &amp; left &lt;script&gt;.</p><script>alert(1)</script><p id="mid">Line<br/>two</p><div><img src="../pic/x.png" alt="a &quot;map&quot;"/></div><p>&#160;</p><blockquote><p>Quoted.</p></blockquote></body></html>''')
        if not broken:
            book.writestr('OPS/text/two.xhtml', '<html><body><p>Second.</p></body></html>')
        book.writestr('OPS/pic/x.png', b'\x89PNG picture')
    return target.getvalue()


class BookTests(TempData, unittest.TestCase):
    def add(self, raw, name):
        return app.bookshelf.add(io.BytesIO(raw), len(raw), name)

    def files(self):
        return sorted(path.suffix for path in (app.DATA_DIR / 'books').iterdir())

    def test_an_epub_becomes_plain_blocks(self):
        added = self.add(epub(), 'x.epub')
        book, first = app.bookshelf.open(added['id']), app.bookshelf.chapter(added['id'], 0)
        self.assertEqual((book['title'], book['author'], len(book['sizes']), book['place']), ('A Small Book', 'Jane Doe', 2, {'n':0, 'block':0, 'share':0}))
        self.assertEqual([(e['title'], e['n'], e['block'], e['depth']) for e in book['toc']], [('One', 0, 0, 0), ('Middle', 0, 2, 1), ('Two', 1, 0, 0)])
        self.assertEqual(first['blocks'], [
            {'k':'h1', 'h':'One'}, {'k':'p', 'h':'He said <em>no</em>, <strong>twice</strong> &amp; left &lt;script&gt;.'},
            {'k':'p', 'h':'Line<br>two'}, {'k':'img', 'src':'OPS/pic/x.png', 'alt':'a "map"'}, {'k':'quote', 'h':'Quoted.'}])
        self.assertEqual(app.bookshelf.image(added['id'], 'OPS/pic/x.png'), (b'\x89PNG picture', 'image/png'))
        for path in ('OPS/book.opf', '../../learning.sqlite3', 'OPS/pic/none.png'):
            with self.assertRaises(ValueError):
                app.bookshelf.image(added['id'], path)

    def test_the_place_is_kept_and_the_book_can_go(self):
        raw = epub()                              # one file: a zip made two seconds later differs in its dates
        added = self.add(raw, 'x.epub')
        app.bookshelf.place({'id':added['id'], 'n':1, 'block':0, 'share':1, 'seconds':120, 'characters':1500})
        self.assertFalse(self.add(raw, 'again.epub')['new'])
        self.assertEqual(app.bookshelf.open(added['id'])['place']['n'], 1)
        shelf = app.bookshelf.shelf()
        self.assertEqual((shelf['books'][0]['share'], shelf['books'][0]['minutes'], shelf['days'][-1]['minutes']), (1, 2, 2))
        app.bookshelf.mark({'book':added['id'], 'n':0, 'block':1, 'start':3, 'last':1, 'stop':7, 'text':'said'})
        self.assertEqual(app.bookshelf.delete({'id':added['id']})['books'], [])
        self.assertEqual(self.files(), [])
        # The same file finds its highlights again.
        self.assertEqual([mark['text'] for mark in app.bookshelf.open(self.add(raw, 'back.epub')['id'])['marks']], ['said'])

    def test_all_highlights_in_one_place(self):
        raw = epub()
        ident = self.add(raw, 'x.epub')['id']
        self.assertEqual(app.bookshelf.all_marks(), {'books':[]})
        first = app.bookshelf.mark({'book':ident, 'n':0, 'block':1, 'start':3, 'last':1, 'stop':7, 'text':'said', 'color':'blue'})['id']
        app.bookshelf.mark({'book':ident, 'n':1, 'block':0, 'start':0, 'last':0, 'stop':6, 'text':'Second', 'color':'pink', 'note':'why'})
        book = app.bookshelf.all_marks()['books'][0]
        self.assertEqual((book['title'], book['here'], [(mark['text'], mark['chapter'], mark['note']) for mark in book['marks']]),
                         ('A Small Book', True, [('said', 'One', ''), ('Second', 'Two', 'why')]))
        # Drawing on takes the place of the older highlight, in this book only.
        other = app.bookshelf.add_text({'title':'Other', 'text':'A short text to read, and nothing more than that.'})['id']
        kept = app.bookshelf.mark({'book':other, 'n':0, 'block':0, 'start':0, 'last':0, 'stop':7, 'text':'A short'})['id']
        app.bookshelf.mark({'book':ident, 'n':0, 'block':1, 'start':0, 'last':1, 'stop':10, 'text':'He said no', 'color':'purple', 'replaces':[first, kept]})
        self.assertEqual([[mark['text'] for mark in book['marks']] for book in app.bookshelf.all_marks()['books']], [['He said no', 'Second'], ['A short']])
        for wrong in ('x', [1], ['x'] * 1001):
            with self.assertRaises(ValueError):
                app.bookshelf.mark({'book':ident, 'n':0, 'block':1, 'start':0, 'last':1, 'stop':10, 'text':'no', 'replaces':wrong})
        # A book taken off the shelf keeps its name here, also after a backup and restore; a highlight is never a word looked up.
        self.assertEqual(app.bookshelf.delete({'id':ident})['marks'], 3)
        with app.connect() as db:
            data = books.export(db)
            books.validate(json.loads(json.dumps(data)))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM book_lookups').fetchone()[0], 0)
            db.execute('DELETE FROM book_titles')
            books.merge(db, data)
        gone = next(book for book in app.bookshelf.all_marks()['books'] if book['id'] == ident)
        self.assertEqual((gone['title'], gone['author'], gone['here'], gone['marks'][0]['chapter']), ('A Small Book', 'Jane Doe', False, ''))
        self.assertEqual(self.add(raw, 'back.epub')['id'], ident)
        self.assertTrue(next(book for book in app.bookshelf.all_marks()['books'] if book['id'] == ident)['here'])

    def test_what_cannot_be_read_says_why(self):
        for raw, name, reason in ((epub(encrypted=True), 'a.epub', 'DRM'), (b'PK\x03\x04 cut off', 'b.epub', '完整'), (b'x', 'c.pdf', '完整'), (b' \n ', 'd.txt', '没有文字')):
            with self.assertRaisesRegex(ValueError, reason):
                self.add(raw, name)
        self.assertEqual(self.files(), [])
        self.assertEqual(app.bookshelf.chapter(self.add(epub(broken=True), 'e.epub')['id'], 5)['n'], 0)

    def test_text_files(self):
        line = 'It was a bright cold day in April, and the clocks were strik-'
        wrapped = f'CHAPTER I.\n\n{line}\ning thirteen, while the wind outside was rising again.\n\nA second paragraph that is also long enough to be wrapped\nover two lines.\n\nChapter II\n\nEnd.'
        chapters = book_formats.text_chapters(wrapped)
        self.assertEqual([title for title, _ in chapters], ['CHAPTER I.', 'Chapter II'])
        self.assertEqual(len(chapters[0][1]), 3)
        self.assertEqual(book_formats.decode_text('第一章 你好'.encode('gb18030')), '第一章 你好')
        self.assertEqual([block['h'] for _, blocks in book_formats.text_chapters('one <b>\ntwo') for block in blocks], ['one &lt;b&gt;', 'two'])

    def test_a_book_from_the_first_reader_is_read_again(self):
        added = self.add(epub(), 'x.epub')
        app.bookshelf.pack(added['id']).unlink()
        with app.connect() as db:      # as Leaf 1.7.0 kept it: three parts, nothing beside the file
            db.execute('UPDATE books SET meta=?,chapter=2,share=1 WHERE id=?', ('{"spine":["a","b","c"],"sizes":[30,5,10],"toc":[]}', added['id']))
        book = app.bookshelf.open(added['id'])
        self.assertEqual((len(book['sizes']), book['place']['n']), (2, 1))
        self.assertEqual(self.files(), ['.epub', '.pack'])

    def test_search_words_and_highlights(self):
        text = 'Chapter 1\n\nHe didn’t reach the meadow. The meadows were vexed.\n\nChapter 2\n\nA countenance & a “meadow”.'
        book = app.bookshelf.add_text({'text':text, 'title':'My text'})['id']
        hits = app.bookshelf.search(book, 'meadow')['hits']
        self.assertEqual([(hit['n'], hit['block'], hit['hit']) for hit in hits], [(0, 1, 'meadow'), (0, 1, 'meadow'), (1, 1, 'meadow')])
        self.assertEqual(hits[2]['after'], '”.')
        self.assertEqual(len(app.bookshelf.search(book, "didn't  reach")['hits']), 1)
        self.assertEqual(app.bookshelf.search(book, 'eadow')['hits'], [])
        card = collect('meadow', 'He reached the meadow.', 'My text · Chapter 1')
        with app.connect() as db:
            db.execute('INSERT INTO source_links VALUES(?,?)', ('My text · Chapter 1', f'leaf:book/{book}/0/1'))
        self.assertEqual([app.bookshelf.looked_up({'book':book, 'word':word, 'n':0, 'block':1})['times'] for word in ('vexed', 'vexed', 'meadow')], [1, 2, 1])
        words = app.bookshelf.words(book)
        self.assertEqual([(item['word'], item['n'], item['block']) for item in words['saved']], [('meadow', 0, 1)])
        self.assertEqual([(item['word'], item['times']) for item in words['looked']], [('vexed', 2)])
        self.assertTrue(words['looked'][0]['gloss'] and words['saved'][0]['gloss'])
        self.assertEqual(app.bookshelf.shelf()['met'], {'book':book, 'count':1})      # looked up today and not collected
        with app.connect() as db:
            db.execute("UPDATE book_lookups SET created='2020-01-01T00:00:00+00:00'")
        self.assertIsNone(app.bookshelf.shelf()['met'])
        found = app.bookshelf.text_words({'words':['Meadows', 'the', 'countenance', 'houses', 'xqzv']})
        self.assertEqual(found['saved'], {'meadows':[card['id'], 'meadow', 0]})
        self.assertEqual({'countenance'} <= set(found['hints']), True)
        self.assertFalse({'the', 'houses', 'xqzv'} & set(found['hints']))
        for wrong in ({}, {'book':book, 'n':0, 'block':1, 'start':-1, 'last':1, 'stop':3, 'text':'x'}, {'book':'../x', 'n':0, 'block':1, 'start':1, 'last':1, 'stop':3, 'text':'x'}):
            with self.assertRaises(ValueError):
                app.bookshelf.mark(wrong)

    def test_the_reading_travels_in_a_backup(self):
        book = app.bookshelf.add_text({'text':'A short text to be read twice.', 'title':'Short'})['id']
        app.bookshelf.mark({'book':book, 'n':0, 'block':0, 'start':0, 'last':0, 'stop':7, 'text':'A short', 'note':'mine'})
        app.bookshelf.place({'id':book, 'n':0, 'block':0, 'share':.5, 'seconds':60, 'characters':30})
        raw = json.dumps(app.export_backup(2)).encode()
        with app.connect() as db:
            for table in books.TABLES:
                db.execute(f'DELETE FROM {table}')
        app.apply_backup({'token':app.preview_backup(raw)['token'], 'restore':True})
        self.assertEqual((app.bookshelf.marks(book)[0]['note'], app.bookshelf.shelf()['books'][0]['share']), ('mine', .5))
        data = json.loads(raw)
        data['reading']['books'][0]['kind'] = '../../x'
        with self.assertRaisesRegex(ValueError, '阅读记录'):
            app.preview_backup(json.dumps(data).encode())


class WeReadTests(TempData, unittest.TestCase):
    def setUp(self):
        super().setUp()
        self.calls = []
        pages = {None:{'books':[{'bookId':'1', 'noteCount':2, 'sort':9, 'book':{'title':'Emma', 'author':'Austen'}}, {'bookId':'2', 'noteCount':0, 'sort':8, 'book':{}}], 'hasMore':1},
                 8:{'books':[{'bookId':'3', 'noteCount':1, 'sort':1, 'book':{'title':'Dune'}}], 'hasMore':0}}

        def respond(call, timeout):
            body = json.loads(call.data)
            self.calls.append((call.full_url, call.headers['Authorization'], body))
            if call.headers['Authorization'] != 'Bearer wrk-abcdefgh12':
                raise urllib.error.HTTPError(call.full_url, 401, 'no', {}, io.BytesIO())
            data = pages[body.get('lastSort')] if body['api_name'] == '/user/notebooks' else {
                'chapters':[{'chapterUid':5, 'title':'Chapter 5'}],
                'updated':[{'bookmarkId':'x_1', 'chapterUid':5, 'markText':'handsome, clever,\nand rich', 'createTime':1},
                           {'bookmarkId':'x_2', 'chapterUid':6, 'markText':'vexed', 'createTime':2}, {'bookmarkId':'x_3', 'markText':'中文划线', 'createTime':3}]}
            return io.BytesIO(json.dumps(data).encode())
        patcher = mock.patch.object(weread.urllib.request, 'urlopen', respond)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_key_books_highlights_and_done(self):
        ask = app.weread_service.answer
        with self.assertRaises(ValueError):
            ask({'action':'books'})
        self.assertEqual(self.calls, [], 'nothing is asked without a key')
        with self.assertRaises(ValueError):
            ask({'action':'save-key', 'key':'hello'})
        with self.assertRaisesRegex(weread.Unavailable, 'Key'):
            ask({'action':'save-key', 'key':'wrk-wrongwrong'})
        self.assertFalse(app.connection_info()['weread']['key'])
        ask({'action':'save-key', 'key':'wrk-abcdefgh12'})
        self.assertTrue(app.connection_info()['weread']['key'])
        self.assertEqual([(b['id'], b['title'], b['count']) for b in ask({'action':'books'})['books']], [('1', 'Emma', 2), ('3', 'Dune', 1)])
        found = ask({'action':'highlights', 'book':'1'})
        self.assertEqual([(i['id'], i['text'], i['chapter'], i['done']) for i in found['items']],
                         [('x_2', 'vexed', '', False), ('x_1', 'handsome, clever, and rich', 'Chapter 5', False)])
        self.assertEqual(found['other'], 1)
        ask({'action':'done', 'ids':['x_1']})
        self.assertEqual([i['done'] for i in ask({'action':'highlights', 'book':'1'})['items']], [False, True])
        ask({'action':'done', 'ids':['x_1'], 'undo':True})
        self.assertFalse(any(i['done'] for i in ask({'action':'highlights', 'book':'1'})['items']))
        self.assertEqual({url for url, _, _ in self.calls}, {weread.GATEWAY})
        first = connections.read(app.DATA_DIR)['weread_key']
        ask({'action':'save-key', 'key':'wrk-abcdefgh12'})
        ask({'action':'forget-key'})
        self.assertFalse(app.connection_info()['weread']['key'])
        if sys.platform == 'darwin':
            self.assertEqual(connections.reveal(first), '', 'an older key does not stay in the keychain')

    def test_the_key_is_in_no_backup(self):
        app.weread_service.answer({'action':'save-key', 'key':'wrk-abcdefgh12'})
        self.assertNotIn('abcdefgh12', json.dumps(app.export_backup(2)))
        self.assertNotIn('abcdefgh12', json.dumps(app.connection_info()))


if __name__ == '__main__':
    unittest.main()
