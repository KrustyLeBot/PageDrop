"""The HTML pages the app itself serves: the login, the admin page and a protected page's password form. The admin page is one screen; it talks
to the JSON API with fetch, so nothing reloads. No build step, no framework. The UI text is French."""
from __future__ import annotations

import json
from html import escape

STYLE = r"""
:root{--bg:#f7f7f8;--card:#fff;--text:#18181b;--muted:#71717a;--line:#e4e4e7;--soft:#f4f4f5;--accent:#4f46e5;
--accent-soft:#eef2ff;--pub:#15803d;--pub-soft:#dcfce7;--priv:#b45309;--priv-soft:#fef3c7;--err:#dc2626;
--shadow:0 1px 2px rgba(0,0,0,.04),0 4px 16px rgba(0,0,0,.04)}
@media (prefers-color-scheme:dark){:root{--bg:#0c0c0e;--card:#16161a;--text:#ececf1;--muted:#8b8b96;--line:#26262c;
--soft:#1d1d22;--accent:#818cf8;--accent-soft:#1e1b3a;--pub:#4ade80;--pub-soft:#11281a;--priv:#fbbf24;
--priv-soft:#2a210c;--err:#f87171;--shadow:none}}
*{box-sizing:border-box}
html{-webkit-text-size-adjust:100%}
body{margin:0;font:15px/1.5 ui-sans-serif,system-ui,-apple-system,"Segoe UI",Roboto,sans-serif;background:var(--bg);
color:var(--text);-webkit-font-smoothing:antialiased}
a{color:inherit}
button,input{font:inherit;color:inherit}
.wrap{max-width:760px;margin:0 auto;padding:28px 20px 60px}
.top{display:flex;align-items:center;justify-content:space-between;margin-bottom:22px}
.brand{font-weight:700;font-size:18px;letter-spacing:-.01em;display:flex;align-items:center;gap:10px}
.dot{width:10px;height:10px;border-radius:3px;background:var(--accent)}
.card{background:var(--card);border:1px solid var(--line);border-radius:14px;box-shadow:var(--shadow)}
.btn{display:inline-flex;align-items:center;gap:6px;border:1px solid var(--line);background:var(--card);
border-radius:9px;padding:7px 12px;cursor:pointer;transition:background .15s,border-color .15s,opacity .15s;
white-space:nowrap}
.btn:hover{background:var(--soft)}
.btn.primary{background:var(--accent);border-color:var(--accent);color:#fff;font-weight:600}
.btn.primary:hover{opacity:.92}
.btn.danger{color:var(--err)}
.btn:disabled{opacity:.5;cursor:default}
.btn.sm{padding:4px 10px;font-size:13px}
.input{width:100%;border:1px solid var(--line);background:var(--card);border-radius:9px;padding:8px 11px;outline:none;
transition:border-color .15s,box-shadow .15s}
.input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.seg{display:inline-flex;background:var(--soft);border-radius:9px;padding:3px;gap:2px}
.seg button{border:0;background:transparent;border-radius:7px;padding:5px 12px;cursor:pointer;color:var(--muted);
transition:background .15s,color .15s}
.seg button.on{background:var(--card);color:var(--text);box-shadow:0 1px 2px rgba(0,0,0,.08);font-weight:600}
.drop{padding:26px;text-align:center;border:1.5px dashed var(--line);border-radius:12px;cursor:pointer;
transition:border-color .15s,background .15s}
.drop:hover,.drop.over{border-color:var(--accent);background:var(--accent-soft)}
.drop b{color:var(--accent)}
.muted{color:var(--muted)}
.small{font-size:13px}
.upload{padding:18px}
.form{display:none;gap:12px;flex-direction:column}
.form.show{display:flex}
.line{display:flex;gap:10px;align-items:center;flex-wrap:wrap}
.prefix{display:flex;align-items:center;border:1px solid var(--line);border-radius:9px;overflow:hidden;flex:1;
min-width:220px;transition:border-color .15s,box-shadow .15s}
.prefix:focus-within{border-color:var(--accent);box-shadow:0 0 0 3px var(--accent-soft)}
.prefix span{padding:8px 0 8px 11px;color:var(--muted);white-space:nowrap}
.prefix input{border:0;outline:0;background:transparent;padding:8px 11px 8px 1px;flex:1;min-width:60px}
.bar{height:3px;background:var(--soft);border-radius:3px;overflow:hidden;display:none}
.bar.show{display:block}
.bar i{display:block;height:100%;width:0;background:var(--accent);transition:width .2s}
h2{font-size:13px;text-transform:uppercase;letter-spacing:.06em;color:var(--muted);margin:30px 4px 10px;font-weight:600}
.list>.item+.item{border-top:1px solid var(--line)}
.item{padding:14px 18px}
.row{display:flex;align-items:center;gap:12px}
.name{flex:1;min-width:0}
.name a{font-weight:600;text-decoration:none}
.name a:hover{text-decoration:underline}
.name .small{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.badge{font-size:12px;font-weight:600;padding:2px 9px;border-radius:99px;white-space:nowrap}
.badge.public{color:var(--pub);background:var(--pub-soft)}
.badge.private{color:var(--priv);background:var(--priv-soft)}
.badge.lock{color:var(--accent);background:var(--accent-soft)}
.pw{flex:1;min-width:200px;font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
.edit{display:grid;grid-template-rows:0fr;transition:grid-template-rows .2s ease}
.edit>div{overflow:hidden}
.item.open .edit{grid-template-rows:1fr}
.edit .inner{padding-top:14px;display:flex;flex-direction:column;gap:12px}
.empty{padding:40px 20px;text-align:center}
.toast{position:fixed;left:50%;bottom:24px;transform:translate(-50%,20px);opacity:0;background:var(--text);
color:var(--bg);padding:10px 16px;border-radius:10px;font-size:14px;transition:opacity .2s,transform .2s;
pointer-events:none;max-width:90vw}
.toast.show{opacity:1;transform:translate(-50%,0)}
.toast.err{background:var(--err);color:#fff}
.login{max-width:360px;margin:14vh auto 0;padding:0 20px}
.login .card{padding:26px;display:flex;flex-direction:column;gap:14px}
.login label{font-size:13px;font-weight:600;display:block;margin-bottom:5px}
.error{color:var(--err);font-size:14px}
@media (max-width:560px){.row{flex-wrap:wrap}.name{flex-basis:100%}}
"""


def layout(title: str, body: str) -> str:
    return ('<!doctype html><html lang="fr"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1"><meta name="robots" content="noindex">'
            '<link rel="icon" href="data:,">'
            f"<title>{escape(title)}</title><style>{STYLE}</style></head><body>{body}</body></html>")


def login(title: str, next_url: str, error: str | None) -> str:
    message = f'<div class="error">{escape(error)}</div>' if error else ""
    body = f"""<div class="login"><div class="brand" style="margin-bottom:18px"><span class="dot"></span>{escape(title)}</div>
<form class="card" method="post" action="/login">
<input type="hidden" name="next" value="{escape(next_url)}">
<div><label for="u">Utilisateur</label><input class="input" id="u" name="user" autocomplete="username" required autofocus></div>
<div><label for="p">Mot de passe</label><input class="input" id="p" type="password" name="password"
autocomplete="current-password" required></div>
{message}<button class="btn primary" type="submit" style="justify-content:center">Se connecter</button></form></div>"""
    return layout(title, body)


def unlock(title: str, name: str, action: str, error: str | None) -> str:
    message = f'<div class="error">{escape(error)}</div>' if error else ""
    body = f"""<div class="login"><div class="brand" style="margin-bottom:18px"><span class="dot"></span>{escape(name)}</div>
<form class="card" method="post" action="{escape(action)}">
<div class="muted small">Cette page est protégée par un mot de passe.</div>
<div><label for="p">Mot de passe</label><input class="input" id="p" type="password" name="password"
autocomplete="current-password" required autofocus></div>
{message}<button class="btn primary" type="submit" style="justify-content:center">Ouvrir</button></form></div>"""
    return layout(name, body)


def admin(title: str, user: str, csrf: str, max_mb: int) -> str:
    settings = escape(json.dumps({"csrf": csrf, "maxMb": max_mb}))
    body = f"""<div class="wrap" id="app" data-settings="{settings}">
<div class="top"><div class="brand"><span class="dot"></span>{escape(title)}</div>
<form method="post" action="/logout" class="line"><span class="muted small">{escape(user)}</span>
<input type="hidden" name="csrf" value="{escape(csrf)}"><button class="btn sm" type="submit">Déconnexion</button></form></div>

<div class="card upload">
<input type="file" id="file" accept=".html,.htm,.zip" hidden>
<div class="drop" id="drop"><b>Choisir un fichier</b> ou le glisser ici
<div class="muted small">Un .html, ou un .zip contenant un index.html · {max_mb} Mo max</div></div>
<div class="form" id="form">
<div class="line"><span class="small" id="picked"></span></div>
<div class="line"><div class="prefix"><span id="prefix">/private/</span><input id="name" placeholder="taiwan-voyage"
spellcheck="false" autocomplete="off"></div>
<div class="seg" id="vis"><button type="button" data-v="private" class="on">Privé</button>
<button type="button" data-v="public">Public</button></div></div>
<div class="line"><input class="input pw" id="pw" placeholder="Mot de passe (optionnel)" spellcheck="false"
autocomplete="off"><button class="btn sm" type="button" id="gen">Générer</button></div>
<div class="bar" id="bar"><i></i></div>
<div class="line" style="justify-content:flex-end"><button class="btn" type="button" id="cancel">Annuler</button>
<button class="btn primary" type="button" id="publish">Publier</button></div>
</div></div>

<h2 id="count">Pages</h2>
<div class="card list" id="list"><div class="empty muted">Chargement…</div></div>
</div>
<div class="toast" id="toast"></div>
<script>{SCRIPT}</script>"""
    return layout(title, body)


SCRIPT = r"""
const S = JSON.parse(document.getElementById("app").dataset.settings);
const $ = id => document.getElementById(id);
const NAME = /^[a-z0-9](?:[a-z0-9-]{0,62}[a-z0-9])?$/;
let sites = [], openName = null, picked = null, vis = "private";

function toast(text, error) {
  const t = $("toast"); t.textContent = text; t.className = "toast show" + (error ? " err" : "");
  clearTimeout(toast.t); toast.t = setTimeout(() => t.className = "toast", error ? 4500 : 2200);
}
function slug(s) {
  return s.replace(/\.[^.]+$/, "").normalize("NFKD").replace(/[\u0300-\u036f]/g, "").toLowerCase()
    .replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 64).replace(/-+$/, "");
}
function size(n) {
  const u = ["o", "Ko", "Mo", "Go"]; let i = 0;
  while (n >= 1024 && i < 3) { n /= 1024; i++; }
  return (i ? n.toFixed(1) : n) + " " + u[i];
}
function when(ts) {
  return new Date(ts * 1000).toLocaleString("fr-FR", {day: "2-digit", month: "short", year: "numeric",
    hour: "2-digit", minute: "2-digit"});
}
function generate() {
  // no look-alike characters (0/O, 1/l/I), easy to read out or type
  const abc = "abcdefghjkmnpqrstuvwxyzABCDEFGHJKMNPQRSTUVWXYZ23456789", out = [];
  const bytes = crypto.getRandomValues(new Uint8Array(64));
  for (const b of bytes) if (b < 216 && out.length < 16) out.push(abc[b % 54]);  // 216 = 4 * 54: no bias
  return out.join("");
}
function el(tag, attrs, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v); else if (v !== null && v !== undefined) e.setAttribute(k, v);
  }
  for (const k of kids) if (k !== null && k !== undefined) e.append(k);
  return e;
}

// fetch for JSON; send() for uploads, with progress
async function api(method, url, body) {
  const r = await fetch(url, {method, headers: {"X-CSRF": S.csrf, "Content-Type": "application/json"},
    body: body ? JSON.stringify(body) : undefined});
  return handle(r.status, await r.text());
}
function send(url, form, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url); x.setRequestHeader("X-CSRF", S.csrf);
    x.upload.onprogress = e => e.lengthComputable && onProgress(e.loaded / e.total);
    x.onload = () => { try { resolve(handle(x.status, x.responseText)); } catch (e) { reject(e); } };
    x.onerror = () => reject(new Error("Connexion perdue."));
    x.send(form);
  });
}
function handle(status, text) {
  let data = {}; try { data = JSON.parse(text); } catch (e) {}
  if (status === 401) { location.href = "/login"; throw new Error("Session expirée."); }
  if (status >= 400) throw new Error(data.error || "Erreur " + status);
  return data;
}

async function copy(text) {
  try {
    await navigator.clipboard.writeText(text);
  } catch (e) {
    // no Clipboard API over plain http (LAN): the old way
    const t = el("textarea", {style: "position:fixed;opacity:0"}); t.value = text;
    document.body.append(t); t.select(); document.execCommand("copy"); t.remove();
  }
  toast(text.startsWith("http") ? "Lien copié" : "Mot de passe copié");
}

async function load() {
  try { sites = (await api("GET", "/api/sites")).sites; render(); }
  catch (e) { toast(e.message, true); }
}

function render() {
  $("count").textContent = sites.length ? `Pages (${sites.length})` : "Pages";
  const list = $("list"); list.replaceChildren();
  if (!sites.length) { list.append(el("div", {class: "empty muted"}, "Aucune page pour l’instant.")); return; }
  for (const s of sites) list.append(item(s));
}

function item(s) {
  let v = s.visibility, replaceFile = null;
  const nameInput = el("input", {value: s.name, spellcheck: "false", autocomplete: "off"});
  const prefix = el("span", {}, `/${v}/`);
  const seg = el("div", {class: "seg"});
  for (const [key, label] of [["private", "Privé"], ["public", "Public"]]) {
    seg.append(el("button", {type: "button", class: key === v ? "on" : "", onclick: e => {
      v = key; prefix.textContent = `/${v}/`; notePw();
      seg.querySelectorAll("button").forEach(b => b.classList.toggle("on", b === e.currentTarget));
    }}, label));
  }
  const fileInput = el("input", {type: "file", accept: ".html,.htm,.zip", hidden: ""});
  const fileLabel = el("span", {class: "muted small"}, "Contenu actuel conservé");
  fileInput.addEventListener("change", () => {
    replaceFile = fileInput.files[0] || null;
    fileLabel.textContent = replaceFile ? `Nouveau contenu : ${replaceFile.name} (${size(replaceFile.size)})`
      : "Contenu actuel conservé";
  });
  const pwInput = el("input", {class: "input pw", value: s.password, placeholder: "Pas de mot de passe",
    spellcheck: "false", autocomplete: "off"});
  const pwNote = el("span", {class: "muted small"}, "");
  const notePw = () => pwNote.textContent = v === "private" && pwInput.value.trim()
    ? "Sans effet en privé : la connexion suffit." : "";
  pwInput.addEventListener("input", notePw); notePw();
  const bar = el("div", {class: "bar"}, el("i"));
  const save = el("button", {class: "btn primary sm", type: "button"}, "Enregistrer");
  const del = el("button", {class: "btn danger sm", type: "button"}, "Supprimer");

  const node = el("div", {class: "item" + (openName === s.name ? " open" : "")},
    el("div", {class: "row"},
      el("div", {class: "name"}, el("a", {href: s.url, target: "_blank", rel: "noopener"}, s.name),
        el("div", {class: "muted small"}, `${s.url} · ${size(s.size)} · ${when(s.updated)}`)),
      s.password ? el("span", {class: "badge lock", title: "Protégée par un mot de passe"}, "Mot de passe") : null,
      el("span", {class: "badge " + s.visibility}, s.visibility === "public" ? "Public" : "Privé"),
      el("button", {class: "btn sm", type: "button", onclick: () => copy(location.origin + s.url)}, "Copier le lien"),
      el("button", {class: "btn sm", type: "button", onclick: () => {
        openName = openName === s.name ? null : s.name;
        document.querySelectorAll(".item.open").forEach(n => n !== node && n.classList.remove("open"));
        node.classList.toggle("open", openName === s.name);
      }}, "Modifier")),
    el("div", {class: "edit"}, el("div", {}, el("div", {class: "inner"},
      el("div", {class: "line"}, el("div", {class: "prefix"}, prefix, nameInput), seg),
      el("div", {class: "line"}, el("button", {class: "btn sm", type: "button", onclick: () => fileInput.click()},
        "Remplacer le fichier…"), fileLabel, fileInput),
      el("div", {class: "line"}, pwInput,
        el("button", {class: "btn sm", type: "button", onclick: () => { pwInput.value = generate(); notePw(); }},
          "Générer"),
        el("button", {class: "btn sm", type: "button", onclick: () => pwInput.value.trim()
          ? copy(pwInput.value.trim()) : toast("Pas de mot de passe à copier.", true)}, "Copier")),
      pwNote,
      bar,
      el("div", {class: "line", style: "justify-content:space-between"}, del, save)))));

  save.addEventListener("click", async () => {
    const newName = nameInput.value.trim().toLowerCase();
    if (!NAME.test(newName)) return toast("Nom invalide : minuscules, chiffres et tirets.", true);
    save.disabled = del.disabled = true;
    try {
      if (replaceFile) {
        const f = new FormData(); f.append("file", replaceFile);
        bar.classList.add("show");
        await send(`/api/sites/${encodeURIComponent(s.name)}/content`, f, p => bar.firstChild.style.width = p * 100 + "%");
      }
      const pw = pwInput.value.trim();
      if (newName !== s.name || v !== s.visibility || pw !== s.password) {
        await api("PATCH", `/api/sites/${encodeURIComponent(s.name)}`, {name: newName, visibility: v, password: pw});
      }
      openName = null; toast("Enregistré"); await load();
    } catch (e) { toast(e.message, true); save.disabled = del.disabled = false; bar.classList.remove("show"); }
  });
  del.addEventListener("click", async () => {
    if (!confirm(`Supprimer définitivement « ${s.name} » ?`)) return;
    save.disabled = del.disabled = true;
    try { await api("DELETE", `/api/sites/${encodeURIComponent(s.name)}`); openName = null; toast("Supprimé"); await load(); }
    catch (e) { toast(e.message, true); save.disabled = del.disabled = false; }
  });
  nameInput.addEventListener("keydown", e => e.key === "Enter" && save.click());
  return node;
}

// ---- new page ----
function pick(file) {
  if (!file) return;
  if (!/\.(html?|zip)$/i.test(file.name)) return toast("Un fichier .html ou .zip, s’il te plaît.", true);
  if (file.size > S.maxMb * 1024 * 1024) return toast(`Fichier trop gros (${S.maxMb} Mo max).`, true);
  picked = file;
  $("picked").textContent = `${file.name} · ${size(file.size)}`;
  if (!$("name").value) $("name").value = slug(file.name);
  $("drop").style.display = "none"; $("form").classList.add("show"); $("name").focus(); $("name").select();
}
function reset() {
  picked = null; $("file").value = ""; $("name").value = ""; $("pw").value = ""; $("bar").classList.remove("show");
  $("bar").firstChild.style.width = "0"; $("publish").disabled = false;
  $("form").classList.remove("show"); $("drop").style.display = "";
}
$("drop").addEventListener("click", () => $("file").click());
$("file").addEventListener("change", () => pick($("file").files[0]));
for (const ev of ["dragenter", "dragover"]) document.addEventListener(ev, e => { e.preventDefault(); $("drop").classList.add("over"); });
for (const ev of ["dragleave", "drop"]) document.addEventListener(ev, e => { e.preventDefault(); $("drop").classList.remove("over"); });
document.addEventListener("drop", e => pick(e.dataTransfer.files[0]));
$("vis").querySelectorAll("button").forEach(b => b.addEventListener("click", () => {
  vis = b.dataset.v; $("prefix").textContent = `/${vis}/`;
  $("vis").querySelectorAll("button").forEach(x => x.classList.toggle("on", x === b));
}));
$("cancel").addEventListener("click", reset);
$("gen").addEventListener("click", () => { $("pw").value = generate(); });
$("name").addEventListener("keydown", e => e.key === "Enter" && $("publish").click());
$("publish").addEventListener("click", async () => {
  const name = $("name").value.trim().toLowerCase();
  if (!NAME.test(name)) return toast("Nom invalide : minuscules, chiffres et tirets.", true);
  const existing = sites.find(s => s.name === name);
  if (existing && !confirm(`« ${name} » existe déjà. Remplacer son contenu ?`)) return;
  const f = new FormData();
  f.append("file", picked); f.append("name", name); f.append("visibility", vis);
  f.append("password", $("pw").value.trim());
  if (existing) f.append("replace", "1");
  $("publish").disabled = true; $("bar").classList.add("show");
  try {
    const r = await send("/api/sites", f, p => $("bar").firstChild.style.width = p * 100 + "%");
    toast("Publié sur " + r.site.url); reset(); await load();
  } catch (e) { toast(e.message, true); $("publish").disabled = false; $("bar").classList.remove("show"); }
});
load();
"""


def not_found(title: str) -> str:
    return layout(title, '<div class="login"><div class="card"><b>Page introuvable</b>'
                         '<span class="muted">Cette adresse ne correspond à aucune page.</span></div></div>')
