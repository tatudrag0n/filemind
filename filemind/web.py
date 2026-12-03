"""ローカルWebダッシュボード (標準ライブラリのみ)."""

from __future__ import annotations

import json
import threading
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .config import folder_of, state_dir
from .executor import apply_plan, undo_run
from .llm import LocalLLM, active_model_label, list_models, resolve_model_spec
from .planner import Plan, build_plan
from .state import Store

_STATE: dict[str, Any] = {"plan": None, "lock": threading.Lock(), "cfg": None, "roots": [], "ai_mode": "auto"}


def _store_path(cfg: dict) -> Path:
    return state_dir(cfg) / "filemind.db"


HTML = r"""<!DOCTYPE html>
<html lang="ja">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>FileMind — ローカルAIファイル整理</title>
<style>
  :root{
    --bg:#0b0f14; --panel:#121821; --panel2:#18202b; --line:#243040;
    --fg:#e6edf5; --muted:#8fa3b8; --accent:#4cc2ff; --ok:#3ddc97; --warn:#ffb84d; --err:#ff6b6b;
  }
  *{box-sizing:border-box}
  body{margin:0;background:radial-gradient(1200px 600px at 20% -10%,#16263a 0%,var(--bg) 60%);
       color:var(--fg);font-family:"Segoe UI",system-ui,-apple-system,"Hiragino Sans","Noto Sans JP",sans-serif}
  header{padding:22px 28px 10px;display:flex;align-items:baseline;gap:14px;flex-wrap:wrap}
  h1{font-size:20px;margin:0;letter-spacing:.02em}
  h1 span{color:var(--accent)}
  .sub{color:var(--muted);font-size:13px}
  main{padding:8px 28px 40px;max-width:1280px;margin:0 auto}
  .grid{display:grid;gap:14px;grid-template-columns:repeat(auto-fit,minmax(220px,1fr));margin:14px 0}
  .card{background:linear-gradient(180deg,var(--panel),var(--panel2));border:1px solid var(--line);
        border-radius:14px;padding:16px 18px}
  .card .k{color:var(--muted);font-size:12px;text-transform:uppercase;letter-spacing:.08em}
  .card .v{font-size:26px;font-weight:600;margin-top:6px}
  .card .n{color:var(--muted);font-size:12px;margin-top:4px}
  .bar{display:flex;gap:10px;flex-wrap:wrap;align-items:center;margin:10px 0 18px}
  button{background:var(--panel2);color:var(--fg);border:1px solid var(--line);border-radius:10px;
         padding:10px 16px;font-size:14px;cursor:pointer;transition:.15s}
  button:hover{border-color:var(--accent);color:#fff}
  button.primary{background:linear-gradient(180deg,#1b6fa8,#14527c);border-color:#2b8fd0}
  button.danger{border-color:#6b2b2b}
  button:disabled{opacity:.45;cursor:not-allowed}
  select,input{background:var(--panel2);color:var(--fg);border:1px solid var(--line);
               border-radius:8px;padding:8px 10px;font-size:13px}
  table{width:100%;border-collapse:collapse;font-size:13px}
  th,td{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);vertical-align:top}
  th{color:var(--muted);font-weight:500;font-size:12px;text-transform:uppercase;letter-spacing:.05em}
  tr:hover td{background:#151d27}
  .pill{display:inline-block;padding:2px 8px;border-radius:999px;font-size:11px;border:1px solid var(--line)}
  .pill.move{color:var(--ok);border-color:#1f5c42}
  .pill.review{color:var(--warn);border-color:#5c4a1f}
  .pill.keep{color:var(--muted)}
  .pill.ai{color:var(--accent);border-color:#1f4a5c}
  .pill.rule{color:#c9a6ff;border-color:#3f2f5c}
  .mono{font-family:"Cascadia Code",Consolas,monospace;font-size:12px;color:var(--muted)}
  #toast{position:fixed;right:20px;bottom:20px;background:#16202c;border:1px solid var(--line);
         border-radius:12px;padding:12px 16px;opacity:0;transform:translateY(8px);transition:.25s;max-width:420px}
  #toast.show{opacity:1;transform:none}
  .muted{color:var(--muted)}
  .right{text-align:right}
  details summary{cursor:pointer;color:var(--muted);font-size:13px}
</style>
</head>
<body>
<header>
  <h1>File<span>Mind</span></h1>
  <div class="sub" id="sub">ローカルAIでファイルを自動整理</div>
</header>
<main>
  <div class="grid">
    <div class="card"><div class="k">AIバックエンド</div><div class="v" id="ai-name">—</div><div class="n" id="ai-detail">確認中</div></div>
    <div class="card"><div class="k">対象ファイル</div><div class="v" id="st-total">0</div><div class="n" id="st-roots">—</div></div>
    <div class="card"><div class="k">移動予定</div><div class="v" id="st-moves">0</div><div class="n" id="st-review">要確認 0</div></div>
    <div class="card"><div class="k">累計移動</div><div class="v" id="st-done">0</div><div class="n" id="st-errors">エラー 0</div></div>
  </div>

  <div class="bar">
    <select id="model" title="使うローカルモデル">
      <option value="">読み込み中…</option>
    </select>
    <select id="ai-mode">
      <option value="auto">AI: auto（ルール優先）</option>
      <option value="always">AI: always（全件AI判定）</option>
      <option value="off">AI: off（ルールのみ）</option>
    </select>
    <button class="primary" id="btn-plan">計画を作る</button>
    <button id="btn-apply" disabled>実行する</button>
    <button class="danger" id="btn-undo">直前の実行を取り消す</button>
    <button id="btn-refresh">再読み込み</button>
  </div>

  <div class="card" style="padding:10px 18px">
    <details>
      <summary>対象フォルダ</summary>
      <div id="roots" class="mono" style="margin-top:8px"></div>
    </details>
  </div>

  <div class="card" style="margin-top:14px">
    <table>
      <thead><tr><th>操作</th><th>カテゴリ</th><th>ファイル</th><th>移動先</th><th>判定</th><th class="right">確信度</th></tr></thead>
      <tbody id="rows"><tr><td colspan="6" class="muted">「計画を作る」を押してください</td></tr></tbody>
    </table>
  </div>

  <div class="card" style="margin-top:14px">
    <div class="k" style="color:var(--muted);font-size:12px;margin-bottom:8px">最近の操作</div>
    <table><tbody id="activity"><tr><td class="muted">履歴なし</td></tr></tbody></table>
  </div>
</main>
<div id="toast"></div>
<script>
const $ = (id) => document.getElementById(id);
let plan = null;

function toast(msg, ms = 3200) {
  const t = $('toast'); t.textContent = msg; t.classList.add('show');
  clearTimeout(window.__tt); window.__tt = setTimeout(() => t.classList.remove('show'), ms);
}
function esc(s){ return String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c])); }

async function api(path, body) {
  const res = await fetch(path, {
    method: body ? 'POST' : 'GET',
    headers: {'Content-Type': 'application/json'},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function loadModels() {
  try {
    const m = await api('/api/models');
    const usable = (m.models || []).filter(x => x.available && x.provider !== 'none');
    const sel = $('model');
    sel.innerHTML = usable.length
      ? usable.map(x => `<option value="${esc(x.id)}"${x.id === m.default ? ' selected' : ''}>${esc(x.label)}</option>`).join('')
      : '<option value="">(ローカルモデル未検出)</option>';
  } catch (e) { /* モデル一覧が取れなくても操作は続けられる */ }
}

async function refresh() {
  const s = await api('/api/status');
  $('ai-name').textContent = s.ai.available ? (s.ai.model || s.ai.provider) : '未接続';
  $('ai-detail').textContent = (s.model_label ? s.model_label + ' / ' : '') + s.ai.detail;
  $('st-done').textContent = s.stats.moved;
  $('st-errors').textContent = 'エラー ' + s.stats.errors;
  $('st-roots').textContent = s.roots.length ? s.roots.join(' / ') : '未設定';
  $('roots').textContent = s.roots.join('\n') || '(未設定)';
  $('activity').innerHTML = s.activity.length
    ? s.activity.map(a => `<tr><td class="mono">${esc(a.ts)}</td><td><span class="pill ${a.status==='ok'?'move':'review'}">${esc(a.op)}</span></td>
        <td>${esc(a.category || '')}</td><td class="mono">${esc((a.dst||a.src||'').split(/[\\\\/]/).pop())}</td></tr>`).join('')
    : '<tr><td class="muted">履歴なし</td></tr>';
  if (!plan) { $('st-total').textContent = '—'; $('st-moves').textContent = '—'; }
}

function renderPlan(p) {
  plan = p;
  const st = p.stats;
  $('st-total').textContent = st.total;
  $('st-moves').textContent = st.moves;
  $('st-review').textContent = '要確認 ' + (st.by_action.review || 0);
  $('btn-apply').disabled = st.moves === 0;
  const rows = p.items.slice(0, 400).map(i => {
    const dest = i.dest.split(/[\\\\/]/).slice(-2, -1)[0] || '';
    const src = i.src.split(/[\\\\/]/).pop();
    return `<tr>
      <td><span class="pill ${i.action}">${esc(i.action)}</span></td>
      <td>${esc(i.category)}</td>
      <td class="mono">${esc(src)}</td>
      <td class="mono">${esc(dest)}/</td>
      <td><span class="pill ${i.source.startsWith('rule') ? 'rule' : 'ai'}">${esc(i.source)}</span>
          <div class="muted" style="font-size:11px;margin-top:2px">${esc(i.reason)}</div></td>
      <td class="right">${(i.confidence*100).toFixed(0)}%</td>
    </tr>`;
  }).join('');
  $('rows').innerHTML = rows || '<tr><td colspan="6" class="muted">対象ファイルがありません</td></tr>';
}

$('btn-plan').onclick = async () => {
  const btn = $('btn-plan'); btn.disabled = true; btn.textContent = '判定中...';
  try {
    const p = await api('/api/plan', {ai_mode: $('ai-mode').value, model: $('model').value || null});
    renderPlan(p);
    toast(`計画: ${p.stats.moves}件を移動予定`);
  } catch (e) { toast('失敗: ' + e.message); }
  finally { btn.disabled = false; btn.textContent = '計画を作る'; }
};

$('btn-apply').onclick = async () => {
  if (!plan) return;
  if (!confirm(`本当に ${plan.stats.moves} 件を移動しますか？\n（undo で取り消せます）`)) return;
  const btn = $('btn-apply'); btn.disabled = true;
  try {
    const r = await api('/api/apply', {});
    toast(`完了 run#${r.run_id}: 移動 ${r.moved} / 重複 ${r.duplicates} / エラー ${r.errors}`);
    plan = null; $('rows').innerHTML = '<tr><td colspan="6" class="muted">実行しました。「計画を作る」で再走査できます</td></tr>';
    refresh();
  } catch (e) { toast('失敗: ' + e.message); btn.disabled = false; }
};

$('btn-undo').onclick = async () => {
  if (!confirm('直前の実行を取り消しますか？')) return;
  try {
    const r = await api('/api/undo', {});
    toast(r.ok ? `取り消し: ${r.restored}件を戻しました（失敗 ${r.failed}）` : r.error);
    refresh();
  } catch (e) { toast('失敗: ' + e.message); }
};

$('btn-refresh').onclick = () => { refresh(); loadModels(); };
refresh();
loadModels();
</script>
</body>
</html>
"""


class Handler(BaseHTTPRequestHandler):
    server_version = "FileMind/0.1"

    # ---- helpers ------------------------------------------------------
    def _is_local(self) -> bool:
        return self.client_address[0] in {"127.0.0.1", "::1"}

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, payload: dict) -> None:
        self._send(code, json.dumps(payload, ensure_ascii=False).encode("utf-8"))

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length") or 0)
        if not length:
            return {}
        try:
            return json.loads(self.rfile.read(length).decode("utf-8"))
        except (json.JSONDecodeError, UnicodeDecodeError):
            return {}

    def log_message(self, fmt: str, *args: Any) -> None:  # noqa: A003
        return

    # ---- routes -------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        if not self._is_local():
            self._json(403, {"error": "localhost only"})
            return
        path = self.path.split("?")[0]
        if path in {"/", "/index.html"}:
            self._send(200, HTML.encode("utf-8"), "text/html; charset=utf-8")
            return
        if path == "/api/status":
            self._json(200, self._status())
            return
        if path == "/api/models":
            cfg = _STATE["cfg"]
            self._json(
                200,
                {
                    "default": (cfg.get("model", {}) or {}).get("default"),
                    "active": active_model_label(cfg),
                    "models": list_models(cfg),
                },
            )
            return
        self._json(404, {"error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if not self._is_local():
            self._json(403, {"error": "localhost only"})
            return
        path = self.path.split("?")[0]
        body = self._read_json()
        try:
            if path == "/api/plan":
                self._json(200, self._plan(body))
            elif path == "/api/apply":
                self._json(200, self._apply(body))
            elif path == "/api/undo":
                self._json(200, self._undo())
            else:
                self._json(404, {"error": "not found"})
        except Exception as exc:  # noqa: BLE001
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    # ---- actions ------------------------------------------------------
    def _status(self) -> dict:
        cfg = _STATE["cfg"]
        llm = LocalLLM(cfg)
        with Store(_store_path(cfg)) as store:
            stats = store.stats()
            activity = [
                {
                    "ts": (row["ts"] or "")[:19],
                    "op": row["op"],
                    "status": row["status"],
                    "category": row["category"],
                    "dst": row["dst"],
                    "src": row["src"],
                }
                for row in store.recent_actions(15)
            ]
        return {
            "ai": llm.status(),
            "model_label": active_model_label(cfg),
            "stats": stats,
            "roots": _STATE["roots"],
            "activity": activity,
            "categories": [{"name": c["name"], "folder": folder_of(cfg, c["name"])} for c in cfg.get("categories", [])],
        }

    def _plan(self, body: dict) -> dict:
        cfg = resolve_model_spec(_STATE["cfg"], body.get("model"))
        ai_mode = str(body.get("ai_mode") or _STATE["ai_mode"])
        roots = _STATE["roots"]
        if not roots:
            raise ValueError("対象フォルダが未設定です（config.yaml の paths.watch）")
        llm = None if ai_mode == "off" else LocalLLM(cfg)
        plan = build_plan(roots, cfg, ai_mode=ai_mode, recursive=bool(body.get("recursive", True)), llm=llm)
        with _STATE["lock"]:
            _STATE["plan"] = plan
        return plan.to_dict()

    def _apply(self, body: dict) -> dict:
        with _STATE["lock"]:
            plan: Plan | None = _STATE["plan"]
        if plan is None:
            raise ValueError("先に計画を作ってください")
        cfg = _STATE["cfg"]
        with Store(_store_path(cfg)) as store:
            result = apply_plan(plan, cfg, store, dry_run=False)
        with _STATE["lock"]:
            _STATE["plan"] = None
        return result.to_dict()

    def _undo(self) -> dict:
        cfg = _STATE["cfg"]
        with Store(_store_path(cfg)) as store:
            return undo_run(store, run_id=None, dry_run=False)


def serve(cfg: dict, roots: list[str], host: str = "127.0.0.1", port: int = 8765,
          ai_mode: str = "auto", open_browser: bool = False) -> int:
    _STATE["cfg"] = cfg
    _STATE["roots"] = roots
    _STATE["ai_mode"] = ai_mode

    httpd = ThreadingHTTPServer((host, port), Handler)
    url = f"http://{host}:{port}"
    print(f"FileMind dashboard: {url}")
    print(f"対象: {', '.join(roots) if roots else '(未設定: config.yaml の paths.watch)'}")
    print("停止: Ctrl+C")
    if open_browser:
        threading.Timer(0.8, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n停止します")
    finally:
        httpd.server_close()
    return 0
