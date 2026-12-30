'use strict';
// Offline audio from the computer's own voices: one active player, bounded cache, shared voice discovery.
let speechAccent='en-US', speechInfo=null, speechRequest=0, speechController=null, speechPlayer=null, speechURL=null, speechButton=null;
const speechCache=new Map();
try { speechAccent=localStorage.getItem('leaf-speech-accent') || 'en-US'; } catch {}
function pronunciationControls(word, compact=false) {
  return `<span class="speech${compact?' compact':''}"><button type="button" class="speech-button" data-speak="${escapeHTML(word)}" aria-label="朗读 ${escapeHTML(word)}" title="朗读（P）">${icon('speaker')}</button><button type="button" class="speech-button speech-slow" data-speak="${escapeHTML(word)}" data-slow="true" aria-label="慢速朗读 ${escapeHTML(word)}" title="慢速朗读">慢</button></span>`;
}
// A spelling question asks the server for its own answer's sound, so the word never reaches the page first.
function questionSpeechControls() {
  return `<span class="speech"><button type="button" class="speech-button" data-speak-question="1" aria-label="听读音" title="听读音（P，输入时 ${MAC ? '⌥P' : 'Alt+P'}）">${icon('speaker')}</button><button type="button" class="speech-button speech-slow" data-speak-question="1" data-slow="true" aria-label="慢速听读音" title="慢速朗读">慢</button></span>`;
}
function stopSpeech() {
  speechRequest++;
  speechController?.abort(); speechController=null;
  if (speechPlayer) { speechPlayer.pause(); speechPlayer.src=''; speechPlayer=null; }
  if (speechURL) { URL.revokeObjectURL(speechURL); speechURL=null; }
  if (speechButton) { speechButton.classList.remove('speaking'); speechButton.removeAttribute('aria-busy'); speechButton=null; }
}
let speechInfoPending;
async function loadSpeechInfo() {
  if (speechInfo?.available) return speechInfo;
  speechInfoPending ||= api('speech').finally(() => { speechInfoPending=null; });
  const info=await speechInfoPending; speechInfo=info;
  const select=$('#speech-accent'), status=$('#speech-status');
  if (!info.accents.some(accent=>accent.id===speechAccent)) speechAccent=info.default || 'en-US';
  select.innerHTML=info.accents.map(accent=>`<option value="${escapeHTML(accent.id)}">${escapeHTML(accent.label)}</option>`).join('');
  select.value=speechAccent; select.disabled=!info.available;
  status.textContent=info.message;
  return info;
}
function speakWord(word,slow,button) {
  return playSpeech(JSON.stringify([word,speechAccent,slow]),{word,accent:speechAccent,slow},button);
}
function speakPassage(text,button) {
  return playSpeech(JSON.stringify(['passage',text,speechAccent]),{word:text,passage:true,accent:speechAccent,slow:false},button);
}
function speakQuestion(card,slow,button) {
  if (!card) return;
  const ask={question_id:card.question_id,state_version:card.state_version,collection_epoch:card.collection_epoch};
  return playSpeech(JSON.stringify(['question',card.question_id,speechAccent,slow]),{...ask,accent:speechAccent,slow},button);
}
async function playSpeech(key,payload,button) {
  const isSame=speechButton===button;
  stopSpeech();
  if (isSame) return;
  const request=speechRequest;
  speechButton=button; button.classList.add('speaking'); button.setAttribute('aria-busy','true');
  try {
    const info=speechInfo || await loadSpeechInfo();
    if (request!==speechRequest) return;
    if (!info.available) throw new Error(info.message);
    let blob=speechCache.get(key);
    if (!blob) {
      speechController=new AbortController();
      const response=await fetch('/api/speech',{method:'POST',headers:{'Content-Type':'application/json','X-Leaf-Token':token},body:JSON.stringify(payload),signal:speechController.signal});
      if (!response.ok) { const data=await response.json(); throw new Error(data.error || '读音暂时无法播放。'); }
      blob=await response.blob();
      speechCache.set(key,blob);
      if (speechCache.size>64) speechCache.delete(speechCache.keys().next().value);
    }
    if (request!==speechRequest) return;
    speechURL=URL.createObjectURL(blob); speechPlayer=new Audio(speechURL);
    speechPlayer.onended=()=>{if (request===speechRequest) stopSpeech();};
    speechPlayer.onerror=()=>{if (request===speechRequest) { stopSpeech(); toast('读音未能播放，请检查声音输出后重试。',true); }};
    await speechPlayer.play();
    if (request===speechRequest) button.removeAttribute('aria-busy');
  } catch (error) {
    if (request===speechRequest) { stopSpeech(); if (error.name!=='AbortError') toast(error.message || '读音暂时无法播放。',true); }
  }
}
