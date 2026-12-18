/**
 * what's in your drawer — 옷 사진 비전 분석 Worker (v0.9.0)
 *
 * POST /  { image: "data:image/...;base64,...", hint?: "상의" }
 *   → { ok:true, source:"workers-ai"|"gemini", item:{ category, sub, name, models[], color, fit, warm, material, wash, occ, memo } }
 *
 * 제공자 순서
 *   1) env.GEMINI_API_KEY 가 있으면 Gemini 2.5 Flash (유료/무료 키 등록 시 자동 전환)
 *   2) 없으면 Cloudflare Workers AI (env.AI 바인딩, 무료 한도)
 * 키는 절대 응답·로그에 쓰지 않습니다.
 */

const ALLOW_ORIGINS = [
  "https://msk7475.github.io",
  "http://localhost:8791", "http://127.0.0.1:8791",
  "http://localhost:8080", "http://127.0.0.1:8080",
  "http://localhost:8787", "http://127.0.0.1:8787",
  "http://localhost:3000", "http://127.0.0.1:3000"
];
const MAX_BYTES = 6 * 1024 * 1024;

const CATS = ["상의", "하의", "아우터", "모자", "가방", "신발", "양말"];
const FITS = ["레귤러", "세미 오버", "오버핏", "슬림", "와이드", "프리 사이즈"];
const WARMS = ["얇음", "보통", "도톰", "두꺼움"];

const SYSTEM = [
  "You are a clothing vision analyst for a Korean wardrobe app.",
  "The photo shows one garment (sometimes a pair of shoes, a bag, a hat or a pair of socks), usually cut out on a light background.",
  "Describe the garment for a personal closet.",
  "Answer with ONE compact JSON object only. No markdown fences, no commentary, no extra keys.",
  "All text values must be natural Korean. The color must be a #rrggbb hex."
].join(" ");

const ASK = [
  "Analyze the garment in this photo and return JSON with exactly these keys:",
  "{",
  '  "category": one of ["상의","하의","아우터","모자","가방","신발","양말"],',
  '  "sub": short Korean sub-type (예: "버튼다운 셔츠", "크루넥 니트", "와이드 슬랙스"),',
  '  "name": short Korean name for the closet (예: "화이트 셔츠", "검정 슬랙스"),',
  '  "models": array of 3 short Korean style/model guesses (예: ["옥스퍼드 셔츠","무지 셔츠","버튼다운"])',
  '  "color": main garment color as #rrggbb,',
  '  "fit": one of ["레귤러","세미 오버","오버핏","슬림","와이드","프리 사이즈"],',
  '  "warm": one of ["얇음","보통","도톰","두꺼움"],',
  '  "material": Korean material guess (예: "면 100%", "울 혼방", "나일론"),',
  '  "wash": one line Korean care instruction,',
  '  "occ": 1-3 of ["등교","운동","데이트","편한 옷"] joined with "·",',
  '  "memo": one short Korean styling/care tip',
  "}",
  "Judge category first: sleeves and a torso mean 상의, two legs means 하의, outerwear worn over clothes means 아우터."
].join("\n");

function corsHeaders(origin) {
  const allow = ALLOW_ORIGINS.includes(origin) ? origin : ALLOW_ORIGINS[0];
  return {
    "Access-Control-Allow-Origin": allow,
    "Access-Control-Allow-Methods": "POST, GET, OPTIONS",
    "Access-Control-Allow-Headers": "Content-Type",
    "Access-Control-Max-Age": "86400",
    "Vary": "Origin"
  };
}

function json(data, status, origin) {
  return new Response(JSON.stringify(data), {
    status: status || 200,
    headers: Object.assign({ "Content-Type": "application/json; charset=utf-8", "Cache-Control": "no-store" }, corsHeaders(origin))
  });
}

function splitDataUrl(image) {
  const s = String(image || "");
  const m = s.match(/^data:([^;,]+);base64,(.+)$/);
  if (m) return { mime: m[1], b64: m[2] };
  if (/^[A-Za-z0-9+/=\s]+$/.test(s) && s.length > 100) return { mime: "image/jpeg", b64: s.replace(/\s+/g, "") };
  return null;
}

function b64ToBytes(b64) {
  const bin = atob(b64);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function pick(value, list, fallback) {
  const v = String(value == null ? "" : value).trim();
  if (list.includes(v)) return v;
  const hit = list.find((x) => v.includes(x) || x.includes(v));
  return hit || fallback;
}

function hexColor(value, fallback) {
  const v = String(value == null ? "" : value).trim();
  const m = v.match(/#?([0-9a-f]{6})/i);
  if (m) return "#" + m[1].toLowerCase();
  const m3 = v.match(/#?([0-9a-f]{3})\b/i);
  if (m3) return "#" + m3[1].split("").map((c) => c + c).join("").toLowerCase();
  return fallback || "#b9a480";
}

function parseJson(text) {
  if (!text) return null;
  let s = String(text).trim();
  s = s.replace(/^```(?:json)?/i, "").replace(/```$/i, "").trim();
  const a = s.indexOf("{");
  const b = s.lastIndexOf("}");
  if (a >= 0 && b > a) s = s.slice(a, b + 1);
  try { return JSON.parse(s); } catch (e) { /* 아래에서 한 번 더 시도 */ }
  try { return JSON.parse(s.replace(/,\s*([}\]])/g, "$1")); } catch (e) { return null; }
}

function normalize(raw, hint) {
  const o = raw && typeof raw === "object" ? raw : {};
  const models = Array.isArray(o.models)
    ? o.models.map((m) => String(m || "").trim()).filter(Boolean).slice(0, 3)
    : (o.model ? [String(o.model).trim()] : []);
  const cat = pick(o.category || o.chip, CATS, pick(hint, CATS, "상의"));
  const occList = String(o.occ || "")
    .split(/[·,/|]/).map((x) => x.trim())
    .filter((x) => ["등교", "운동", "데이트", "편한 옷"].includes(x));
  return {
    category: cat,
    sub: String(o.sub || "").trim().slice(0, 24) || cat,
    name: String(o.name || models[0] || "").trim().slice(0, 30) || cat,
    models: models.length ? models : [String(o.sub || cat).trim()].filter(Boolean),
    color: hexColor(o.color),
    fit: pick(o.fit, FITS, "레귤러"),
    warm: pick(o.warm, WARMS, "보통"),
    material: String(o.material || "").trim().slice(0, 40),
    wash: String(o.wash || "").trim().slice(0, 60),
    occ: occList.length ? occList.slice(0, 3).join("·") : "등교·편한 옷",
    memo: String(o.memo || "").trim().slice(0, 80)
  };
}

/* ---------- Gemini (키가 등록되면 자동 사용) ---------- */
async function runGemini(env, b64, mime) {
  const model = env.GEMINI_MODEL || "gemini-2.5-flash";
  const url = "https://generativelanguage.googleapis.com/v1beta/models/" + model + ":generateContent?key=" + encodeURIComponent(env.GEMINI_API_KEY);
  const body = {
    systemInstruction: { parts: [{ text: SYSTEM }] },
    contents: [{ role: "user", parts: [{ text: ASK }, { inline_data: { mime_type: mime, data: b64 } }] }],
    generationConfig: {
      temperature: 0.2,
      maxOutputTokens: 900,
      responseMimeType: "application/json",
      responseSchema: {
        type: "OBJECT",
        properties: {
          category: { type: "STRING" }, sub: { type: "STRING" }, name: { type: "STRING" },
          models: { type: "ARRAY", items: { type: "STRING" } },
          color: { type: "STRING" }, fit: { type: "STRING" }, warm: { type: "STRING" },
          material: { type: "STRING" }, wash: { type: "STRING" }, occ: { type: "STRING" }, memo: { type: "STRING" }
        },
        required: ["category", "sub", "name", "models", "color", "fit", "warm"]
      }
    }
  };
  const r = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error("gemini-" + r.status);
  const text = j && j.candidates && j.candidates[0] && j.candidates[0].content
    && (j.candidates[0].content.parts || []).map((p) => p.text || "").join("");
  const parsed = parseJson(text);
  if (!parsed) throw new Error("gemini-parse");
  return parsed;
}

/* ---------- Cloudflare Workers AI (무료 기본) ---------- */
async function runWorkersAI(env, b64, mime, model) {
  if (!env.AI) throw new Error("no-ai-binding");
  const messages = [
    { role: "system", content: SYSTEM },
    {
      role: "user",
      content: [
        { type: "text", text: ASK },
        { type: "image_url", image_url: { url: "data:" + mime + ";base64," + b64 } }
      ]
    }
  ];
  let r = null, lastError = null;
  for (let attempt = 0; attempt < 2; attempt++) {
    try { r = await env.AI.run(model, { messages, max_tokens: 700, temperature: 0.2 }); lastError = null; break; }
    catch (e) {
      lastError = e;
      const msg = String((e && e.message) || e);
      if (/parse|invalid|schema|400/i.test(msg)) break;   /* 응답 형식 문제는 재시도해도 같음 */
      await new Promise((res) => setTimeout(res, 700));
    }
  }
  if (lastError) throw lastError;
  const text = (r && (r.response || r.result || r.text)) ||
    (r && r.choices && r.choices[0] && r.choices[0].message && r.choices[0].message.content) || "";
  const parsed = parseJson(typeof text === "string" ? text : JSON.stringify(text));
  if (!parsed) {
    const e = new Error("ai-parse");
    e.raw = String((typeof text === "string" ? text : "") || JSON.stringify(r)).slice(0, 900);
    throw e;
  }
  return { parsed, text };
}

/* 1순위: Qwen3.8-27B(비전, 한국어 JSON 안정적) → 2순위: Moondream → 마지막: Llama 3.2 Vision */
const AI_MODELS = [
  "@cf/qwen/qwen3.8-27b",
  "@cf/moondream/moondream3.1-9B-A2B",
  "@cf/meta/llama-3.2-11b-vision-instruct"
];

const ipHits = new Map();
const RATE_WINDOW_MS = 10 * 60 * 1000;
const RATE_LIMIT = 30;
function checkRateLimit(ip) {
  const now = Date.now();
  const prev = (ipHits.get(ip) || []).filter((t) => now - t < RATE_WINDOW_MS);
  if (prev.length >= RATE_LIMIT) return false;
  prev.push(now);
  ipHits.set(ip, prev);
  return true;
}

export default {
  async fetch(request, env) {
    const origin = request.headers.get("Origin") || "";

    if (request.method === "OPTIONS") return new Response(null, { status: 204, headers: corsHeaders(origin) });
    if (request.method === "GET") {
      return json({ ok: true, service: "wid-ai-vision", version: "0.9.1", provider: env.GEMINI_API_KEY ? "gemini" : (env.AI ? "workers-ai" : "none") }, 200, origin);
    }
    if (request.method !== "POST") return json({ ok: false, error: "method" }, 405, origin);
    if (!ALLOW_ORIGINS.includes(origin)) return json({ ok: false, error: "forbidden-origin" }, 403, origin);
    const ip = request.headers.get("CF-Connecting-IP") || "unknown";
    if (!checkRateLimit(ip)) return json({ ok: false, error: "rate-limited" }, 429, origin);

    let body;
    try { body = await request.json(); } catch (e) { return json({ ok: false, error: "json" }, 400, origin); }

    const parts = splitDataUrl(body && body.image);
    if (!parts) return json({ ok: false, error: "image" }, 400, origin);
    if (parts.b64.length * 0.75 > MAX_BYTES) return json({ ok: false, error: "too-large" }, 413, origin);

    const hint = body && body.hint ? String(body.hint) : "";
    const want = body && body.model ? String(body.model) : "";

    try {
      if (env.GEMINI_API_KEY && !want.startsWith("cf:")) {
        const raw = await runGemini(env, parts.b64, parts.mime);
        return json({ ok: true, source: "gemini", item: normalize(raw, hint) }, 200, origin);
      }
      const list = want ? [want.replace(/^cf:/, "")].concat(AI_MODELS.filter((m) => m !== want)) : AI_MODELS;
      let lastErr = "ai";
      for (const model of list) {
        try {
          const out = await runWorkersAI(env, parts.b64, parts.mime, model);
          return json({ ok: true, source: "workers-ai", model, item: normalize(out.parsed, hint) }, 200, origin);
        } catch (e) {
          lastErr = String((e && e.message) || e);
        }
      }
      return json({ ok: false, error: lastErr }, 502, origin);
    } catch (e) {
      return json({ ok: false, error: String((e && e.message) || e) }, 502, origin);
    }
  }
};
