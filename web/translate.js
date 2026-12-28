'use strict';
// Whole sentences in Chinese, by the translator built into Edge and Chrome (the Translator API).
// It runs on this computer; the browser fetches its model once, after the reader has agreed.
const Translate = (() => {
  const PAIR = {sourceLanguage: 'en', targetLanguage: 'zh'};
  const supported = () => 'Translator' in self;
  let session = null, state = null, progress = 0;
  const done = new Map();
  // 'available', 'downloadable', 'downloading', or 'unavailable'.
  async function status() {
    if (!supported()) return 'unavailable';
    if (session) return 'available';
    try { return state = await Translator.availability(PAIR); } catch { return 'unavailable'; }
  }
  // Must be called from a click the first time: the browser asks for that before a download.
  async function run(text, onProgress) {
    text = text.trim().slice(0, 4000);
    if (done.has(text)) return done.get(text);
    session ||= Translator.create({...PAIR, monitor(monitor) { monitor.addEventListener('downloadprogress', event => { progress = event.loaded; onProgress?.(progress); }); }});
    let translator;
    try { translator = await session; }
    catch (error) { session = null; throw new Error(error?.name === 'NotAllowedError' ? '请再点一次。' : '翻译模型没有下载成功。检查网络后再试。'); }
    const parts = [];
    for (const line of text.split('\n')) if (line.trim()) parts.push(await translator.translate(line));
    const answer = parts.join('\n');
    if (done.size > 200) done.delete(done.keys().next().value);
    done.set(text, answer);
    return answer;
  }
  return {supported, status, run};
})();
