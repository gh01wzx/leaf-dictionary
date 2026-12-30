"""Words from WeRead highlights (划线), through WeRead's own API and the learner's own key.

This is the only part of Leaf that uses the network, and only when the learner opens or
refreshes the highlights. The key is stored encrypted on this computer (connections.py) and
is never sent anywhere but i.weread.qq.com, shown, logged or put in a backup.
"""
import json
import re
import urllib.error
import urllib.request

import capture
import connections

GATEWAY = 'https://i.weread.qq.com/api/agent/gateway'
API_VERSION = '1.0.5'
PAGES, PAGE = 20, 100
KEY = re.compile(r'wrk-[A-Za-z0-9_-]{8,200}')


class Unavailable(Exception):
    pass


def initialize(db):
    # Additive: highlights the learner is done with.
    db.execute('CREATE TABLE IF NOT EXISTS weread_done(id TEXT PRIMARY KEY, day TEXT NOT NULL)')


def request(key, api_name, **parameters):
    body = json.dumps({'api_name':api_name, **parameters, 'skill_version':API_VERSION}).encode('utf-8')
    call = urllib.request.Request(GATEWAY, data=body, headers={'Authorization':'Bearer ' + key, 'Content-Type':'application/json'})
    try:
        with urllib.request.urlopen(call, timeout=25) as response:
            data = json.load(response)
    except urllib.error.HTTPError as error:
        if error.code in (401, 403):
            raise Unavailable('微信读书不接受这个 Key，可能已经失效，请重新填写。') from None
        raise Unavailable(f'微信读书暂时没有响应（{error.code}），请稍后再试。') from None
    except (OSError, ValueError):   # no network, timeout, not JSON; the cause may name the address, not the key
        raise Unavailable('连不上微信读书，请检查网络后再试。') from None
    if not isinstance(data, dict):
        raise Unavailable('微信读书返回的内容看不懂，请稍后再试。')
    code = data.get('errcode') or data.get('errCode') or 0
    if code:
        if code in (-2010, -2012, -2013, 401):
            raise Unavailable('微信读书不接受这个 Key，可能已经失效，请重新填写。')
        raise Unavailable(f'微信读书没有给出内容（{code}），请稍后再试。')
    return data


class Highlights:
    def __init__(self, app):
        self.app = app

    def key(self):
        return connections.reveal(connections.read(self.app.DATA_DIR).get('weread_key', ''))

    def answer(self, data):
        action = {'save-key':self.save_key, 'forget-key':self.forget_key, 'books':self.books,
                  'highlights':self.highlights, 'done':self.done}.get(data.get('action'))
        if not action:
            raise ValueError('微信读书的操作无效。')
        return action(data)

    def save_key(self, data):
        key = self.app.text_field(data, 'key', 300)
        if not KEY.fullmatch(key):
            raise ValueError('Key 的格式不对。它以 wrk- 开头，请完整复制。')
        request(key, '/user/notebooks', count=1)    # a wrong key is reported now, not at the first use
        self._keep(connections.protect(key))
        return {'key':True}

    def forget_key(self, _data):
        self._keep(None)
        return {'key':False}

    def _keep(self, stored):
        before = connections.read(self.app.DATA_DIR).get('weread_key')
        connections.change(self.app.DATA_DIR, weread_key=stored)
        connections.forget(before)

    def ask(self, api_name, **parameters):
        key = self.key()
        if not key:
            raise ValueError('请先在设置里填写微信读书的 Key。')
        return request(key, api_name, **parameters)

    def books(self, _data):
        """Books that have highlights, the most recently highlighted first."""
        found, after = [], {}
        for _ in range(PAGES):
            page = self.ask('/user/notebooks', count=PAGE, **after)
            rows = page.get('books') or []
            for row in rows:
                book = row.get('book') or {}
                if row.get('noteCount') and row.get('bookId'):
                    found.append({'id':str(row['bookId']), 'title':str(book.get('title') or '未命名')[:160],
                                  'author':str(book.get('author') or '')[:160], 'count':int(row['noteCount'])})
            if not page.get('hasMore') or not rows or rows[-1].get('sort') is None:
                break
            after = {'lastSort':rows[-1]['sort']}
        return {'books':found}

    def highlights(self, data):
        """The English highlights of one book, newest first, with their chapters."""
        page = self.ask('/book/bookmarklist', bookId=self.app.text_field(data, 'book', 80))
        chapters = {row.get('chapterUid'):str(row.get('title') or '') for row in page.get('chapters') or []}
        rows = [row for row in page.get('updated') or [] if row.get('bookmarkId') and str(row.get('markText') or '').strip()]
        english = [row for row in rows if len(re.findall('[A-Za-z]', str(row['markText']))) >= 2]
        with self.app.connect() as db:
            done = {row[0] for row in db.execute('SELECT id FROM weread_done')}
        items = [{'id':str(row['bookmarkId']), 'text':self.passage(str(row['markText'])), 'chapter':chapters.get(row.get('chapterUid'), '')[:120],
                  'time':int(row.get('createTime') or 0), 'done':str(row['bookmarkId']) in done} for row in english]
        items.sort(key=lambda item: -item['time'])
        return {'items':items, 'other':len(rows) - len(english)}

    def passage(self, text):
        return capture.clean_passage(text)[:3000]

    def done(self, data):
        """Mark highlights as dealt with, or bring them back."""
        ids = data.get('ids')
        if not isinstance(ids, list) or len(ids) > 5000 or not all(isinstance(item, str) and 0 < len(item) <= 200 for item in ids):
            raise ValueError('划线编号格式不正确。')
        day = self.app.study_day(self.app.now()).isoformat()
        with self.app.connect() as db:
            if data.get('undo') is True:
                db.executemany('DELETE FROM weread_done WHERE id=?', [(item,) for item in ids])
            else:
                db.executemany('INSERT OR IGNORE INTO weread_done VALUES(?,?)', [(item, day) for item in ids])
        return {'ok':True}
