let mediaRecorder;
let chunks = [];
let audioBlob = null;
let isRecording = false;

const recordBtn = document.getElementById('recordBtn');
const sendBtn = document.getElementById('sendBtn');
const statusEl = document.getElementById('status');
const preview = document.getElementById('preview');
const sendTextBtn = document.getElementById('sendTextBtn');
const autoSpeakToggle = document.getElementById('autoSpeak');
const serverTtsToggle = document.getElementById('serverTts');

function setStatus(text) { statusEl.textContent = text; }

function stopVoicePlayback() {
  const ttsAudio = document.getElementById('ttsAudio');
  ttsAudio.pause();
  ttsAudio.currentTime = 0;
  if ('speechSynthesis' in window) {
    window.speechSynthesis.cancel();
  }
}


sendTextBtn.addEventListener('click', async () => {
  const text = document.getElementById('textMessage').value.trim();
  if (!text) {
    setStatus('Text message is empty.');
    return;
  }
  stopVoicePlayback();
  setStatus('Sending text...');
  sendTextBtn.disabled = true;

  const form = new FormData();
  form.append('text', text);
  form.append('mode', document.getElementById('mode').value);
  form.append('user_id', document.getElementById('userId').value);
  form.append('skip_tts', serverTtsToggle?.checked ? 'false' : 'true');
  const sessionId = document.getElementById('sessionId').value.trim();
  if (sessionId) form.append('session_id', sessionId);

  try {
    const res = await fetch('/api/chat/message', { method: 'POST', body: form });
    const raw = await res.text();
    let data;
    try {
      data = JSON.parse(raw);
    } catch (_) {
      throw new Error(`HTTP ${res.status}: ${raw || res.statusText}`);
    }
    setStatus(res.ok ? 'Response received.' : `Error ${res.status}`);
    await renderResult(data);
  } catch (err) {
    setStatus('Request failed');
    document.getElementById('json').textContent = String(err);
  } finally {
    sendTextBtn.disabled = false;
  }
});

recordBtn.addEventListener('click', async () => {
  if (!isRecording) {
    const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
    chunks = [];
    mediaRecorder = new MediaRecorder(stream, { mimeType: 'audio/webm' });
    mediaRecorder.ondataavailable = (event) => {
      if (event.data.size > 0) chunks.push(event.data);
    };
    mediaRecorder.onstop = () => {
      audioBlob = new Blob(chunks, { type: 'audio/webm' });
      preview.src = URL.createObjectURL(audioBlob);
      sendBtn.disabled = false;
      stream.getTracks().forEach(track => track.stop());
      setStatus('Recorded. Ready to send.');
    };
    mediaRecorder.start();
    isRecording = true;
    recordBtn.classList.add('recording');
    recordBtn.textContent = '⏹️ Stop Recording';
    sendBtn.disabled = true;
    setStatus('Recording...');
  } else {
    mediaRecorder.stop();
    isRecording = false;
    recordBtn.classList.remove('recording');
    recordBtn.textContent = '🎙️ Start Recording';
  }
});

sendBtn.addEventListener('click', async () => {
  if (!audioBlob) return;
  stopVoicePlayback();
  setStatus('Sending...');
  sendBtn.disabled = true;

  const form = new FormData();
  form.append('audio', audioBlob, 'voice.webm');
  form.append('mode', document.getElementById('mode').value);
  form.append('user_id', document.getElementById('userId').value);
  form.append('skip_tts', serverTtsToggle?.checked ? 'false' : 'true');
  const sessionId = document.getElementById('sessionId').value.trim();
  if (sessionId) form.append('session_id', sessionId);
  const mockTranscript = document.getElementById('mockTranscript').value.trim();
  if (mockTranscript) form.append('mock_transcript', mockTranscript);

  try {
    const res = await fetch('/api/voice/message', { method: 'POST', body: form });
    const raw = await res.text();
    let data;
    try {
      data = JSON.parse(raw);
    } catch (_) {
      throw new Error(`HTTP ${res.status}: ${raw || res.statusText}`);
    }
    setStatus(res.ok ? 'Response received.' : `Error ${res.status}`);
    await renderResult(data);
  } catch (err) {
    setStatus('Request failed');
    document.getElementById('json').textContent = String(err);
  } finally {
    sendBtn.disabled = false;
  }
});

async function renderResult(data) {
  document.getElementById('json').textContent = JSON.stringify(data, null, 2);
  document.getElementById('transcript').textContent = data.transcript?.text || '—';
  document.getElementById('reply').textContent = data.ai?.reply_text || '—';
  document.getElementById('intent').textContent = data.ai?.detected_intent
    ? `${data.ai.detected_intent.name} (${data.ai.detected_intent.confidence})`
    : '—';
  document.getElementById('rabbit').textContent = data.rabbitmq
    ? `enabled=${data.rabbitmq.enabled}, published=${data.rabbitmq.published}${data.rabbitmq.error ? ', error=' + data.rabbitmq.error : ''}`
    : '—';
  document.getElementById('tts').textContent = data.tts
    ? `enabled=${data.tts.enabled}, generated=${data.tts.generated}${data.tts.provider ? ', provider=' + data.tts.provider : ''}${data.tts.error ? ', error=' + data.tts.error : ''}`
    : '—';
  document.getElementById('timings').textContent = formatTimings(data.timings_ms);
  const ttsAudio = document.getElementById('ttsAudio');
  if (data.tts?.audio_url) {
    ttsAudio.src = data.tts.audio_url;
  } else {
    ttsAudio.removeAttribute('src');
  }
  await playAssistantVoice(data);
}

async function playAssistantVoice(data) {
  if (!autoSpeakToggle?.checked) return;

  const replyText = data.ai?.reply_text?.trim();
  if (!replyText) return;

  const ttsAudio = document.getElementById('ttsAudio');
  if (data.tts?.audio_url) {
    try {
      ttsAudio.load();
      ttsAudio.onended = () => setStatus('Done');
      ttsAudio.onerror = () => setStatus('Voice file could not be played.');
      setStatus('Playing voice response...');
      await ttsAudio.play();
      return;
    } catch (_) {
      setStatus('Voice file is ready. Falling back to browser voice...');
    }
  }

  await speakWithBrowser(replyText);
}

function hasArabic(text) {
  return /[\u0600-\u06FF]/.test(text);
}

function loadSpeechVoices() {
  if (!('speechSynthesis' in window)) return Promise.resolve([]);
  const voices = window.speechSynthesis.getVoices();
  if (voices.length) return Promise.resolve(voices);

  return new Promise((resolve) => {
    const timeout = window.setTimeout(() => {
      resolve(window.speechSynthesis.getVoices());
    }, 500);
    window.speechSynthesis.onvoiceschanged = () => {
      window.clearTimeout(timeout);
      resolve(window.speechSynthesis.getVoices());
    };
  });
}

function pickVoice(voices, lang) {
  const langPrefix = lang.split('-')[0];
  return voices.find((voice) => voice.lang === lang)
    || voices.find((voice) => voice.lang?.toLowerCase().startsWith(langPrefix))
    || null;
}

async function speakWithBrowser(text) {
  if (!('speechSynthesis' in window)) {
    setStatus('Browser voice is not supported.');
    return;
  }

  const lang = hasArabic(text) ? 'ar-EG' : 'en-US';
  const voices = await loadSpeechVoices();
  const utterance = new SpeechSynthesisUtterance(text);
  utterance.lang = lang;
  utterance.voice = pickVoice(voices, lang);
  utterance.rate = 1;
  utterance.pitch = 1;
  utterance.onend = () => setStatus('Done');
  utterance.onerror = () => setStatus('Browser voice could not be played.');

  window.speechSynthesis.cancel();
  setStatus('Speaking response...');
  window.speechSynthesis.speak(utterance);
}

function formatTimings(timings) {
  if (!timings || !Object.keys(timings).length) return '—';
  return Object.entries(timings)
    .map(([name, ms]) => `${name}=${(ms / 1000).toFixed(1)}s`)
    .join(', ');
}
