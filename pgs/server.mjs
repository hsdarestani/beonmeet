import { DatabaseSync } from "node:sqlite";
import { createServer } from "node:http";
import { randomBytes } from "node:crypto";
import { readFileSync, existsSync } from "node:fs";
import { extname } from "node:path";
const dev = process.env.LOCAL === "1",
  db = new DatabaseSync(process.env.DB || "demo.sqlite");
db.exec(
  "PRAGMA journal_mode=WAL; PRAGMA max_page_count=131072; CREATE TABLE IF NOT EXISTS sessions (sid TEXT PRIMARY KEY, rev INTEGER, data TEXT, expires INTEGER)",
);
const clean = () =>
  db.prepare("DELETE FROM sessions WHERE expires<?").run(Date.now());
clean();
setInterval(clean, 600000).unref();
const get = db.prepare("SELECT * FROM sessions WHERE sid=? AND expires>?"),
  write = db.prepare("INSERT OR REPLACE INTO sessions VALUES (?,?,?,?)");
function validate(o, depth = 0) {
  if (depth > 10) throw Error();
  if (typeof o === "string" && o.length > 4000) throw Error();
  if (!o || typeof o !== "object") return;
  for (const [k, v] of Object.entries(o)) {
    if (["__proto__", "constructor", "prototype"].includes(k)) throw Error();
    if (["a", "b", "plan", "doc", "photo"].includes(k) && v) {
      if (
        typeof v !== "string" ||
        v.length > 1800000 ||
        !/^data:image\/(jpeg;base64,\/9j\/|png;base64,iVBORw0KGgo)[A-Za-z0-9+/]+=*$/.test(
          v,
        )
      )
        throw Error();
    } else validate(v, depth + 1);
  }
}
function check(d) {
  for (const k of [
    "customers",
    "team",
    "jobs",
    "sites",
    "points",
    "gear",
    "cases",
    "contracts",
    "requests",
    "reports",
    "events",
  ])
    if (!Array.isArray(d[k]) || d[k].length > 1200) throw Error();
  for (const k of ["customers", "team", "jobs", "sites", "points", "gear"])
    if (!d[k].length || d[k].some((v, i) => v.id !== i)) throw Error();
  const valid = (a, i) => Number.isInteger(i) && !!a[i];
  for (let s of d.sites)
    if (!valid(d.customers, s.c) || !valid(d.team, s.t)) throw Error();
  for (let j of [...d.jobs, ...d.points, ...d.gear, ...d.cases, ...d.requests])
    if (!valid(d.sites, j.s)) throw Error();
  for (let j of d.jobs)
    if (
      !valid(d.team, j.t) ||
      !Number.isInteger(j.status) ||
      j.status < 0 ||
      j.status > 6 ||
      !/^\d{4}-\d\d-\d\d$/.test(j.date)
    )
      throw Error();
  for (let p of d.points)
    if (!(
      p.x >= 0 &&
      p.x <= 100 &&
      p.y >= 0 &&
      p.y <= 100 &&
      Array.isArray(p.hist)
    ))
      throw Error();
  for (let r of d.reports) if (!valid(d.jobs, r.j)) throw Error();
  validate(d);
}
createServer(async (req, res) => {
  const end = (status, body = "") => {
    res.writeHead(status);
    res.end(body);
  };
  res.setHeader("Cache-Control", "private, no-store");
  res.setHeader("X-Robots-Tag", "noindex, nofollow");
  if (dev && req.url != "/api") {
    let f =
      "public" + (req.url === "/" ? "/index.html" : req.url.split("?")[0]);
    if (!/^public\/[\w.-]+$/.test(f) || !existsSync(f)) return end(404);
    res.setHeader(
      "Content-Type",
      {
        ".html": "text/html",
        ".js": "text/javascript",
        ".css": "text/css",
        ".png": "image/png",
        ".woff2": "font/woff2",
      }[extname(f)] || "application/json",
    );
    return end(200, readFileSync(f));
  }
  if (req.url != "/api") return end(404);
  res.setHeader("Content-Type", "application/json");
  let id = req.headers.cookie?.match(/(?:^|; )pgsd=([a-f0-9]{64})(?:;|$)/)?.[1];
  const now = Date.now(),
    ttl = 86400000;
  if (req.method === "GET") {
    let row = id && get.get(id, now);
    if (!row) {
      id = randomBytes(32).toString("hex");
      write.run(id, 0, "null", now + ttl);
      res.setHeader(
        "Set-Cookie",
        "pgsd=" +
          id +
          "; Path=/; HttpOnly; SameSite=Strict; Max-Age=86400" +
          (dev ? "" : "; Secure"),
      );
    }
    return end(
      200,
      '{"revision":' + (row?.rev || 0) + ',"D":' + (row?.data || "null") + "}",
    );
  }
  if (
    req.method !== "POST" ||
    !id ||
    req.headers["content-type"] !== "application/json" ||
    (!dev && req.headers.origin !== "https://pgs.smarbiz.sbs")
  )
    return end(403);
  try {
    let chunks = [],
      size = 0;
    for await (let c of req) {
      if ((size += c.length) > 8000000) return end(413);
      chunks.push(c);
    }
    let { D, revision } = JSON.parse(Buffer.concat(chunks).toString()),
      row = get.get(id, Date.now());
    if (!row || row.rev !== revision) return end(409);
    check(D);
    write.run(id, revision + 1, JSON.stringify(D), row.expires);
    end(200, JSON.stringify({ revision: revision + 1 }));
  } catch {
    end(400);
  }
}).listen(8080, dev ? "127.0.0.1" : "0.0.0.0");
