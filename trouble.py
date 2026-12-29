"""What the owner reads when the collection cannot be used: what happened, that nothing is lost, and what to do.

Leaf never starts an empty collection where one has been. The daily copies are limited in number, so an
empty collection in use would push out the good ones within two weeks.
"""
from datetime import datetime
import errno
import html
import sqlite3

DATABASE = 'learning.sqlite3'


class Trouble(RuntimeError):
    """A cause Leaf has found itself: a title and the steps to take."""
    def __init__(self, title, steps):
        super().__init__(title)
        self.title, self.steps = title, steps


def newest_backup(folder):
    """The latest copy that opens and holds words, with its time and the number of words. Else None."""
    try:
        files = sorted((folder / 'backups').glob('*.sqlite3'), key=lambda file: file.stat().st_mtime, reverse=True)
    except OSError:
        return None
    for file in files:
        try:
            db = sqlite3.connect(file.resolve().as_uri() + '?mode=ro', uri=True)
            try:
                words = db.execute('SELECT COUNT(*) FROM cards').fetchone()[0]
            finally:
                db.close()
        except (OSError, sqlite3.Error):
            continue
        if words:
            return file, datetime.fromtimestamp(file.stat().st_mtime), words
    return None


def recovery(folder):
    found = newest_backup(folder)
    if not found:
        return ['没有找到可用的自动备份。如果导出过备份文件，可以把数据文件夹改名，重新打开 Leaf，再在“设置 → 数据与备份”里导入。',
                f'数据文件夹：{folder}']
    file, moment, words = found
    return [f'你的词还在。最近一份自动备份是 {moment.month} 月 {moment.day} 日 {moment:%H:%M} 的，有 {words} 个词：\n{file}',
            f'把数据文件夹里的 {DATABASE}、{DATABASE}-wal、{DATABASE}-shm 移到别处留着（没有的就跳过）。\n{folder}',
            f'把那份备份复制到数据文件夹，改名为 {DATABASE}。',
            '重新打开 Leaf。']


def check(folder):
    """Before the collection is opened: is it there at all?"""
    try:
        empty = (folder / DATABASE).stat().st_size == 0
        title = '学习数据文件是空的'
    except FileNotFoundError:
        empty, title = True, '找不到学习数据文件'
    if empty and newest_backup(folder):
        raise Trouble(title, recovery(folder) + ['想从头开始，就把数据文件夹里的 backups 改个名字，再打开 Leaf。'])


def newer():
    return Trouble('学习数据由较新的 Leaf 创建', ['请用新版 Leaf 打开。这个版本没有改动你的数据。'])


def cause(error):
    """'busy', 'disk_full', 'read_only', 'damaged' or '' for an error of the collection or the file system."""
    text = str(error).lower()
    if isinstance(error, sqlite3.Error):
        if 'locked' in text or 'busy' in text:
            return 'busy'
        if 'full' in text:
            return 'disk_full'
        if 'readonly' in text or 'unable to open' in text:
            return 'read_only'
        if 'malformed' in text or 'not a database' in text or 'integrity' in text:
            return 'damaged'
    if isinstance(error, OSError):
        if error.errno in (errno.ENOSPC, getattr(errno, 'EDQUOT', None)):
            return 'disk_full'
        if isinstance(error, PermissionError) or error.errno == errno.EROFS:
            return 'read_only'
    return ''


def explain(error, folder):
    """The title and the steps for an error that keeps Leaf from starting."""
    if isinstance(error, Trouble):
        return error.title, error.steps
    kind = cause(error)
    if kind == 'busy':
        return '学习数据正被另一个程序使用', ['常见的是同步或备份软件。等它忙完，再重新打开 Leaf。', f'数据文件夹：{folder}']
    if kind == 'disk_full':
        return '磁盘满了', ['腾出一些空间，再重新打开 Leaf。', f'数据文件夹：{folder}']
    if kind == 'read_only':
        return '数据文件夹不能写入', [f'请确认这个文件夹和里面的文件没有设为只读，你也有权限修改：\n{folder}', '然后重新打开 Leaf。']
    if kind == 'damaged':
        return '学习数据文件已损坏', recovery(folder)
    return '没有启动成功', ['请重新打开 Leaf。如果还是不行，重启电脑后再试。', f'你的数据没有改动，在这里：\n{folder}']


WHILE_SAVING = {
    'busy': '学习数据正被另一个程序使用，常见的是同步或备份软件。这次没有保存，请稍等再试。',
    'disk_full': '磁盘满了，这次没有保存。请腾出一些空间再试。',
    'read_only': '数据文件夹不能写入，这次没有保存。请检查文件夹是否只读。',
    'damaged': '学习数据文件可能已损坏，这次没有保存。请退出 Leaf 再打开，按提示恢复。',
}
WHILE_READING = {
    'busy': '学习数据正被另一个程序使用，常见的是同步或备份软件。请稍等再试。',
    'damaged': '学习数据文件可能已损坏。请退出 Leaf 再打开，按提示恢复。',
}


def page(title, steps):
    """The explanation for the window that is open already. It needs no script and no running service."""
    lines = ''.join('<li>' + '<br>'.join(f'<span>{html.escape(line)}</span>' for line in step.split('\n')) + '</li>' for step in steps)
    return ('<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
            '<title>Leaf 没有打开</title><link rel="icon" href="/favicon.svg"><link rel="stylesheet" href="/style.css"></head>'
            f'<body><main class="farewell trouble"><div><h1>{html.escape(title)}</h1><ol>{lines}</ol></div></main></body></html>').encode()
