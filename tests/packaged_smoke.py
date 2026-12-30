"""Exercise the normal HTTP routes against disposable local data."""
import argparse
import gzip
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time
import urllib.request
from uuid import uuid4
import io
import wave

ROOT = Path(__file__).resolve().parents[1]
BASE = 'http://127.0.0.1:49186'

def ask_host(program, temp):
    """What the browser does for the extension: start the program with pipes and ask it for a running Leaf."""
    link = '49187'
    sys.path.insert(0, str(ROOT / 'server'))
    import browser_link
    host = subprocess.Popen([*program, browser_link.EXTENSION_ORIGIN + '/', '--parent-window=0', '--port', link, '--data-dir', temp],
                            stdin=subprocess.PIPE, stdout=subprocess.PIPE)
    try:
        browser_link.write_message(host.stdin, {'type':'wake'})
        started = time.monotonic()
        answer = browser_link.read_message(host.stdout)
        assert answer['ok'] and str(answer['port']) == link, answer.get('error')
        host.stdin.close()
        assert host.wait(timeout=15) == 0
        base = f'http://127.0.0.1:{link}'
        # The server has to live on after the host that started it is gone.
        time.sleep(1)
        body = json.dumps({'word':'possessions'}).encode()
        headers = {'Content-Type':'application/json', 'X-Leaf-Token':answer['token'], 'Origin':browser_link.EXTENSION_ORIGIN}
        with urllib.request.urlopen(urllib.request.Request(base + '/api/capture-lookup', data=body, headers=headers), timeout=60) as response:
            card = json.load(response)
        assert card['word'] == 'possession' and len(card['senses']) > 1 and card['gist']
        with urllib.request.urlopen(base + '/capture') as response:
            page = response.read().decode()
        assert '<title>Leaf 查词</title>' in page
        print(f'Browser link PASS (cold start {time.monotonic() - started - 1:.1f} s)')
        token = re.search(r'name="leaf-token" content="([^"]+)"', page)[1]
        urllib.request.urlopen(urllib.request.Request(base + '/api/quit', data=b'{}', headers={'Content-Type':'application/json', 'X-Leaf-Token':token}), timeout=20).close()
        for _ in range(60):
            if not (Path(temp) / 'instance.json').exists():
                break
            time.sleep(.2)
        time.sleep(1)
    finally:
        if host.poll() is None:
            host.kill()
        host.stdout.close()

def check_bundle(program):
    """The extension is used only when the owner connects a browser, so look for it inside the program."""
    if sys.platform == 'win32':
        from PyInstaller.archive.readers import CArchiveReader
        names = {name.replace('\\', '/') for name in CArchiveReader(str(program)).toc}
    else:
        inside = program.parents[1] / 'Resources'
        names = {path.relative_to(inside).as_posix() for path in inside.rglob('*')}
    for path in (ROOT / 'extension').rglob('*'):
        assert path.is_dir() or path.relative_to(ROOT).as_posix() in names, path
    print('Browser extension bundled')

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', action='store_true')
    parser.add_argument('--allow-missing-voice', action='store_true')
    parser.add_argument('--program', type=Path, help='a program somewhere else, such as an unpacked download')
    args = parser.parse_args()
    expected_version = re.search(r"^VERSION = '([^']+)'", (ROOT / 'server' / 'app.py').read_text(encoding='utf-8'), re.M)[1]
    with tempfile.TemporaryDirectory(prefix='leaf-packaged-') as temp:
        packaged = args.program or (ROOT / 'Leaf.app' / 'Contents' / 'MacOS' / 'Leaf' if sys.platform == 'darwin' else ROOT / 'Leaf.exe')
        program = [sys.executable, str(ROOT / 'server' / 'app.py')] if args.source else [str(packaged)]
        process = subprocess.Popen([*program, '--no-browser', '--port', '49186', '--data-dir', temp])
        token = None
        def api(path, data=None):
            request = urllib.request.Request(BASE + '/api/' + path,
                data=json.dumps(data).encode() if data is not None else None,
                headers={'Content-Type':'application/json','X-Leaf-Token': token or ''})
            with urllib.request.urlopen(request, timeout=170) as response:
                return json.load(response)
        try:
            for _ in range(80):
                if process.poll() is not None:
                    raise RuntimeError('The packaged application exited before serving.')
                try:
                    assert api('health')['app'] == 'leaf-offline-dictionary-v1'
                    break
                except (OSError, AssertionError):
                    time.sleep(.25)
            else:
                raise RuntimeError('Application did not start in 20 seconds.')
            with urllib.request.urlopen(BASE) as response:
                html = response.read().decode()
            token = re.search(r'name="leaf-token" content="([^"]+)"',html)[1]
            # Bundled ledger and spelling variants: a missing file would only fail silently.
            for word, meaning in (('globalisation','全球化'),('gotten','得到'),('scabies','疥疮')):
                assert meaning in api('explain',{'query':word})['explanation']['core_meaning'], word
            info=api('info')
            assert info['version']==expected_version and info['algorithm'].startswith('FSRS-6')
            assert re.search(r'id="context-panel"[^>]*hidden', html)
            assert 'id="definition-dialog"' in html and 'id="card-sheet"' in html
            for asset, expected in (('requests.js','LatestRequest'),('speech.js','speakWord'),('study.js','checkAnswer'),('app.js','libraryPageSize'),('review.js','study-answer'),('style.css','prefers-reduced-motion'),
                                    ('passage.js','LeafPassage'),('marks.js','LeafMarks'),('wheel.js','LeafWheel'),('card.js','LeafCard'),('reader.js','TextMap'),('shelf.js','book-import'),('pages.js','pdf.min.mjs'),('translate.js','Translator'),('reader.css','.bubble'),('connect.js','browser-link'),('sync.js','sync-code'),('capture.js','capture-next'),('capture.css','.capture'),
                                    ('install','leaf-guide'),('install.js','leafExtension'),('install.css','body'),('pdf/pdf.min.mjs','getDocument'),('pdf/pdf.worker.min.mjs','WorkerMessageHandler')):
                with urllib.request.urlopen(BASE+'/'+asset) as response:
                    assert expected in response.read().decode('utf-8-sig')
            # Small files for PDFs: from web/pdf in the source, from one archive in the program.
            for part in ('cmaps/GBK-EUC-H.bcmap','standard_fonts/FoxitSerif.pfb'):
                with urllib.request.urlopen(BASE+'/pdf/'+part) as response:
                    assert response.read() == (ROOT/'web'/'pdf'/part).read_bytes(), part
            assert info['entries'] > 700000
            assert any(item['word']=='reluctant' for item in api('suggest?q=relu')['items'])
            went=api('explain', {'query':'went'})
            assert 'go' in (went['lemma'], went['explanation'].get('related_lemma'))
            saved = api('explain', {'query':'bank','context':'We sat on the bank.','save':True})['saved_card']
            assert api('stats')['total'] == 1
            compact=api('library')['cards']
            assert len(compact)==1 and compact[0]['id']==saved['id']
            assert 'explanation_json' not in compact[0] and 'card_json' not in compact[0]
            page = api('library?limit=40')
            assert page['total'] == 1 and page['next_cursor'] is None
            assert page['cards'][0]['id'] == saved['id']
            detail = api('card?explain=1&id=' + str(saved['id']))
            assert detail['result']['query'] == 'bank' and detail['card']['id'] == saved['id']
            assert api('review')['card']['id'] == saved['id']
            result = api('rate', {'id':saved['id'],'rating':3,'version':saved['card_json']})
            assert result['stats']['reviewed_today'] == 1
            assert result['stats']['review_attempts_today'] == 1
            assert result['stats']['week'][result['stats']['today']] == 1
            assert len(api('export')['reviews']) == 1
            generated=api('explain',{'query':'informed','context':'Her choices are informed by years of experience.','save':True})
            assert generated['source_kind']=='dictionary' and 'model' not in generated
            assert generated['found'] and generated['word']=='informed'
            assert any(word in generated['explanation']['context_meaning'] for word in ('影响','塑造','依据','形成','基于','指导','指引'))
            assert generated['saved_card']['id']
            api('settings', {'daily_goal':1, 'daily_minimum':1, 'new_per_day':1})
            completed = api('review')
            assert completed['stats']['goal']['met_goal'] and completed['card'] is None
            assert completed['stats']['queue']['can_add_new'] == 1
            top_up = {'count':10, 'request_id':'packaged-continue', 'day':completed['stats']['today']}
            assert api('extra-new', top_up)['queue']['new_left'] == 1
            assert api('extra-new', top_up)['queue']['extra_new'] == 1
            assert api('review')['card']['id'] == generated['saved_card']['id']
            api('settings', {'new_per_day':10})
            cached=api('explain',{'query':'informed','context':'Her choices are informed by years of experience.','save':False})
            assert cached['explanation']==generated['explanation']
            field=api('explain',{'query':'field','save':False})
            assert '领域' in field['explanation']['core_meaning']
            assert '电场' not in field['explanation']['core_meaning']
            assert any('电场' in str(text) for text in field['explanation']['supplementary_senses'])
            total=api('stats')['total']
            demagogic=api('explain',{'query':'demagogic'})
            assert api('stats')['total']==total
            # Curated (definitions/core.json) text is shown for every word it covers.
            assert '煽动' in demagogic['explanation']['core_meaning']
            assert 'demagogue' not in demagogic['explanation']['core_meaning']
            assert '自行车' in api('explain',{'query':'bicycle'})['explanation']['core_meaning']
            added=api('explain',{'query':'demagogic','context':'First context.','save':True})['saved_card']
            api('rate',{'id':added['id'],'rating':3,'version':added['card_json']})
            prior=api('card?id='+str(added['id']))['card']
            again=api('explain',{'query':'DEMAGOGIC','context':'Second context.','save':True})['saved_card']
            assert again['id']==added['id'] and again['card_json']==prior['card_json'] and again['due']==prior['due']
            assert api('stats')['total']==total+1
            assert len(api('card?id='+str(added['id']))['encounters'])==2
            assert api('info')['dictionary']['learner']['entries']>84000
            assert any('领域' in x['gloss'] for x in field['explanation']['learner_senses'])
            unless=api('explain',{'query':'unless'})
            assert '除非' in unless['explanation']['core_meaning']
            running=api('explain',{'query':'run'})['explanation']
            assert '不能在这个意义下' not in str(running)
            assert len(api('export')['cards'])==total+1
            assert 'id="auto-save"' not in html
            original=api('explain',{'query':'canonical'})['explanation']['core_meaning']
            total_before_edit=api('stats')['total']
            custom=api('definition',{'word':' CANONICAL! ','meaning':'这是我自己理解的、公认的规范。','expected':''})
            assert api('stats')['total']==total_before_edit
            changed=api('explain',{'query':'canonical'})
            assert changed['explanation']['custom_definition']
            assert changed['explanation']['core_meaning']==custom['meaning']
            assert changed['explanation']['dictionary_core_meaning']==original
            card=api('explain',{'query':'canonical','save':True})['saved_card']
            assert card['meaning']==custom['meaning']
            assert any(c['word']=='canonical' and c['meaning']==custom['meaning'] for c in api('library?compact=1')['cards'])
            assert len(api('export')['definition_overrides'])==1
            api('definition',{'word':'canonical','meaning':None,'expected':custom['updated']})
            assert api('explain',{'query':'canonical'})['explanation']['core_meaning']==original
            assert api('card?id='+str(card['id']))['card']['card_json']==card['card_json']
            phrase=dict(api('card?id='+str(card['id']))['card'])
            state=json.loads(phrase['card_json']);state['card_id']+=100000
            phrase.update(id=9876,word='with smoke test bearing',sense_key='personal:import',meaning='带着某种仪态或风度。',
                explanation_json='',card_json=json.dumps(state),source='words.md')
            api('import',{'app':'leaf-offline-dictionary-v1','version':1,'cards':[phrase]})
            imported=api('explain',{'query':'with smoke test bearing'})
            assert imported['found'] and imported['can_save']
            assert imported['dictionary_source']=='我的整理词条'
            assert imported['explanation']['core_meaning']==phrase['meaning']
            assert not imported['explanation']['warning']
            speech=api('speech')
            assert speech['offline']
            if speech['available']:
                before_speech=api('stats')['total']
                request=urllib.request.Request(BASE+'/api/speech',data=json.dumps({'word':'demagogic','accent':speech['default']}).encode(),headers={'Content-Type':'application/json','X-Leaf-Token':token})
                with urllib.request.urlopen(request,timeout=30) as response:
                    assert response.headers['Content-Type']=='audio/wav'
                    with wave.open(io.BytesIO(response.read()),'rb') as audio:
                        assert audio.getnframes()>1000
                assert api('stats')['total']==before_speech
            else:
                assert args.allow_missing_voice, speech['message']
                print('Local English voice unavailable: audio synthesis skipped')

            links = api('connections')
            assert not links['browser']['program'] and not links['hotkey']['on'] and not links['weread']['key']
            book = 'Chapter 1\n\nShe had few possessions left.\n\nChapter 2\n\nThe end.'.encode()
            request = urllib.request.Request(BASE+'/api/book-import?name=Smoke.txt', data=book, headers={'X-Leaf-Token':token})
            with urllib.request.urlopen(request) as response:
                shelf = json.load(response)
            assert api(f"book-chapter?id={shelf['id']}&n=0")['blocks'][1]['h'] == 'She had few possessions left.'
            read = api('capture-lookup', {'word':'possessions'})
            kept = api('capture-save', {'word':read['word'], 'sentence':'She had few possessions left.',
                                        'source':'Smoke · Chapter 1', 'url':f"leaf:book/{shelf['id']}/0/1"})
            assert kept['new'] and api('card?id='+str(kept['saved']['id']))['encounters'][0]['url'].startswith('leaf:book/')

            api('settings', {'new_per_day':20, 'daily_minutes':0})
            study_card = api('explain',{'query':'reluctant','save':True})['saved_card']
            api('day-plan', {})
            prompt = api(f"review?protocol=2&focus={study_card['id']}")['card']
            assert prompt['id']==study_card['id'] and prompt['task_kind']=='meaning_due'
            data = {key:prompt[key] for key in ('question_id','state_version','collection_epoch')}
            grade = {**data,'request_uuid':str(uuid4()),'recall_rating':3}
            receipt = api('study-answer', grade)
            assert api('study-answer', grade)==receipt
            with urllib.request.urlopen(BASE+'/api/export?format=leafbackup') as response:
                raw = response.read()
            archive = json.loads(gzip.decompress(raw))
            assert len(archive['learning']['study_events'])==1
            request = urllib.request.Request(BASE+'/api/import-file',data=raw,headers={'X-Leaf-Token':token})
            with urllib.request.urlopen(request) as response:
                preview = json.load(response)
            api('apply-backup', {'token':preview['token'], 'restore':True})
            assert api('stats?protocol=2')['goal']['done']>=1
            print(f"{'Source' if args.source else 'Packaged executable'} HTTP smoke PASS")
        finally:
            if token:
                try:
                    api('quit', {})
                except OSError:
                    pass
            try:
                process.wait(timeout=12)
            except subprocess.TimeoutExpired:
                process.terminate()
                process.wait(timeout=5)
        if not args.source:
            check_bundle(packaged)
        with tempfile.TemporaryDirectory(prefix='leaf-link-', ignore_cleanup_errors=True) as other:
            ask_host(program, other)

if __name__ == '__main__':
    main()
