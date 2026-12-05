const $ = (s) => document.querySelector(s);
let documentId = null;
let documentUnit = 'pages';
const escapeHtml = (value) => String(value).replace(/[&<>"']/g, (c) => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#039;'}[c]));
const renderText = (value) => escapeHtml(value).replace(/\n/g, '<br>');
async function api(url, options) {
  const response = await fetch(url, {headers: {'Content-Type': 'application/json'}, ...options});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || 'Something went wrong.');
  return data;
}
const fileInput = $('#file-input'), dropZone = $('#drop-zone');
dropZone.onclick = () => fileInput.click();
fileInput.onchange = () => { if (fileInput.files[0]) dropZone.querySelector('h2').textContent = fileInput.files[0].name; };
['dragenter','dragover'].forEach((event) => dropZone.addEventListener(event, (e) => {e.preventDefault();dropZone.classList.add('drag');}));
['dragleave','drop'].forEach((event) => dropZone.addEventListener(event, (e) => {e.preventDefault();dropZone.classList.remove('drag');}));
dropZone.addEventListener('drop', (e) => {fileInput.files = e.dataTransfer.files; fileInput.onchange();});
$('#upload-form').onsubmit = async (e) => {
  e.preventDefault(); const file = fileInput.files[0]; if (!file) return;
  $('#upload-status').textContent = 'Extracting every page…';
  try {
    const form = new FormData(); form.append('file', file);
    const response = await fetch('/api/documents', {method:'POST', body:form}); const data = await response.json();
    if (!response.ok) throw new Error(data.error);
    documentId = data.id; documentUnit = data.unit_label || 'pages'; $('#document-name').textContent = data.filename;
    $('#document-meta').textContent = `${data.page_count} ${documentUnit} · ${data.extracted_pages} with text`;
    $('#landing').classList.add('hidden'); $('#workspace').classList.remove('hidden');
    if (data.warnings.length) $('#summary-result').innerHTML = `<p class="status">${escapeHtml(data.warnings.join(' '))}</p>`;
  } catch (error) { $('#upload-status').textContent = error.message; }
};
$('#new-document').onclick = () => location.reload();
document.querySelectorAll('.tab').forEach((button) => button.onclick = () => {
  document.querySelectorAll('.tab,.panel').forEach((el) => el.classList.remove('active'));
  button.classList.add('active'); $(`#${button.dataset.tab}`).classList.add('active');
});
async function loadSummary(style) {
  $('#summary-result').className = 'result empty'; $('#summary-result').textContent = 'Reading the document with Gemini…';
  try { const data = await api(`/api/documents/${documentId}/summary`, {method:'POST', body:JSON.stringify({style})}); $('#summary-result').className = 'result'; $('#summary-result').innerHTML = formatAiText(data.content); typesetMath(); }
  catch (error) { $('#summary-result').textContent = error.message; }
}
function formatAiText(text) {
  const lines = String(text).replace(/\r/g, '').split('\n');
  const blocks = [];
  let paragraph = [];
  let list = [];
  let listType = '';
  const flushParagraph = () => {
    if (paragraph.length) {
      blocks.push(`<p>${renderInline(paragraph.join(' '))}</p>`);
      paragraph = [];
    }
  };
  const flushList = () => {
    if (list.length) {
      const tag = listType === 'ordered' ? 'ol' : 'ul';
      blocks.push(`<${tag}>${list.map((item) => `<li>${renderInline(item)}</li>`).join('')}</${tag}>`);
      list = [];
      listType = '';
    }
  };

  for (const rawLine of lines) {
    const clean = rawLine.replace(/^\s*[-*_]{3,}\s*$/, '').trim();
    if (!clean) {
      flushParagraph();
      flushList();
      continue;
    }
    const heading = clean.match(/^(#{1,6})\s+(.+)$/);
    if (heading) {
      flushParagraph();
      flushList();
      const level = Math.min(heading[1].length, 4);
      blocks.push(`<h${level}>${renderInline(heading[2])}</h${level}>`);
      continue;
    }
    const ordered = clean.match(/^(?:\d+[.)])\s+(.+)$/);
    const unordered = clean.match(/^(?:[-*+]|\u2022|\u25cf|\u25aa|\u25ab|\u25e6|\u2043)\s+(.+)$/);
    if (ordered || unordered) {
      flushParagraph();
      const type = ordered ? 'ordered' : 'unordered';
      if (list.length && type !== listType) flushList();
      listType = type;
      list.push((ordered || unordered)[1]);
      continue;
    }
    flushList();
    paragraph.push(clean);
  }
  flushParagraph();
  flushList();
  return blocks.join('');
}
function renderInline(text) {
  const inlineParts = [];
  const codeParts = [];
  let source = String(text).replace(/`([^`\n]+)`/g, (_match, code) => {
    codeParts.push(`<code>${escapeHtml(code)}</code>`);
    return `@@CODE_${codeParts.length - 1}@@`;
  });
  source = normalizeMathDelimiters(source);
  const trimmed = source.trim();
  if (looksLikeBareFormula(trimmed) && !trimmed.includes('@@CODE_')) {
    source = `\\(${trimmed}\\)`;
  }
  source = source.replace(
    /(\$\$[\s\S]+?\$\$|\$[^$\n]+?\$|\\\([\s\S]+?\\\)|\\\[[\s\S]+?\\\])/g,
    (formula) => {
      if (formula.startsWith('$$') && formula.endsWith('$$')) {
        formula = `\\[${formula.slice(2, -2)}\\]`;
      } else if (formula.startsWith('$') && formula.endsWith('$')) {
        formula = `\\(${formula.slice(1, -1)}\\)`;
      }
      if (isCodeLikeMath(formula)) {
        const code = formula
          .replace(/^\\\(|\\\)$/g, '')
          .replace(/^\\\[|\\\]$/g, '')
          .replace(/\\_/g, '_')
          .trim();
        inlineParts.push(`<code>${escapeHtml(code)}</code>`);
      } else {
        inlineParts.push(normalizeMathAmpersands(formula));
      }
      return `@@INLINE_${inlineParts.length - 1}@@`;
    }
  );
  const cleaned = stripMarkdown(source)
    .replace(/^\*+\s*/, '')
    .replace(/\s+\*+$/, '');
  return escapeHtml(cleaned)
    .replace(/@@INLINE_(\d+)@@/g, (_match, index) => inlineParts[index])
    .replace(/@@CODE_(\d+)@@/g, (_match, index) => codeParts[index]);
}
function isCodeLikeMath(formula) {
  const body = formula.replace(/^\\\(|\\\)$/g, '').replace(/^\\\[|\\\]$/g, '').trim();
  return /\\_[A-Za-z0-9]+/.test(body) && /[A-Za-z0-9_]+\(.*\)/.test(body);
}
function normalizeMathAmpersands(formula) {
  if (/\\begin\{(?:aligned|align\*?|array|cases|matrix|[pbvBV]?matrix)\}/.test(formula)) {
    return formula;
  }
  return formula.replace(/(?<!\\)&/g, '\\&');
}
function normalizeMathDelimiters(text) {
  let normalized = text;
  normalized = normalized.replace(/\$\$([\s\S]*?)\$\$/g, '\\[$1\\]');
  normalized = normalized.replace(/\$([^$\n]+?)\$/g, '\\($1\\)');
  normalized = normalized.replace(/\\\(([\s\S]*?)\\\}(?=\s*$)/g, '\\($1\\)');
  normalized = normalized.replace(/\\\[([\s\S]*?)\\\}(?=\s*$)/g, '\\[$1\\]');
  normalized = normalized.replace(/\\\(([\s\S]*?)(?=\s*$)/g, (match, body) => (
    match.includes('\\)') ? match : `\\(${body.replace(/\s+$/, '')}\\)`
  ));
  normalized = normalized.replace(/\\\[([\s\S]*?)(?=\s*$)/g, (match, body) => (
    match.includes('\\]') ? match : `\\[${body.replace(/\s+$/, '')}\\]`
  ));
  return normalized;
}
function looksLikeBareFormula(text) {
  if (!text || text.includes('\\(') || text.includes('\\[')) return false;
  const hasLatexCommand = /\\(?:forall|exists|in|notin|ge|le|neq|approx|frac|sqrt|lambda|alpha|beta|gamma|sum|int|operatorname|text|mathbf|hat|bar)\b/.test(text);
  const hasLatexStructure = /[_^{}]|\\[a-zA-Z]+/.test(text);
  return hasLatexCommand || (hasLatexStructure && !/[.!?]\s+[A-Z]/.test(text));
}
function stripMarkdown(text) {
  return String(text)
    .replace(/\*\*(.*?)\*\*/g, '$1')
    .replace(/__(.*?)__/g, '$1')
    .replace(/(^|[\s(])_([^_]+)_/g, '$1$2')
    .replace(/(^|[\s:])\*+(?=\S)/g, '$1');
}
function typesetMath() {
  if (window.MathJax && typeof MathJax.typesetPromise === 'function') {
    MathJax.typesetPromise([$('#summary-result'), $('#quiz-result'), $('#chat-messages')].filter(Boolean));
  } else {
    window.setTimeout(typesetMath, 100);
  }
}
function markedLite(text) { return formatAiText(text); }
document.querySelectorAll('[data-style]').forEach((button) => button.onclick = () => {document.querySelectorAll('[data-style]').forEach((b) => b.classList.remove('active'));button.classList.add('active');loadSummary(button.dataset.style);});
$('#generate-quiz').onclick = async () => {
  $('#quiz-result').className = 'result empty'; $('#quiz-result').textContent = 'Generating questions…';
  try { const data = await api(`/api/documents/${documentId}/quiz`, {method:'POST',body:JSON.stringify({difficulty:$('#difficulty').value,count:$('#question-count').value})}); renderQuiz(data.questions); }
  catch (error) { $('#quiz-result').textContent = error.message; }
};
function renderQuiz(questions) {
  $('#quiz-result').className = 'result'; $('#quiz-result').innerHTML = questions.map((q,i) => `<div class="question"><strong>${i+1}.</strong><div class="question-prompt">${formatAiText(q.question)}</div>${q.options.map((o,j)=>`<label><input type="radio" name="q${i}" value="${j}"> <span>${renderInline(o)}</span></label>`).join('')}<small class="explanation hidden">Answer: ${formatAiText(q.explanation)}</small></div>`).join('') + '<button id="submit-quiz" class="primary">Check answers</button>';
  typesetMath();
  $('#submit-quiz').onclick = () => {let score=0; questions.forEach((q,i)=>{const picked=document.querySelector(`input[name="q${i}"]:checked`);const note=document.querySelectorAll('.explanation')[i];note.classList.remove('hidden');if(picked && Number(picked.value)===q.answer) score++;});$('#submit-quiz').textContent=`Score: ${score}/${questions.length}`;typesetMath();};
}
$('#chat-form').onsubmit = async (e) => {e.preventDefault();const input=$('#chat-input'), question=input.value.trim();if(!question)return;$('#chat-messages').insertAdjacentHTML('beforeend',`<div class="message user">${escapeHtml(question)}</div>`);input.value='';const pending=document.createElement('div');pending.className='message assistant';pending.textContent='Thinking…';$('#chat-messages').append(pending);try{const data=await api(`/api/documents/${documentId}/chat`,{method:'POST',body:JSON.stringify({question})});pending.innerHTML=`${formatAiText(data.answer)}<br><small>${documentUnit === 'slides' ? 'Slides' : 'Pages'}: ${data.pages.join(', ')||'not specified'}</small>`;typesetMath();}catch(error){pending.textContent=error.message;}pending.scrollIntoView();};
