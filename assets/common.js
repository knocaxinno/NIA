// 공통 도우미: 데이터 읽기, 날짜 형식, 헤더(테마·지금 수집 버튼), 토스트
export const $ = (s, el = document) => el.querySelector(s);
export const $$ = (s, el = document) => [...el.querySelectorAll(s)];

export const GRADES = [
  { key: 'A', label: 'A', name: 'A 등급', desc: '공모 + AI 주제 + 공공기관 대상' },
  { key: 'B', label: 'B', name: 'B 등급', desc: '공모 + AI 주제' },
  { key: '참고', label: '참고', name: '참고', desc: '보도자료 공모 착수 · 주제 외 공모' },
  { key: '일반', label: '일반', name: '일반', desc: '키워드 해당 없음' },
  { key: '제외', label: '제외', name: '제외', desc: '채용·낙찰·결과·공모전 등' },
];
export const GRADE_CLASS = { A: 'gA', B: 'gB', '참고': 'gR', '일반': 'gN', '제외': 'gX' };
export const GROUPS = ['부처·전담기관', '보도자료', '울산', '통합 API'];

const ICONS = {
  refresh: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12a9 9 0 1 1-3-6.7L21 8"/><path d="M21 3v5h-5"/></svg>',
  sun: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>',
  moon: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>',
  x: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><path d="M18 6 6 18M6 6l12 12"/></svg>',
  ext: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round"><path d="M15 3h6v6M10 14 21 3M18 13v6a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V8a2 2 0 0 1 2-2h6"/></svg>',
  search: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>',
  left: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m15 18-6-6 6-6"/></svg>',
  right: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"><path d="m9 18 6-6-6-6"/></svg>',
  sparkle: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9z"/><path d="M19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8z"/></svg>',
  star: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 3 2.8 5.7 6.2.9-4.5 4.4 1.1 6.2L12 17.3 6.4 20.2l1.1-6.2L3 9.6l6.2-.9z"/></svg>',
  door: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="17" rx="3"/><path d="M3 9h18M8 2v4M16 2v4"/><path d="m9 15 2 2 4-4"/></svg>',
  clock: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
  check: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/></svg>',
  db: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5"/><path d="M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/></svg>',
  box: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M21 8v13H3V8"/><path d="M1 3h22v5H1z"/><path d="M10 12h4"/></svg>',
  cal: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="3" y="4" width="18" height="17" rx="3"/><path d="M3 9h18M8 2v4M16 2v4"/></svg>',
  layers: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m12 2 10 5-10 5L2 7z"/><path d="m2 12 10 5 10-5"/><path d="m2 17 10 5 10-5"/></svg>',
  building: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M3 21h18M5 21V7l7-4 7 4v14"/><path d="M9 9h1M14 9h1M9 13h1M14 13h1M9 17h1M14 17h1"/></svg>',
};
export const icon = (n) => ICONS[n] || '';

export function esc(s) {
  return String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
}
// 외부 사이트에서 가져온 주소는 http/https만 링크로 허용
export function safeUrl(u) {
  try { const x = new URL(u, location.href); return /^https?:$/.test(x.protocol) ? x.href : '#'; } catch { return '#'; }
}

// ── 날짜 (모두 한국시간 기준) ──
const KST_FMT = new Intl.DateTimeFormat('en-CA', { timeZone: 'Asia/Seoul', year: 'numeric', month: '2-digit', day: '2-digit' });
export const todayKST = () => KST_FMT.format(new Date());
export function addDays(ymd, n) {
  const d = new Date(ymd + 'T00:00:00Z'); d.setUTCDate(d.getUTCDate() + n);
  return d.toISOString().slice(0, 10);
}
export function diffDays(a, b) { return Math.round((new Date(a + 'T00:00:00Z') - new Date(b + 'T00:00:00Z')) / 86400000); }
const DOW = ['일', '월', '화', '수', '목', '금', '토'];
export function fmtDay(ymd, withYear = false) {
  if (!ymd) return '-';
  const d = new Date(ymd + 'T00:00:00Z');
  const s = `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${DOW[d.getUTCDay()]})`;
  return withYear ? `${d.getUTCFullYear()}년 ${s}` : s;
}
export function fmtDateTime(iso) {
  if (!iso) return '-';
  const d = new Date(iso);
  if (isNaN(d)) return iso;
  return new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', month: 'long', day: 'numeric', weekday: 'short', hour: '2-digit', minute: '2-digit', hour12: false }).format(d);
}
export function timeAgo(iso) {
  const d = new Date(iso); if (isNaN(d)) return '';
  const m = Math.round((Date.now() - d) / 60000);
  if (m < 1) return '방금';
  if (m < 60) return `${m}분 전`;
  const h = Math.round(m / 60);
  if (h < 24) return `${h}시간 전`;
  return `${Math.round(h / 24)}일 전`;
}
export const fmtBytes = (b) => (b >= 1048576 ? (b / 1048576).toFixed(2) + ' MB' : (b / 1024).toFixed(1) + ' KB');
export const num = (n) => (n ?? 0).toLocaleString('ko-KR');

// ── 데이터 ──
export async function loadJSON(path, bust = Date.now()) {
  const r = await fetch(`${path}?v=${encodeURIComponent(bust)}`, { cache: 'no-store' });
  if (!r.ok) throw new Error(`${path} 읽기 실패 (${r.status})`);
  return r.json();
}
export async function loadBase() {
  const [meta, src] = await Promise.all([
    loadJSON('data/meta.json').catch(() => null),
    loadJSON('config/sources.json'),
  ]);
  const sources = src.sources;
  const byId = Object.fromEntries(sources.map((s) => [s.id, s]));
  return { meta, sources, byId };
}

// 저장소 이름: 지금 보고 있는 <user>.github.io/<repo> 주소가 가장 정확하다 (저장소 이름을 바꾸거나 옮기면 주소도 바뀜).
// 그 밖의 곳(내 PC 미리보기 등)에서는 마지막 수집이 기록한 meta.repo를 쓴다.
export function repoInfo(meta) {
  const m = location.hostname.match(/^([^.]+)\.github\.io$/);
  const seg = location.pathname.split('/').filter(Boolean)[0];
  if (m && seg && !seg.includes('.')) return { owner: m[1], name: seg };
  if (meta?.repo) { const [owner, name] = meta.repo.split('/'); return { owner, name }; }
  return { owner: 'knocaxinno', name: 'notice_collector' };
}

// ── 토스트 ──
export function toast(msg, type = '') {
  let w = $('.toast-wrap');
  if (!w) { w = document.createElement('div'); w.className = 'toast-wrap'; w.setAttribute('role', 'status'); document.body.append(w); }
  const t = document.createElement('div'); t.className = `toast ${type}`; t.textContent = msg; w.append(t);
  setTimeout(() => t.remove(), 4200);
}

// ── 테마 ──
// 처음엔 컴퓨터 설정(라이트/다크)을 따르고, 사용자가 고르면 그 선택을 이 브라우저에 기억합니다.
let themeTimer = 0;
function applyTheme(t, animate = false) {
  const root = document.documentElement;
  if (animate) {
    root.classList.add('theme-anim');
    clearTimeout(themeTimer);
    themeTimer = setTimeout(() => root.classList.toggle('theme-anim', false), 450);
  }
  root.dataset.theme = t;
  $$('#themeSeg [data-theme]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.theme === t)));
}
const saveTheme = (t) => { try { localStorage.setItem('nia-theme', t); } catch {} };
function initTheme() {
  const seg = $('#themeSeg');
  if (seg && !seg.children.length) {
    seg.innerHTML = `<button type="button" role="radio" data-theme="light" aria-checked="false" title="라이트 모드">${icon('sun')}<span>라이트</span></button>`
      + `<button type="button" role="radio" data-theme="dark" aria-checked="false" title="다크 모드">${icon('moon')}<span>다크</span></button>`;
  }
  let saved = null; try { saved = localStorage.getItem('nia-theme'); } catch {}
  applyTheme(saved || (matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'));
  seg?.addEventListener('click', (e) => {
    const b = e.target.closest('[data-theme]'); if (!b) return;
    applyTheme(b.dataset.theme, true); saveTheme(b.dataset.theme);
  });
  seg?.addEventListener('keydown', (e) => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const n = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark';
    applyTheme(n, true); saveTheme(n);
    $(`#themeSeg [data-theme="${n}"]`)?.focus();
  });
  // 사용자가 직접 고른 적이 없으면 컴퓨터 설정이 바뀔 때 따라감
  matchMedia('(prefers-color-scheme: dark)').addEventListener?.('change', (e) => {
    let s = null; try { s = localStorage.getItem('nia-theme'); } catch {}
    if (!s) applyTheme(e.matches ? 'dark' : 'light', true);
  });
}

// ── 지금 수집 (GitHub Actions 실행) ──
// 정적 사이트라 서버가 없으므로, 이 저장소에 권한이 있는 사람의 GitHub 토큰으로 워크플로를 실행합니다.
// 토큰은 이 브라우저(localStorage)에만 저장되고 어디에도 올라가지 않습니다.
const TOKEN_KEY = 'nia-gh-token';
const WORKFLOW = 'collect.yml';
const getToken = () => { try { return localStorage.getItem(TOKEN_KEY) || ''; } catch { return ''; } };
const setToken = (v) => { try { v ? localStorage.setItem(TOKEN_KEY, v) : localStorage.removeItem(TOKEN_KEY); } catch {} };

async function gh(path, opt = {}) {
  const r = await fetch(`https://api.github.com${path}`, {
    ...opt,
    headers: { Accept: 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28', Authorization: `Bearer ${getToken()}`, ...(opt.headers || {}) },
  });
  if (!r.ok) {
    let m = ''; try { m = (await r.json()).message; } catch {}
    const e = new Error(m || `HTTP ${r.status}`); e.status = r.status; throw e;
  }
  return r.status === 204 ? null : r.json();
}

function modal(html) {
  const bg = document.createElement('div'); bg.className = 'modal-bg';
  bg.innerHTML = `<div class="modal" role="dialog" aria-modal="true">${html}</div>`;
  const close = () => { bg.remove(); document.removeEventListener('keydown', onKey); };
  const onKey = (e) => { if (e.key === 'Escape') close(); };
  bg.addEventListener('click', (e) => { if (e.target === bg || e.target.closest('[data-close]')) close(); });
  document.addEventListener('keydown', onKey);
  document.body.append(bg);
  setTimeout(() => bg.querySelector('input, button.btn-primary')?.focus(), 30);
  return { el: bg, close };
}

export function initHeader(ctx) {
  initTheme();
  const btn = $('#collectBtn');
  if (!btn) return;
  btn.addEventListener('click', () => openCollect(ctx));
}

function openCollect(ctx) {
  const { owner, name } = repoInfo(ctx.meta);
  const actionsUrl = `https://github.com/${owner}/${name}/actions/workflows/${WORKFLOW}`;
  const has = !!getToken();
  const enabled = (ctx.sources || []).filter((s) => s.enabled !== false);
  const opts = enabled
    .map((s) => `<option value="${esc(s.id)}">${s.no}. ${esc(s.orgFull)} · ${esc(s.board)}</option>`).join('');
  const m = modal(`
    <div class="modal-h"><span class="ic lav">${icon('refresh')}</span><h2>지금 수집하기</h2><button class="btn btn-ghost btn-icon" data-close aria-label="닫기">${icon('x')}</button></div>
    <div class="modal-b">
      <p>매일 13시 자동 수집과 같은 작업을 지금 바로 실행합니다. 보통 <b>3~6분</b> 뒤 화면에 반영됩니다.</p>
      <div class="field"><label for="cTarget">수집 대상</label>
        <select id="cTarget"><option value="">전체 (${enabled.length}개 게시판)</option>${opts}</select></div>
      <div class="field" id="tokField" ${has ? 'hidden' : ''}>
        <label for="cToken">GitHub 토큰</label>
        <input id="cToken" type="password" autocomplete="off" placeholder="github_pat_…" spellcheck="false">
      </div>
      <div class="note" id="tokHelp" ${has ? 'hidden' : ''}>
        이 사이트에는 서버가 없어서, 수집 실행은 <b>저장소에 권한이 있는 GitHub 토큰</b>으로 요청합니다.
        토큰은 <b>이 브라우저에만</b> 저장됩니다. 처음 한 번만 만들면 됩니다.
        <ol>
          <li><a href="https://github.com/settings/personal-access-tokens/new" target="_blank" rel="noopener">토큰 만들기 화면</a> 열기 (GitHub 로그인)</li>
          <li>Repository access → <b>Only select repositories</b> → <code>${esc(owner)}/${esc(name)}</code></li>
          <li>Permissions → Repository → <b>Actions: Read and write</b></li>
          <li>Generate token → 복사해서 위 칸에 붙여넣기</li>
        </ol>
      </div>
      <div id="tokSaved" class="small muted" ${has ? '' : 'hidden'}>이 브라우저에 저장된 토큰을 사용합니다. <a href="#" id="tokForget" class="lnk">토큰 지우기</a></div>
      <ul class="steps" id="cSteps" hidden></ul>
    </div>
    <div class="modal-f">
      <a class="btn" href="${actionsUrl}" target="_blank" rel="noopener">GitHub에서 직접 실행 ${icon('ext')}</a>
      <button class="btn btn-primary" id="cGo">${icon('refresh')} 수집 시작</button>
    </div>`);
  const el = m.el;
  $('#tokForget', el)?.addEventListener('click', (e) => {
    e.preventDefault(); setToken(''); showTokenUI(el, false); $('#cToken', el).value = '';
  });
  $('#cGo', el).addEventListener('click', async () => {
    const tokIn = $('#cToken', el);
    if (!getToken()) {
      const v = (tokIn.value || '').trim();
      if (!v) { tokIn.focus(); toast('GitHub 토큰을 넣어 주세요', 'err'); return; }
      setToken(v);
    }
    showTokenUI(el, true);
    const only = $('#cTarget', el).value;
    const go = $('#cGo', el); go.disabled = true; go.innerHTML = `<span class="spin">${icon('refresh')}</span> 진행 중`;
    await runCollect({ owner, name, only, el, ctx, actionsUrl });
    go.disabled = false; go.innerHTML = `${icon('refresh')} 다시 수집`;
  });
}

// 토큰이 저장돼 있으면 입력칸·안내를 숨기고 '저장된 토큰 사용' 문구만 보인다
function showTokenUI(el, saved) {
  $('#tokField', el).hidden = saved; $('#tokHelp', el).hidden = saved; $('#tokSaved', el).hidden = !saved;
}

async function runCollect({ owner, name, only, el, ctx, actionsUrl }) {
  const stepsEl = $('#cSteps', el); stepsEl.hidden = false;
  const oldErr = el.querySelector('.errbox'); if (oldErr) oldErr.hidden = true;
  const labels = ['수집 요청', '실행 대기', '공고 수집', '데이터 저장·화면 배포', '새 데이터 불러오기'];
  const state = labels.map(() => '');
  const draw = (msg) => {
    stepsEl.innerHTML = labels.map((l, i) => `<li class="${state[i]}"><span class="ic">${state[i] === 'done' ? '✓' : state[i] === 'err' ? '!' : ''}</span>${l}${i === state.findIndex((x) => x === 'now') && msg ? ` <span class="small muted">· ${esc(msg)}</span>` : ''}</li>`).join('');
  };
  const set = (i, s, msg) => { for (let k = 0; k < i; k++) if (state[k] !== 'err') state[k] = 'done'; state[i] = s; draw(msg); };
  const startedAt = Date.now();
  try {
    set(0, 'now');
    await gh(`/repos/${owner}/${name}/actions/workflows/${WORKFLOW}/dispatches`, {
      method: 'POST', body: JSON.stringify({ ref: 'main', inputs: only ? { only } : {} }),
    });
    set(1, 'now', '실행을 찾는 중');
    // 방금 만든 실행 찾기
    let run = null;
    for (let i = 0; i < 30 && !run; i++) {
      await sleep(3000);
      const r = await gh(`/repos/${owner}/${name}/actions/workflows/${WORKFLOW}/runs?event=workflow_dispatch&per_page=5`);
      run = (r.workflow_runs || []).find((x) => new Date(x.created_at).getTime() > startedAt - 60000);
    }
    if (!run) throw new Error('실행이 시작되지 않았습니다. GitHub Actions 화면을 확인해 주세요.');
    // 진행 상황 추적
    for (;;) {
      const r = await gh(`/repos/${owner}/${name}/actions/runs/${run.id}`);
      if (r.status === 'queued' || r.status === 'waiting' || r.status === 'pending') {
        set(1, 'now', '앞선 수집이 끝나기를 기다리는 중일 수 있습니다');
      } else if (r.status === 'in_progress') {
        let job = null; let step = '';
        try {
          const j = await gh(`/repos/${owner}/${name}/actions/runs/${run.id}/jobs`);
          job = (j.jobs || []).find((x) => x.status === 'in_progress') || null;
          step = (job?.steps || []).find((s) => s.status === 'in_progress')?.name || '';
        } catch {}
        if (job?.name === 'deploy' || /데이터 저장|사이트|pages|artifact/i.test(step)) set(3, 'now', step || '사이트 배포');
        else set(2, 'now', step);
      } else if (r.status === 'completed') {
        if (r.conclusion !== 'success') {
          const i = state.findIndex((x) => x === 'now'); set(i < 0 ? 2 : i, 'err');
          throw new Error(`수집 실행이 '${r.conclusion}' 상태로 끝났습니다. 자세한 내용은 GitHub에서 확인해 주세요.`);
        }
        break;
      }
      if (Date.now() - startedAt > 25 * 60000) throw new Error('25분이 지나도 끝나지 않았습니다. GitHub Actions 화면을 확인해 주세요.');
      await sleep(5000);
    }
    set(4, 'now', '배포 반영을 기다리는 중');
    const before = ctx.meta?.generatedAt;
    let fresh = null;
    for (let i = 0; i < 24; i++) {
      fresh = await loadJSON('data/meta.json').catch(() => null);
      if (fresh && fresh.generatedAt !== before) break;
      await sleep(5000);
    }
    state[4] = 'done'; draw();
    const n = fresh?.lastRun?.new ?? 0;
    toast(`수집 완료 · 신규 ${n}건`);
    setTimeout(() => location.reload(), 1200);
  } catch (e) {
    const i = state.findIndex((x) => x === 'now'); if (i >= 0) { state[i] = 'err'; draw(); }
    let msg = e.message;
    if (e.status === 401) {
      msg = '토큰이 올바르지 않거나 만료되었습니다. 새 토큰을 넣어 주세요.';
      setToken(''); showTokenUI(el, false); $('#cToken', el).value = '';
    }
    else if (e.status === 403 || e.status === 404) msg = `토큰에 이 저장소의 'Actions: Read and write' 권한이 없습니다. (${e.message})`;
    let box = el.querySelector('.errbox');
    if (!box) { box = document.createElement('div'); box.className = 'errbox'; stepsEl.after(box); }
    box.hidden = false;
    box.innerHTML = `${esc(msg)} <a href="${esc(actionsUrl)}" target="_blank" rel="noopener">GitHub Actions 열기</a>`;
  }
}
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
