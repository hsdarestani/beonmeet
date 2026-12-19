import React, { useState as use, useEffect, useRef } from "react";
import { flushSync } from "react-dom";
import { createRoot } from "react-dom/client";
import {
  LayoutDashboard,
  CalendarDays,
  Users,
  Building2,
  ScanLine,
  Bug,
  Files,
  FileCheck2,
  Package,
  ContactRound,
  PanelsTopLeft,
  ChartNoAxesCombined,
  Settings,
  Menu,
  Search,
  Bell,
  ChevronDown,
  ChevronRight,
  ArrowRight,
  Plus,
  X,
  Clock,
  CheckCircle2,
  MapPin,
  TriangleAlert,
  Phone,
  Route,
  QrCode,
  Camera,
  Download,
  Play,
  ArrowLeft,
  ShieldCheck,
  PanelLeft,
  ArrowUpRight,
  CalendarCheck,
  MousePointer2,
  Check,
  ClipboardCheck,
  CircleHelp,
  Printer,
  FileText,
  Ellipsis,
  LogOut,
  SlidersHorizontal,
} from "lucide-react";
import {
  seed,
  seq,
  day,
  today,
  fmt,
  pad,
  packs,
  pests,
  states,
  status,
  phases,
  devices,
  rooms,
  services,
} from "./seed";
import { Drawing, Plan, colors } from "./Plan";
import "./style.css";
const root = createRoot(document.querySelector("#root")),
  nav = [
    "Übersicht",
    "Einsatzplanung",
    "Kunden",
    "Objekte",
    "Monitoring",
    "Befallsmeldungen",
    "Kontrollberichte",
    "Verträge",
    "Geräte & Material",
    "Mitarbeiter",
    "Kundenportal",
    "Auswertungen",
    "Einstellungen",
  ],
  icons = [
    LayoutDashboard,
    CalendarDays,
    Users,
    Building2,
    ScanLine,
    Bug,
    Files,
    FileCheck2,
    Package,
    ContactRound,
    PanelsTopLeft,
    ChartNoAxesCombined,
    Settings,
  ],
  roles = [
    "Geschäftsleitung",
    "Servicetechniker",
    "Kundenportal",
    "Disposition",
  ],
  templates = [
    "Kontrollbericht",
    "Servicebericht",
    "Befallsbericht",
    "Monitoringübersicht",
    "Maßnahmenprotokoll",
    "Jahresübersicht",
  ],
  mail =
    "mailto:hsdf7rb@gmail.com?subject=PGS%20Digital%20%E2%80%93%20Pers%C3%B6nliche%20Besprechung";
let D: any = seed(),
  page = -1,
  role = 0,
  tech = 0,
  site = 0,
  client = 0,
  job = null,
  modal = null,
  drawer = false,
  collapsed = false,
  tour = -1,
  toast = "",
  timer,
  version = 0,
  planDate = today,
  filters: any = {},
  busy = false,
  offline = false,
  saveAgain = false,
  db,
  syncError = "",
  revision = 0;
const customer = (s) => D.customers[D.sites[s].c],
  who = (t) => D.team[t]?.name || "Offen",
  at = (s) => D.sites[s].name,
  points = (s) => D.points.filter((p) => p.s === s),
  code = (p) => "KP-" + pad(p.id + 1),
  open = () => D.cases.filter((c) => c.phase < 3),
  due = () => D.points.filter((p) => p.next < today),
  renew = () =>
    D.contracts.filter((c) => c.renew <= day(30) && c.active === "Aktiv"),
  daily = () => D.jobs.filter((j) => j.date === today && j.status !== 6),
  order = (a, b) => (a.date + a.time).localeCompare(b.date + b.time),
  initials = (n) =>
    n
      .split(" ")
      .map((i) => i[0])
      .slice(0, 2)
      .join(""),
  long = (d) =>
    new Date(d + "T12:00").toLocaleDateString("de-DE", {
      weekday: "long",
      day: "numeric",
      month: "long",
      year: "numeric",
    }),
  week = (d) => day(-((new Date(d).getUTCDay() + 6) % 7), d);
function render() {
  root.render(<App />);
}
function msg(t) {
  toast = t;
  clearTimeout(timer);
  timer = setTimeout(() => {
    toast = "";
    render();
  }, 3000);
  render();
}
function show(m = null) {
  modal = m;
  version++;
  render();
}
function go(n, f = {}) {
  page = n;
  drawer = false;
  modal = null;
  filters = f;
  version++;
  window.scrollTo(0, 0);
  render();
}
function enter(r) {
  job = null;
  role = r;
  go([0, 13, 10, 1][r]);
}
function viewJob(j) {
  job = j;
  site = j.s;
  tech = j.t;
  client = D.sites[site].c;
  go(14);
}
function plan(s, j = null) {
  site = s;
  job = j;
  go(4);
}
function profile(c) {
  client = c;
  go(15);
}
function save(label, s = site) {
  D.events.unshift({
    label,
    s,
    date: today,
    time: new Date().toLocaleTimeString("de-DE", {
      hour: "2-digit",
      minute: "2-digit",
    }),
  });
  D.events.length = Math.min(80, D.events.length);
  persist();
  show();
  msg(label);
}
function local() {
  db.transaction("cache", "readwrite")
    .objectStore("cache")
    .put({ D, revision, until: Date.now() + 86400000, pending: true }, "data");
}
async function persist() {
  syncError = "";
  local();
  if (busy) {
    saveAgain = true;
    return;
  }
  busy = true;
  try {
    let r = await fetch("/api", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ D, revision }),
    });
    if (r.status === 409) {
      offline = true;
      syncError =
        "Sitzung abgelaufen oder in anderem Tab geändert. Bitte neu laden.";
      return;
    }
    if (!r.ok) {
      syncError =
        r.status === 413
          ? "Fotos zu groß. Nur lokal gespeichert."
          : r.status === 400
            ? "Daten prüfen. Nur lokal gespeichert."
            : "";
      throw Error();
    }
    revision = (await r.json()).revision;
    offline = false;
    db.transaction("cache", "readwrite")
      .objectStore("cache")
      .put(
        { D, revision, until: Date.now() + 86400000, pending: saveAgain },
        "data",
      );
  } catch {
    offline = true;
  } finally {
    busy = false;
    render();
    if (saveAgain) {
      saveAgain = false;
      persist();
    }
  }
}
async function start() {
  let req = indexedDB.open("pgs-demo", 1);
  req.onupgradeneeded = () => req.result.createObjectStore("cache");
  req.onsuccess = async () => {
    db = req.result;
    let cached: any = await new Promise((r) => {
      let q = db.transaction("cache").objectStore("cache").get("data");
      q.onsuccess = () => r(q.result);
    });
    try {
      let resp = await fetch("/api", { cache: "no-store" });
      if (!resp.ok) throw Error();
      let data = await resp.json();
      revision = data.revision;
      if (data.D) D = data.D;
      if (
        cached?.pending &&
        cached.until > Date.now() &&
        cached.revision === revision &&
        revision > 0
      ) {
        D = cached.D;
        persist();
      } else if (!data.D) persist();
      else
        db.transaction("cache", "readwrite")
          .objectStore("cache")
          .put({ D, revision, until: Date.now() + 86400000 }, "data");
    } catch {
      offline = true;
      if (cached && cached.until > Date.now()) {
        D = cached.D;
        revision = cached.revision;
      }
    }
    window.onhashchange = () => {
      if (location.hash) {
        scan(location.hash.slice(1));
        history.replaceState(null, "", "/");
      }
    };
    let hash = location.hash.slice(1);
    if (hash) {
      scan(hash);
      history.replaceState(null, "", "/");
    }
    render();
    window.ononline = () => {
      if (offline) persist();
    };
    window.onoffline = () => {
      offline = true;
      render();
    };
  };
  req.onerror = () => {
    document.body.innerText =
      "Lokaler Speicher ist gesperrt. Bitte im normalen Browser öffnen.";
  };
}
if ("serviceWorker" in navigator)
  navigator.serviceWorker.register("/sw.js").catch(() => {});
start();
function Brand() {
  return (
    <button
      className="brand"
      onClick={() => {
        tour = -1;
        go(-1);
      }}
    >
      <img src="/logo.png" />
      PGS <span>Digital</span>
    </button>
  );
}
function Tag({ children, tone = 0 }) {
  return <span className={"tag c" + tone}>{children}</span>;
}
function Avatar({ name }) {
  return <span className="avatar">{initials(name)}</span>;
}
function Next({ children, onClick }) {
  return (
    <button className="line" onClick={onClick}>
      <div className="grow">{children}</div>
      <ChevronRight size={16} />
    </button>
  );
}
function Empty({ children = "Keine Einträge für diese Auswahl." }) {
  return <p className="empty">{children}</p>;
}
function Contact() {
  return (
    <div className="contact">
      Interesse an Ihrer eigenen Lösung?{" "}
      <a href={mail}>
        Persönliche Besprechung anfragen <ArrowUpRight size={15} />
      </a>
    </div>
  );
}
function Welcome() {
  let [r, R] = use(0);
  return (
    <div className="welcome">
      <header>
        <Brand />
        <Tag tone={1}>Interaktive Demo</Tag>
      </header>
      <main>
        <div>
          <div className="kicker">
            <i /> PGS SCHÄDLINGSBEKÄMPFUNG GMBH
          </div>
          <h1>
            Ihr Schädlings&shy;management.
            <br />
            <em>Einfach digital.</em>
          </h1>
          <p>
            Eine interaktive Software-Demo, individuell auf die Arbeitsabläufe
            der PGS Schädlingsbekämpfung GmbH zugeschnitten.
          </p>
          <div className="choices">
            {[Users, ScanLine, PanelsTopLeft].map((I, i) => (
              <button
                key={i}
                className={r === i ? "chosen" : ""}
                onClick={() => R(i)}
              >
                <I />
                {roles[i]}
              </button>
            ))}
          </div>
          <div className="row">
            <button className="primary big" onClick={() => enter(r)}>
              Interaktive Demo starten <ArrowRight />
            </button>
            <button onClick={() => step(0)}>
              <Play size={16} />
              Geführte Tour · 3 Min.
            </button>
          </div>
        </div>
        <div className="art">
          <div className="sheet">
            <div className="row">
              <ScanLine />
              <b>Restaurant Lindenhof</b>
              <Tag>EG</Tag>
            </div>
            <Plan points={points(0)} site={D.sites[0]} small />
            <div className="row">
              <span className="dot" />
              Monitoring aktiv <small>{points(0).length} Kontrollpunkte</small>
            </div>
          </div>
          <div className="float">
            <CheckCircle2 />
            <div>
              <b>Kontrolle dokumentiert</b>
              <small>Bericht im Kundenportal verfügbar</small>
            </div>
          </div>
        </div>
      </main>
      <footer>
        <small>
          Unabhängige Präsentation mit fiktiven Daten · Kein offizielles Angebot
          von PGS
          <br />
          Bitte nur Beispieldaten verwenden. Keine echten Unterschriften oder
          Personenfotos.
        </small>
        <Contact />
      </footer>
    </div>
  );
}
const steps = [
  [
    -1,
    "Willkommen bei PGS Digital",
    "Erleben Sie am Beispiel des Restaurants Lindenhof, wie aus einem Termin ein dokumentierter Einsatz wird.",
  ],
  [
    0,
    "Was steht heute an?",
    "Offene Meldungen, fällige Kontrollen und freie Kapazitäten helfen Ihnen, den Tag zu planen.",
  ],
  [
    1,
    "Einsätze koordinieren",
    "Legen Sie Termine einmalig oder als Serie an. Terminkonflikte werden direkt angezeigt.",
  ],
  [
    4,
    "Alle Kontrollpunkte auf einen Blick",
    "Öffnen Sie einen Punkt im Grundriss. Farbe und Verlauf zeigen, wo Handlungsbedarf besteht.",
  ],
  [
    14,
    "Weniger Papierkram im Arbeitsalltag",
    "Das Team erfasst Befund, Foto und Maßnahmen direkt am Einsatzort und lässt den Besuch bestätigen.",
  ],
  [
    6,
    "Berichte direkt vor Ort erstellen",
    "Beim Abschluss entsteht aus den erfassten Daten ein Kontrollbericht. Öffnen Sie die Vorschau.",
  ],
  [
    10,
    "Dokumentation jederzeit griffbereit",
    "Das Restaurant findet hier seine Berichte, Termine und Meldungen. Bei Bedarf kann es direkt eine Nachkontrolle anfragen.",
  ],
];
function step(n) {
  tour = n;
  if (n < 0 || n > 6) {
    tour = -1;
    enter(0);
    return;
  }
  job = null;
  role = n === 4 ? 1 : n === 6 ? 2 : 0;
  site = client = 0;
  if (n === 4) {
    job = D.jobs.findLast((j) => j.s === 0 && j.status < 4) || D.jobs[0];
    tech = job.t;
  }
  go(steps[n][0]);
}
function App() {
  let special = role === 1 || role === 2;
  useEffect(() => {
    window.onkeydown = (e) => {
      if (e.key === "Escape") {
        drawer = false;
        if (modal) show();
        else {
          tour = -1;
          render();
        }
      }
      if ((e.metaKey || e.ctrlKey) && e.key === "k" && !special && page >= 0) {
        e.preventDefault();
        show(<Finder />);
      }
    };
  });
  return (
    <>
      {page < 0 ? (
        <Welcome />
      ) : (
        <div
          className={
            "shell " +
            (special ? "special " : "") +
            (collapsed ? "narrow " : "") +
            (drawer ? "opened" : "")
          }
        >
          {!special && (
            <>
              <aside>
                <Brand />
                {nav.map((n, i) => {
                  let I = icons[i];
                  return role === 3 && [7, 9, 11, 12].includes(i) ? null : (
                    <React.Fragment key={n}>
                      {[0, 4, 7, 11].includes(i) && (
                        <small>
                          {
                            {
                              0: "Arbeitsbereich",
                              4: "Dokumentation",
                              7: "Verwaltung",
                              11: "System",
                            }[i]
                          }
                        </small>
                      )}
                      <button
                        title={n}
                        className={
                          page === i || (i === 2 && page === 15) ? "active" : ""
                        }
                        onClick={() => {
                          if (i === 10) enter(2);
                          else if (i === 4) plan(site);
                          else go(i);
                        }}
                      >
                        <I />
                        <span>{n}</span>
                        {i === 5 && <strong>{open().length}</strong>}
                      </button>
                    </React.Fragment>
                  );
                })}
                <button className="bottom" onClick={() => step(0)}>
                  <CircleHelp />
                  <span>Geführte Tour</span>
                </button>
              </aside>
              {drawer && (
                <div
                  className="shade"
                  onClick={() => {
                    drawer = false;
                    render();
                  }}
                />
              )}
            </>
          )}
          <section>
            <header>
              {special ? (
                <Brand />
              ) : (
                <>
                  <button
                    aria-label="Menü"
                    onClick={() => {
                      if (innerWidth < 960) drawer = !drawer;
                      else collapsed = !collapsed;
                      render();
                    }}
                  >
                    <PanelLeft />
                  </button>
                  <b className="desktop">
                    {nav[page] ||
                      (page === 14 ? "Auftragsdetails" : "Kundenprofil")}
                  </b>
                  <button className="search" onClick={() => show(<Finder />)}>
                    <Search />
                    <span>Suchen …</span>
                    <kbd>⌘ K</kbd>
                  </button>
                </>
              )}
              <div className="grow" />
              <Tag tone={1}>Demodaten</Tag>
              {!special && (
                <button
                  title="Benachrichtigungen"
                  className="bell"
                  onClick={() =>
                    show(
                      <Dialog title="Benachrichtigungen">
                        <Important />
                      </Dialog>,
                    )
                  }
                >
                  <Bell />
                </button>
              )}
              <button
                className="user"
                title="Perspektive wechseln"
                aria-label="Perspektive wechseln"
                onClick={() =>
                  show(
                    <Dialog title="Perspektive wechseln">
                      {roles.map((n, i) => (
                        <Next key={i} onClick={() => enter(i)}>
                          {n}
                        </Next>
                      ))}
                      <Next onClick={() => go(-1)}>Zur Startseite</Next>
                    </Dialog>,
                  )
                }
              >
                <Avatar
                  name={
                    role === 1
                      ? who(tech)
                      : role === 2
                        ? D.customers[client].name
                        : "Demo Leitung"
                  }
                />
                <span>{roles[role]}</span>
                <b className="mobileRole">Rolle</b>
                <ChevronDown size={16} />
              </button>
            </header>
            <main key={page + "-" + role}>
              {[
                Dashboard,
                Calendar,
                Customers,
                Sites,
                Monitoring,
                Cases,
                Reports,
                Contracts,
                Gear,
                Team,
                Portal,
                Analytics,
                SettingsPage,
                Field,
                Job,
                Profile,
              ].map((C, i) => (i === page ? <C key={i} /> : null))}
              <Contact />
            </main>
          </section>
        </div>
      )}
      {offline && (
        <div className="offline">
          {syncError || "Lokal gespeichert · Synchronisierung ausstehend"}
        </div>
      )}
      {tour >= 0 && (
        <div className="tour card">
          <div className="row">
            <b>Tour · {tour + 1} / 7</b>
            <button
              onClick={() => {
                tour = -1;
                render();
              }}
            >
              <X />
            </button>
          </div>
          <progress value={tour + 1} max="7" />
          <h3>{steps[tour][1]}</h3>
          <p>{steps[tour][2]}</p>
          <div className="row">
            <button disabled={!tour} onClick={() => step(tour - 1)}>
              Zurück
            </button>
            <button className="primary" onClick={() => step(tour + 1)}>
              {tour === 6 ? "Tour beenden" : "Weiter"}
              <ArrowRight />
            </button>
          </div>
        </div>
      )}
      {modal && (
        <div
          key={version}
          className="overlay"
          onMouseDown={(e) => {
            if (e.target === e.currentTarget) show();
          }}
        >
          {modal}
        </div>
      )}
      {toast && (
        <div role="status" className="toast">
          {toast}
        </div>
      )}
    </>
  );
}
function Dialog({ title, children, wide = false }) {
  return (
    <div
      className={"dialog " + (wide ? "wide" : "")}
      role="dialog"
      aria-label={title}
    >
      <div className="row">
        <h2>{title}</h2>
        <button aria-label="Schließen" onClick={() => show()}>
          <X />
        </button>
      </div>
      {children}
    </div>
  );
}
function Title({ title, sub = "", children = null }) {
  return (
    <div className="row title">
      <div>
        <h1>{title}</h1>
        <small>{sub}</small>
      </div>
      <div className="row">{children}</div>
    </div>
  );
}
function Select({ list, value, set, label = "", all = "", num = true }) {
  return (
    <label>
      {label}
      <select
        aria-label={label || all || "Auswahl"}
        value={value ?? ""}
        onChange={(e) =>
          set(num && e.target.value !== "" ? +e.target.value : e.target.value)
        }
      >
        {all && <option value="">{all}</option>}
        {list.map((n, i) => (
          <option key={i} value={num ? i : n}>
            {n}
          </option>
        ))}
      </select>
    </label>
  );
}
function Tabs({ list, value, set }) {
  return (
    <div className="tabs">
      {list.map((n, i) => (
        <button
          key={i}
          className={i === value ? "selected" : ""}
          onClick={() => set(i)}
        >
          {n}
        </button>
      ))}
    </div>
  );
}
function Finder() {
  let [q, Q] = use("");
  return (
    <Dialog title="Schnellsuche">
      <input
        autoFocus
        placeholder="Kunden, Objekte, Termine, KP-001 …"
        value={q}
        onChange={(e) => Q(e.target.value)}
      />
      {[
        ...nav
          .map((n, i) => [n, () => (i === 10 ? enter(2) : go(i))])
          .filter((_, i) => role !== 3 || ![7, 9, 11, 12].includes(i)),
        ...D.customers.map((c) => [c.name, () => profile(c.id)]),
        ...D.sites.map((s) => [s.name + " " + s.address, () => plan(s.id)]),
        ...D.jobs.map((j) => [
          j.kind + " " + at(j.s) + " " + fmt(j.date),
          () => viewJob(j),
        ]),
        ...D.points.map((p) => [code(p) + " " + p.room, () => point(p)]),
      ]
        .filter(([n]) => n.toLowerCase().includes(q.toLowerCase()))
        .slice(0, 12)
        .map(([n, fn], i) => (
          <Next key={i} onClick={fn}>
            {n}
          </Next>
        ))}
    </Dialog>
  );
}
function Add({ s = 0, date = today }) {
  return (
    <button className="primary" onClick={() => editJob(null, s, date)}>
      <Plus />
      Einsatz planen
    </button>
  );
}
function Important() {
  return (
    <>
      {[
        [
          Bug,
          open().length + " offene Befallsmeldungen",
          "Meldungen bearbeiten",
          () => go(5, { open: true }),
        ],
        [
          Clock,
          due().length + " überfällige Kontrollen",
          "Kontrollpunkte prüfen",
          () =>
            show(
              <Dialog title="Überfällige Kontrollen">
                {due().map((p) => (
                  <Next
                    key={p.id}
                    onClick={() => {
                      site = p.s;
                      point(p);
                    }}
                  >
                    {code(p)} · {at(p.s)}
                    <small>{fmt(p.next)}</small>
                  </Next>
                ))}
              </Dialog>,
            ),
        ],
        [
          FileCheck2,
          renew().length + " Vertragsverlängerungen",
          "In den nächsten 30 Tagen",
          () => go(7, { renew: true }),
        ],
        [
          Package,
          D.gear.filter((g) => g.stock < g.min).length +
            " Artikel unter Mindestbestand",
          "Material prüfen",
          () => go(8, { low: true }),
        ],
      ].map(([I, n, t, fn], i) =>
        role === 3 && i === 2 ? null : (
          <Next key={i} onClick={fn}>
            <div className="flex">
              <span className={"tile c" + [2, 1, 4, 3][i]}>
                <I />
              </span>
              <div>
                <b>{n}</b>
                <small>{t}</small>
              </div>
            </div>
          </Next>
        ),
      )}
      {D.requests.map((r, i) => (
        <Next key={i} onClick={() => editJob(null, r.s)}>
          Serviceanfrage · {at(r.s)}
          <small>{r.note}</small>
        </Next>
      ))}
    </>
  );
}
function JobLine({ j }) {
  return (
    <Next onClick={() => viewJob(j)}>
      <div className="flex job">
        <strong>{j.time}</strong>
        <div className="grow">
          <b>{customer(j.s).name}</b>
          <small>
            {j.kind} · {D.sites[j.s].address.split(", ")[1]}
          </small>
        </div>
        <span className="desktop">
          <Avatar name={who(j.t)} />
        </span>
        <Tag tone={[3, 4, 1, 1, 0, 3, 2][j.status]}>{status[j.status]}</Tag>
      </div>
    </Next>
  );
}
function Dashboard() {
  let [d, A] = use(today),
    a = D.jobs.filter((j) => j.date === d && j.status !== 6).sort(order);
  return (
    <>
      <Title title="Tagesübersicht" sub={long(d)}>
        <input
          type="date"
          value={d}
          onChange={(e) => A(e.target.value || today)}
        />
        <Add date={d} />
      </Title>
      <div className="metrics">
        {[
          [
            CalendarDays,
            "Einsätze",
            a.length,
            () => {
              planDate = d;
              go(1);
            },
          ],
          [
            CheckCircle2,
            "Abgeschlossen",
            a.filter((j) => j.status === 4).length,
            () => {
              planDate = d;
              go(1, { status: 4 });
            },
          ],
          [ScanLine, "Kontrollpunkte", D.points.length, () => plan(0)],
          [Users, "Aktive Kunden", D.customers.length, () => go(2)],
        ].map(([I, n, v, fn], i) => (
          <button className="card metric" key={i} onClick={fn}>
            <div className="flex">
              <span className={"tile c" + [1, 0, 4, 3][i]}>
                <I />
              </span>
              {n}
            </div>
            <div className="row">
              <strong>{v}</strong>
              <ArrowUpRight />
            </div>
          </button>
        ))}
      </div>
      <div className="grid">
        <div className="card">
          <div className="row">
            <h2>Einsatzplan</h2>
            <button
              className="link"
              onClick={() => {
                planDate = d;
                go(1);
              }}
            >
              Zum Kalender <ArrowRight />
            </button>
          </div>
          {a.slice(0, 5).map((j) => (
            <JobLine key={j.id} j={j} />
          ))}
          {!a.length && <Empty />}
        </div>
        <div className="card">
          <h2>Was heute wichtig ist</h2>
          <Important />
        </div>
      </div>
      <div className="grid">
        <Bars
          title="Einsätze der Woche"
          data={seq(7).map((i) => [
            new Date(day(i, week(d))).toLocaleDateString("de-DE", {
              weekday: "short",
            }),
            D.jobs.filter((j) => j.date === day(i, week(d)) && j.status !== 6)
              .length,
          ])}
          click={(i) => {
            planDate = day(i, week(d));
            go(1);
          }}
        />
        <Trend data={D.cases} end={d} />
      </div>
      <div className="grid">
        <People />
        <Distribution
          title="Servicepakete"
          labels={packs}
          rows={D.customers.map((c) => packs.indexOf(c.pack))}
        />
      </div>
      <div className="card">
        <h2>Letzte Aktivitäten</h2>
        <Events />
      </div>
    </>
  );
}
function Events({ c = null }) {
  return (
    <>
      {[
        ...D.events,
        ...D.jobs
          .filter((j) => j.status === 4)
          .sort(order)
          .reverse()
          .map((j) => ({ ...j, label: j.kind + " abgeschlossen" })),
      ]
        .filter((e) => c == null || D.sites[e.s].c === c)
        .slice(0, 6)
        .map((e, i) => (
          <div className="row item" key={i}>
            {e.label} · {at(e.s)}
            <small>
              {fmt(e.date)} {e.time}
            </small>
          </div>
        ))}
    </>
  );
}
function Bars({ title, data, click = null }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      <div className="bars">
        {data.map(([n, v], i) => (
          <button key={i} disabled={!click} onClick={() => click?.(i)}>
            <b>{v}</b>
            <i
              style={{
                height: Math.max(
                  3,
                  (95 * v) / Math.max(1, ...data.map((a) => a[1])),
                ),
              }}
            />
            {n}
          </button>
        ))}
      </div>
    </div>
  );
}
function Trend({ data, end }) {
  let a = seq(8).map((i) => day(7 * (i - 7) - 6, end)),
    v = a.map(
      (d) => data.filter((c) => c.date >= d && c.date < day(7, d)).length,
    ),
    pts = v
      .map((n, i) => i * 50 + "," + (105 - (90 * n) / Math.max(...v, 1)))
      .join(" ");
  return (
    <div className="card">
      <div className="row">
        <h2>Befallsverlauf</h2>
        <small>8 Wochen</small>
      </div>
      <svg viewBox="0 0 370 140" style={{ width: "100%", maxHeight: 170 }}>
        <g transform="translate(10 10)">
          {[15, 45, 75, 105].map((y) => (
            <path key={y} d={"M0 " + y + "h350"} stroke="#eee" />
          ))}
          <polygon points={"0,105 " + pts + " 350,105"} fill="#ffefdf" />
          <polyline points={pts} fill="none" stroke="#ef8124" strokeWidth="3" />
          {v.map((n, i) => (
            <g key={i}>
              <circle
                cx={50 * i}
                cy={105 - (90 * n) / Math.max(...v, 1)}
                r="4"
                fill="#ef8124"
              >
                <title>{n} Meldungen</title>
              </circle>
              <text
                x={50 * i}
                y={125}
                fill="#666"
                textAnchor="middle"
                fontSize="11"
              >
                {fmt(a[i]).slice(0, 5)}
              </text>
            </g>
          ))}
        </g>
      </svg>
    </div>
  );
}
function Distribution({ title, labels, rows }) {
  return (
    <div className="card">
      <h2>{title}</h2>
      {labels.map((n, i) => {
        let v = rows.filter((k) => k === i).length;
        return (
          <div key={i} className="dist">
            <div className="row">
              {n}
              <b>{v}</b>
            </div>
            <div>
              <i
                style={{
                  width: (100 * v) / Math.max(1, rows.length) + "%",
                  background:
                    labels === states
                      ? colors[i]
                      : ["#ee913c", "#a0abb5", "#e3bd57", "#538681", "#816db1"][
                          i % 5
                        ],
                }}
              />
            </div>
          </div>
        );
      })}
    </div>
  );
}
function Input({ o, k, label, type = "text", required = false }) {
  return (
    <label>
      {label}
      <input
        required={required}
        min={type === "number" ? 0 : undefined}
        type={type}
        value={o[k] ?? ""}
        onChange={(e) => {
          o[k] = type === "number" ? +e.target.value : e.target.value;
          renderForm();
        }}
      />
    </label>
  );
}
let renderForm = () => {};
function Form({
  title,
  obj,
  fields,
  submit,
  button = "Speichern",
  extra = null,
}) {
  let key = title.startsWith("Kontrolle · ")
    ? "pgs-draft-" + title + "-" + (obj.j ?? "solo")
    : null;
  let [o] = use(() => {
      if (key) {
        try {
          let draft = JSON.parse(sessionStorage.getItem(key));
          if (draft?.date === today) return draft;
        } catch {}
      }
      return { ...obj };
    }),
    [, refresh] = use(0),
    [err, E] = use("");
  renderForm = () => {
    if (key) {
      try {
        sessionStorage.setItem(key, JSON.stringify(o));
      } catch {
        E("Lokaler Entwurfsspeicher voll.");
      }
    }
    refresh((i) => i + 1);
  };
  return (
    <Dialog title={title}>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          let error = submit(o);
          if (!error && key) sessionStorage.removeItem(key);
          E(error || "");
        }}
      >
        <div className="form">
          {fields.map(([k, label, type, req], i) => {
            let t = typeof type === "function" ? type(o) : type;
            return Array.isArray(t) ? (
              <Select
                key={k}
                label={label}
                list={t}
                num={req !== "str"}
                value={o[k]}
                set={(v) => {
                  o[k] = v;
                  if (k === "c") {
                    o.s = D.sites.find((s) => s.c === v)?.id;
                  }
                  if (k === "s" || k === "c") {
                    o.p = points(o.s)[0]?.id;
                    o.t = D.sites[o.s]?.t;
                  }
                  renderForm();
                }}
              />
            ) : t === "image" ? (
              <Photo
                key={k}
                label={label}
                value={o[k]}
                set={(v) => {
                  o[k] = v;
                  renderForm();
                }}
              />
            ) : t === "area" ? (
              <label key={k} className="full">
                {label}
                <textarea
                  value={o[k] || ""}
                  onChange={(e) => {
                    o[k] = e.target.value;
                    renderForm();
                  }}
                />
              </label>
            ) : (
              <Input
                key={k}
                o={o}
                k={k}
                label={label}
                type={t}
                required={!!req}
              />
            );
          })}
        </div>
        {extra?.(o)}
        {err && <p className="error">{err}</p>}
        <button className="primary full">
          {button}
          <Check />
        </button>
      </form>
    </Dialog>
  );
}
function Photo({ value, set, label = "Foto hinzufügen" }) {
  let [err, E] = use("");
  return (
    <div className="full">
      {value && <img className="photo" src={value} />}
      <label className="upload">
        <Camera />
        {label}
        <input
          type="file"
          accept="image/png,image/jpeg,image/webp"
          onChange={async (e) => {
            let f = e.target.files[0];
            if (!f) return;
            try {
              if (f.size > 10000000 || !/^image\/(png|jpeg|webp)$/.test(f.type))
                throw Error();
              let img = await createImageBitmap(f),
                c = document.createElement("canvas"),
                r = Math.min(1, 1100 / Math.max(img.width, img.height));
              c.width = img.width * r;
              c.height = img.height * r;
              c.getContext("2d").drawImage(img, 0, 0, c.width, c.height);
              set(c.toDataURL("image/jpeg", 0.74));
              E("");
            } catch {
              E("Bitte JPG, PNG oder WebP bis 10 MB wählen.");
            }
          }}
        />
      </label>
      {err && <small>{err}</small>}
    </div>
  );
}
const employees = () => D.team.map((t) => t.name),
  locations = () => D.sites.map((s) => s.name),
  clients = () => D.customers.map((c) => c.name);
function LocationSelect({ o }) {
  return (
    <label>
      Objekt
      <select
        value={o.s}
        onChange={(e) => {
          o.s = +e.target.value;
          o.t = D.sites[o.s].t;
          o.p = points(o.s)[0]?.id;
          renderForm();
        }}
      >
        {D.sites
          .filter((s) => s.c === o.c)
          .map((s) => (
            <option key={s.id} value={s.id}>
              {s.name}
            </option>
          ))}
      </select>
    </label>
  );
}
function clash(j) {
  let minutes = (t) => Number(t.slice(0, 2)) * 60 + Number(t.slice(3));
  return (
    j.status < 4 &&
    (D.team[j.t].avail === "Urlaub" ||
      D.jobs.some(
        (a) =>
          a.id !== j.id &&
          a.t === j.t &&
          a.date === j.date &&
          a.status !== 6 &&
          Math.abs(minutes(a.time) - minutes(j.time)) < 60,
      ))
  );
}
function editJob(j = null, s = 0, date = today, interval = 0) {
  let obj = j || {
    s,
    date,
    time: "10:00",
    t: D.sites[s].t,
    status: 1,
    kind: "Regelkontrolle",
    priority: "Normal",
    notes: "",
  };
  show(
    <Form
      title={j ? "Einsatz bearbeiten" : "Einsatz planen"}
      obj={{ ...obj, c: D.sites[obj.s].c, interval, count: interval ? 4 : 1 }}
      fields={[
        ["c", "Kunde", clients()],
        ["t", "Servicetechniker", employees()],
        ["date", "Datum", "date", true],
        ["time", "Beginn · 60 Minuten", "time", true],
        ["kind", "Leistung", "text", true],
        ["priority", "Priorität", ["Normal", "Hoch", "Dringend"], "str"],
        ["status", "Status", status],
        ...(j
          ? []
          : [
              ["interval", "Intervall in Tagen", "number"],
              ["count", "Anzahl Termine (max. 12)", "number"],
            ]),
        ["notes", "Hinweise", "area"],
      ]}
      extra={(o) => (
        <>
          <LocationSelect o={o} />
          <p>{D.sites[o.s]?.address}</p>
        </>
      )}
      submit={(o) => {
        if (
          j &&
          (findings(j).length || D.reports.some((r) => r.j === j.id)) &&
          (o.s !== j.s || o.t !== j.t || o.date !== j.date)
        )
          return "Dokumentierter Einsatz: Objekt, Datum und Techniker sind festgelegt.";
        if (!D.sites[o.s]) return "Bitte zuerst ein Objekt anlegen.";
        if (
          !Number.isInteger(o.count) ||
          o.count > 12 ||
          o.count < 1 ||
          (o.count > 1 &&
            (!Number.isInteger(o.interval) ||
              o.interval < 1 ||
              o.interval > 365))
        )
          return "Bitte gültiges Intervall und Anzahl wählen.";
        let a = seq(o.count).map((i) => ({
          ...o,
          id: j?.id ?? D.jobs.length + i,
          date: day(i * o.interval, o.date),
        }));
        if (a.some(clash))
          return "Konflikt: Termin überschneidet sich oder Mitarbeiter im Urlaub.";
        if (j) Object.assign(j, a[0]);
        else D.jobs.push(...a);
        tech = o.t;
        site = o.s;
        client = D.sites[site].c;
        planDate = o.date;
        save(j ? "Einsatz aktualisiert" : "Einsatz geplant", o.s);
        go(1, { focus: a[0].id });
      }}
    />,
  );
}
function Calendar() {
  let [mode, M] = use(0),
    [t, T] = use(filters.t ?? ""),
    [c, C] = use(""),
    [st, S] = use(filters.status ?? ""),
    d = planDate,
    start = mode === 2 ? d.slice(0, 8) + "01" : mode === 1 ? week(d) : d,
    dates = seq(
      [1, 7, new Date(+d.slice(0, 4), +d.slice(5, 7), 0).getDate(), 1][mode],
    ).map((i) => day(i, start));
  let jobs = D.jobs
    .filter(
      (j) =>
        dates.includes(j.date) &&
        (t === "" || t === j.t) &&
        (c === "" || c === D.sites[j.s].c) &&
        (st === "" || st === j.status),
    )
    .sort(order);
  function shift(i) {
    planDate =
      mode === 2
        ? day(i < 0 ? -1 : dates.length, start)
        : day(dates.length * i, d);
    render();
  }
  return (
    <>
      <Title
        title="Einsatzplanung"
        sub={jobs.length + " Einsätze · Ziehen zum Verschieben"}
      >
        <Add date={d} />
      </Title>
      {filters.focus != null && (
        <div className="handoff">
          <CheckCircle2 />
          <div className="grow">
            <b>{at(D.jobs[filters.focus].s)}</b>
            <small>
              {fmt(D.jobs[filters.focus].date)} · {D.jobs[filters.focus].time}{" "}
              Uhr · {who(D.jobs[filters.focus].t)}
            </small>
          </div>
          <button
            className="outline"
            onClick={() => {
              role = 1;
              viewJob(D.jobs[filters.focus]);
            }}
          >
            Als Techniker öffnen <ArrowRight />
          </button>
        </div>
      )}
      <div className="tools">
        <Tabs list={["Tag", "Woche", "Monat", "Route"]} value={mode} set={M} />
        <button onClick={() => shift(-1)}>‹</button>
        <input
          type="date"
          value={d}
          onChange={(e) => {
            planDate = e.target.value || today;
            render();
          }}
        />
        <button onClick={() => shift(1)}>›</button>
        <button
          onClick={() => {
            planDate = today;
            render();
          }}
        >
          Heute
        </button>
      </div>
      <div className="tools">
        <Select all="Alle Mitarbeiter" value={t} list={employees()} set={T} />
        <Select all="Alle Kunden" value={c} list={clients()} set={C} />
        <Select all="Alle Status" list={status} set={S} />
      </div>
      {mode === 3 ? (
        <div className="card">
          {jobs.map((j) => (
            <Next key={j.id} onClick={() => viewJob(j)}>
              {j.time} · {who(j.t)} · {at(j.s)}
              <small>{D.sites[j.s].address}</small>
            </Next>
          ))}
          {!jobs.length && <Empty />}
        </div>
      ) : (
        <div className="scroll">
          <div className={"board mode" + mode}>
            {(mode ? dates : D.team.filter((a) => t === "" || a.id === t)).map(
              (r: any, i) => {
                let date = mode ? r : d,
                  list = jobs.filter((j) =>
                    mode ? j.date === date : j.t === r.id,
                  );
                return (
                  <div
                    key={i}
                    style={
                      mode === 2 && !i
                        ? {
                            gridColumnStart:
                              ((new Date(start).getUTCDay() + 6) % 7) + 1,
                          }
                        : {}
                    }
                    onDragOver={(e) => e.preventDefault()}
                    onDrop={(e) => {
                      if (!e.dataTransfer.getData("job")) return;
                      let a = D.jobs[+e.dataTransfer.getData("job")];
                      if (a && (a.status === 4 || findings(a).length))
                        return msg(
                          "Dokumentierter Einsatz kann nicht verschoben werden.",
                        );
                      if (!a) return;
                      let b = { ...a, date, t: mode ? a.t : r.id };
                      if (clash(b)) return msg("Terminkonflikt");
                      Object.assign(a, b);
                      save("Einsatz verschoben", a.s);
                    }}
                  >
                    <button
                      onClick={() => {
                        planDate = date;
                        M(0);
                        if (!mode) T(r.id);
                        render();
                      }}
                    >
                      {mode
                        ? new Date(date).toLocaleDateString("de-DE", {
                            weekday: "short",
                            day: "numeric",
                            month: "short",
                          })
                        : r.name}
                    </button>
                    {list.map((j) => (
                      <div
                        key={j.id}
                        className={
                          "slot c" +
                          (j.status === 4
                            ? 0
                            : j.status === 6
                              ? 2
                              : j.priority === "Normal"
                                ? 4
                                : 1)
                        }
                        draggable
                        onDragStart={(e) =>
                          e.dataTransfer.setData("job", String(j.id))
                        }
                      >
                        <button onClick={() => viewJob(j)}>
                          {j.time} · {customer(j.s).name}
                        </button>
                        <small>
                          {who(j.t)} · {status[j.status]}
                        </small>
                        <button onClick={() => editJob(j)}>Bearbeiten</button>
                      </div>
                    ))}
                    {!list.length && <small>–</small>}
                  </div>
                );
              },
            )}
          </div>
        </div>
      )}
    </>
  );
}
function Monitoring() {
  let [f, F] = use(""),
    [zoom, Z] = use(false),
    [adding, A] = use(false),
    [tab, B] = use(0),
    s = D.sites[site],
    list = points(site).filter((p) => !f || p.pest === f),
    admin = role === 0 || role === 3;
  return (
    <>
      {job && (
        <button onClick={() => viewJob(job)}>
          <ArrowLeft />
          Zum Einsatz
        </button>
      )}
      <Title title="Digitaler Monitoringplan" sub={s.address}>
        <button className="outline" onClick={() => show(<Scanner />)}>
          <QrCode />
          QR-Code scannen
        </button>
        {admin && (
          <button
            className="primary"
            onClick={() => {
              A(!adding);
              B(0);
            }}
          >
            <Plus />
            {adding ? "Abbrechen" : "Punkt platzieren"}
          </button>
        )}
      </Title>
      <div className="tools">
        {admin ? (
          <Select
            list={locations()}
            value={site}
            set={(v) => {
              job = null;
              site = v;
              F("");
              render();
            }}
          />
        ) : (
          <b>{s.name}</b>
        )}
        <Select
          list={pests}
          value={f}
          set={F}
          all="Alle Schädlinge"
          num={false}
        />
        <Tabs list={["Grundriss", "Liste"]} value={tab} set={B} />
        {admin && (
          <button
            onClick={() =>
              show(
                <Form
                  title="Grundriss hochladen"
                  obj={s}
                  fields={[["plan", "Bild auswählen", "image"]]}
                  submit={(o) => {
                    Object.assign(s, o);
                    save("Grundriss gespeichert");
                  }}
                />,
              )
            }
          >
            Plan hochladen
          </button>
        )}
      </div>
      {adding && <p className="hint">Position im Grundriss antippen.</p>}
      {!tab ? (
        <div className="card">
          <div className="row">
            <h2>{s.building}</h2>
            <Tag>{list.length} Punkte</Tag>
            <button className="zoomButton" onClick={() => Z(!zoom)}>
              {zoom ? "Einpassen" : "Vergrößern"}
            </button>
          </div>
          <div className="legend">
            {states.map((n, i) => (
              <span key={i}>
                <i style={{ background: colors[i] }} />
                {n}
              </span>
            ))}
          </div>
          <div className={"scroll floor " + (zoom ? "zoom" : "")}>
            <Plan
              site={s}
              points={list}
              pick={point}
              move={
                admin
                  ? (p, x, y) => {
                      Object.assign(p, { x, y });
                      save("Position gespeichert");
                    }
                  : null
              }
              add={
                adding
                  ? (x, y) => {
                      A(false);
                      editPoint(null, x, y);
                    }
                  : null
              }
            />
          </div>
        </div>
      ) : (
        <div className="card">
          <PointList list={list} />
        </div>
      )}
    </>
  );
}
function PointList({ list }) {
  return (
    <>
      {list.map((p) => (
        <Next key={p.id} onClick={() => point(p)}>
          <div className="row">
            <div>
              <b>
                {code(p)} · {p.room}
              </b>
              <small>
                {p.pest} · {p.device}
              </small>
            </div>
            <Tag tone={p.state}>{states[p.state]}</Tag>
          </div>
        </Next>
      ))}
      {!list.length && <Empty />}
    </>
  );
}
function editPoint(p, x = 50, y = 50) {
  show(
    <Form
      title="Kontrollpunkt"
      fields={[
        ["room", "Bereich", "text", true],
        ["pest", "Schädling", pests, "str"],
        ["device", "Gerät", devices, "str"],
        ["install", "Installation", "date", true],
        ["next", "Nächste Kontrolle", "date", true],
        ["notes", "Hinweise", "area"],
        ["photo", "Foto", "image"],
      ]}
      obj={
        p || {
          id: D.points.length,
          x,
          y,
          s: site,
          state: 3,
          hist: [],
          room: "Küche",
          pest: pests[0],
          device: devices[0],
          install: today,
          next: day(28),
        }
      }
      submit={(o) => {
        if (p) Object.assign(p, o);
        else D.points.push(o);
        save("Kontrollpunkt gespeichert", o.s);
      }}
    />,
  );
}
function QR({ id }) {
  let [src, S] = use("");
  useEffect(() => {
    import("qrcode")
      .then((q) =>
        q.default.toDataURL(location.origin + "/#" + id, {
          width: 240,
          margin: 2,
        }),
      )
      .then(S);
  }, [id]);
  return (
    <button onClick={() => scan(id)}>
      {src && <img width="112" alt={"QR-Code " + id} src={src} />}
    </button>
  );
}
function scan(value) {
  let v = value.split("#").pop().trim().toUpperCase(),
    i = Number(v.replace(/^(KP-|G-)/, "")) - 1;
  if (v.startsWith("G-") && D.gear[i]) {
    role = 0;
    go(8);
    editGear(D.gear[i]);
    return true;
  }
  if (!D.points[i]) return false;
  let p = D.points[i];
  if (page < 0 || role === 2) {
    role = 1;
    tech = D.sites[p.s].t;
  }
  if (site !== p.s || page !== 4) {
    const active =
      job?.s === p.s && job.status < 4
        ? job
        : D.jobs.findLast((j) => j.s === p.s && j.status === 3);
    plan(p.s, active || null);
  }
  point(p);
  return true;
}
function Scanner() {
  let ref = useRef(null),
    [v, V] = use(""),
    [info, I] = use("Kamera wird aktiviert …");
  useEffect(() => {
    let stop = false,
      stream,
      id;
    (async () => {
      try {
        let decode = (await import("jsqr")).default;
        stream = await navigator.mediaDevices.getUserMedia({
          video: { facingMode: { ideal: "environment" }, width: 640 },
        });
        if (stop) {
          stream.getTracks().forEach((t) => t.stop());
          return;
        }
        let video = ref.current;
        video.srcObject = stream;
        await video.play();
        I("QR-Code in die Kamera halten");
        let c = document.createElement("canvas"),
          ctx = c.getContext("2d", { willReadFrequently: true });
        id = setInterval(() => {
          if (!video.videoWidth) return;
          c.width = video.videoWidth;
          c.height = video.videoHeight;
          ctx.drawImage(video, 0, 0);
          let r = decode(
            ctx.getImageData(0, 0, c.width, c.height).data,
            c.width,
            c.height,
          );
          if (r) scan(r.data);
        }, 350);
      } catch {
        I("Kamera nicht verfügbar. Bitte Code eingeben.");
      }
    })();
    return () => {
      stop = true;
      clearInterval(id);
      stream?.getTracks().forEach((t) => t.stop());
    };
  }, []);
  return (
    <Dialog title="QR-Code scannen">
      <video playsInline muted ref={ref} />
      <p>{info}</p>
      <input
        placeholder="KP-001"
        value={v}
        onChange={(e) => V(e.target.value)}
      />
      <button
        className="primary full"
        onClick={() => {
          if (!scan(v)) I("Code unbekannt");
        }}
      >
        Punkt öffnen
      </button>
    </Dialog>
  );
}
function point(p) {
  show(
    <Dialog title={code(p) + " · " + p.room}>
      <div className="row">
        <div>
          <Tag tone={p.state}>{states[p.state]}</Tag>
          <h3>
            {p.device} · {p.pest}
          </h3>
          <small>
            {at(p.s)}
            <br />
            Installiert am {fmt(p.install)}
            <br />
            Letzte Kontrolle: {fmt(p.hist[0]?.date)}
            <br />
            Nächste Kontrolle: {fmt(p.next)}
          </small>
          {p.notes}
        </div>
        <QR id={code(p)} />
      </div>
      {p.photo && <img className="photo" src={p.photo} />}
      <button className="primary full" onClick={() => inspect(p)}>
        <ClipboardCheck />
        Kontrolle erfassen
      </button>
      {[0, 3].includes(role) && (
        <button onClick={() => editPoint(p)}>Punkt bearbeiten</button>
      )}
      <h3>Kontrollverlauf</h3>
      {p.hist.map((h, i) => (
        <div className="item" key={i}>
          <Tag tone={h.state}>{states[h.state]}</Tag> {fmt(h.date)} · {who(h.t)}
          <p>
            {h.note} {h.action}
          </p>
          {h.photo && <img className="photo" src={h.photo} />}
        </div>
      ))}
    </Dialog>,
  );
}
function inspect(p) {
  let a = job?.s === p.s && job.status < 4 ? job : null,
    c = D.sites[p.s].c;
  show(
    <Form
      title={"Kontrolle · " + code(p)}
      obj={{
        j: a?.id ?? null,
        t: a?.t ?? D.sites[p.s].t,
        date: today,
        next: day(D.contracts.find((v) => v.c === c)?.interval || 28),
        state: 0,
        pest: p.pest,
        activity: 0,
        action: "",
        note: "",
      }}
      fields={[
        ["state", "Befund", states.slice(0, 3)],
        ["pest", "Schädling", pests, "str"],
        ["activity", "Anzahl Spuren / Tiere", "number"],
        ["next", "Nächste Kontrolle", "date", true],
        ["note", "Beobachtungen", "area"],
        ["action", "Maßnahmen", "area"],
        ["photo", "Foto aufnehmen oder auswählen", "image"],
      ]}
      button="Kontrolle speichern"
      submit={(o) => {
        if (o.state === 2 && !o.action.trim())
          return "Bitte eine Maßnahme dokumentieren.";
        if (o.next < today)
          return "Nächste Kontrolle liegt in der Vergangenheit.";
        p.hist.unshift(o);
        p.state = o.state;
        p.pest = o.pest;
        p.next = o.next;
        if (o.state === 2)
          D.cases.push({
            id: D.cases.length,
            p: p.id,
            s: p.s,
            level: "Hoch",
            phase: 0,
            follow: o.next,
            ...o,
          });
        if (a) {
          a.status = 3;
          a.started ??= Date.now();
        }
        save(
          o.state === 2 ? "Befall dokumentiert" : "Kontrolle gespeichert",
          p.s,
        );
      }}
    />,
  );
}
function Field() {
  let [tab, B] = use(0),
    a = D.jobs
      .filter(
        (j) =>
          j.t === tech &&
          j.status !== 6 &&
          (tab === 2
            ? j.status === 4
            : tab === 1
              ? j.date === today
              : j.status !== 4),
      )
      .sort(order);
  return (
    <>
      <Title
        title={["Meine Einsätze", "Heutige Route", "Abgeschlossen"][tab]}
        sub={long(today)}
      >
        <Select
          list={employees()}
          value={tech}
          set={(v) => {
            tech = v;
            render();
          }}
        />
      </Title>
      <div className="tools">
        <Tabs list={["Einsätze", "Route", "Verlauf"]} value={tab} set={B} />
        <button className="outline" onClick={() => show(<Scanner />)}>
          <QrCode />
          QR-Code scannen
        </button>
      </div>
      {a.map((j, i) => (
        <button className="card field" key={j.id} onClick={() => viewJob(j)}>
          <div className="row">
            <b>
              {tab === 1 ? i + 1 + ". Halt · " : fmt(j.date) + " · "}
              {j.time} Uhr
            </b>
            <Tag tone={j.status === 4 ? 0 : 1}>{status[j.status]}</Tag>
          </div>
          <h2>{at(j.s)}</h2>
          <div className="flex">
            <MapPin />
            {D.sites[j.s].address}
          </div>
          <div className="row">
            {j.kind}
            <ArrowRight />
          </div>
        </button>
      ))}
      {!a.length && <Empty />}
    </>
  );
}
function Sign({ label, set }) {
  let ref = useRef(null);
  return (
    <div>
      {label}
      <canvas
        ref={ref}
        width="620"
        height="155"
        onPointerDown={(e) => {
          let a = e.currentTarget;
          a.setPointerCapture(e.pointerId);
          let b = a.getBoundingClientRect(),
            ctx = a.getContext("2d");
          ctx.lineWidth = 3;
          ctx.beginPath();
          ctx.moveTo(
            ((e.clientX - b.left) * 620) / b.width,
            ((e.clientY - b.top) * 155) / b.height,
          );
          a.onpointermove = (v) => {
            ctx.lineTo(
              ((v.clientX - b.left) * 620) / b.width,
              ((v.clientY - b.top) * 155) / b.height,
            );
            ctx.stroke();
          };
          a.onpointerup = () => {
            a.onpointermove = null;
            set(a.toDataURL());
          };
        }}
      />
      <button
        type="button"
        onClick={() => {
          ref.current.getContext("2d").clearRect(0, 0, 620, 155);
          set("");
        }}
      >
        Neu zeichnen
      </button>
    </div>
  );
}
function Finish({ j }) {
  let [a, A] = use(""),
    [b, B] = use(""),
    [err, E] = use("");
  return (
    <Dialog title="Einsatz abschließen">
      <p>Nur Demo-Kürzel zeichnen. Keine echten Unterschriften.</p>
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (!a || !b) return E("Bitte beide Unterschriften ergänzen.");
          let o = Object.fromEntries(new FormData(e.currentTarget)),
            g = D.gear[+o.gear];
          if (+o.qty > g.stock) return E("Lagerbestand nicht ausreichend.");
          g.stock -= +o.qty;
          Object.assign(j, o, {
            a,
            b,
            material: g.type,
            status: 4,
            finished: today,
          });
          let r = { id: D.reports.length, j: j.id, type: templates[0] };
          D.reports.unshift(r);
          save("Einsatz abgeschlossen · Bericht erstellt", j.s);
          preview(r);
        }}
      >
        <div className="form">
          <label>
            Dauer in Minuten
            <input
              type="number"
              name="minutes"
              min="1"
              defaultValue={Math.max(
                1,
                j.started ? Math.ceil((Date.now() - j.started) / 60000) : 60,
              )}
              required
            />
          </label>
          <label>
            Verbrauch
            <select name="gear">
              {D.gear.slice(186).map((g) => (
                <option key={g.id} value={g.id}>
                  {g.type}
                </option>
              ))}
            </select>
          </label>
          <label>
            Anzahl
            <input name="qty" type="number" defaultValue="0" min="0" required />
          </label>
          <label>
            Empfehlung
            <input name="recommend" />
          </label>
          <label className="full">
            Abschlussnotiz
            <textarea name="summary" />
          </label>
        </div>
        <Sign label="Kundenunterschrift" set={A} />
        <Sign label="Servicetechniker" set={B} />
        {err && <p className="error">{err}</p>}
        <button className="primary full">
          Abschließen & Bericht erstellen
        </button>
      </form>
    </Dialog>
  );
}
function findings(j) {
  return points(j.s).flatMap((p) =>
    p.hist
      .filter((h) => h.j === j.id)
      .map((h) => ({
        ...h,
        id: p.id,
        room: p.room,
        pest: h.pest || p.pest,
        device: p.device,
      })),
  );
}
function Job() {
  let j = job,
    s = D.sites[j.s],
    list = findings(j),
    r = D.reports.find((r) => r.j === j.id);
  return (
    <>
      <button onClick={() => go(role === 1 ? 13 : 1)}>
        <ArrowLeft />
        {role === 1 ? "Meine Einsätze" : "Einsatzplanung"}
      </button>
      <Title
        title={customer(j.s).name}
        sub={fmt(j.date) + " · " + j.time + " Uhr · " + who(j.t)}
      >
        {role !== 1 && (
          <button className="outline" onClick={() => editJob(j)}>
            Bearbeiten
          </button>
        )}
        <Tag tone={j.status === 4 ? 0 : 1}>{status[j.status]}</Tag>
      </Title>
      <div className="card">
        <h2>
          {j.kind} · {s.building}
        </h2>
        <p>
          {s.address}
          <br />
          {s.person} · {s.hours}
          <br />
          {s.access}
        </p>
        {j.notes}
        {j.status !== 4 && j.status !== 6 && j.status !== 3 && (
          <button
            className="primary full"
            onClick={() => {
              j.status = 3;
              j.started = Date.now();
              save("Einsatz gestartet", j.s);
            }}
          >
            Einsatz starten
            <ArrowRight />
          </button>
        )}
      </div>
      <div className="card">
        <div className="row">
          <h2>Kontrollpunkte</h2>
          <Tag>
            {new Set(list.map((h) => h.id)).size} von {points(j.s).length}{" "}
            geprüft
          </Tag>
        </div>
        <div className="tools">
          <button className="primary" onClick={() => plan(j.s, j)}>
            <MapPin />
            Monitoringplan öffnen
          </button>
          <button className="outline" onClick={() => show(<Scanner />)}>
            <QrCode />
            QR-Code scannen
          </button>
        </div>
        {j.status !== 4 && j.status !== 6 && (
          <>
            <label className="check">
              <input
                type="checkbox"
                checked={!!j.visual}
                onChange={(e) => {
                  j.visual = e.target.checked;
                  persist();
                  render();
                }}
              />
              Risikobereiche geprüft
            </label>
            <label className="check">
              <input
                type="checkbox"
                checked={!!j.talk}
                onChange={(e) => {
                  j.talk = e.target.checked;
                  persist();
                  render();
                }}
              />
              Maßnahmen besprochen
            </label>
            <button
              className="primary full"
              disabled={!list.length && j.status !== 3}
              onClick={() => show(<Finish j={j} />)}
            >
              Unterschreiben & abschließen <ArrowRight />
            </button>
          </>
        )}
        {r ? (
          <button className="primary full" onClick={() => preview(r)}>
            Kontrollbericht anzeigen
          </button>
        ) : j.status === 4 ? (
          <button onClick={() => generate(j)}>Bericht erstellen</button>
        ) : null}
        {list.map((h, i) => (
          <p key={i}>
            <Tag tone={h.state}>{states[h.state]}</Tag> {code(h)} · {h.action}
          </p>
        ))}
      </div>
    </>
  );
}
function generate(j) {
  let r = { id: D.reports.length, j: j.id, type: templates[0] };
  D.reports.unshift(r);
  save("Bericht erstellt", j.s);
  preview(r);
}
function reportData(r, type) {
  let j = D.jobs[r.j],
    s = D.sites[j.s],
    c = customer(j.s),
    rows =
      type === templates[5]
        ? D.jobs
            .filter(
              (x) =>
                x.s === s.id &&
                x.status === 4 &&
                x.date.slice(0, 4) === j.date.slice(0, 4),
            )
            .flatMap(findings)
        : findings(j);
  if (type === templates[2]) rows = rows.filter((h) => h.state === 2);
  if (type === templates[3])
    rows = points(j.s).map((p) => ({ ...p, ...p.hist[0] }));
  if (type === templates[4]) rows = rows.filter((h) => h.action);
  return {
    j,
    s,
    c,
    rows,
    type,
    num: "PGS-" + j.date.slice(0, 4) + "-" + pad(r.id + 1),
    name: who(j.t),
  };
}
async function pdf(r, type = r.type) {
  let { make } = await import("./pdf");
  return make(reportData(r, type));
}
function download(blob, name) {
  let link = document.createElement("a");
  link.href = URL.createObjectURL(blob);
  link.download = name;
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 30000);
}
async function getPDF(r, type = r.type) {
  try {
    download(await pdf(r, type), type + "-" + pad(r.id + 1) + ".pdf");
  } catch {
    msg("PDF konnte nicht erstellt werden.");
  }
}
function preview(r) {
  show(<Preview r={r} />);
}
function Preview({ r }) {
  let [type, T] = use(r.type),
    { j, c, s, name, num, rows } = reportData(r, type);
  return (
    <Dialog title="Berichtsvorschau" wide>
      {role === 1 && (
        <div className="handoff">
          <CheckCircle2 />
          <b className="grow">Im Kundenportal verfügbar</b>
          <button
            onClick={() => {
              client = s.c;
              enter(2);
            }}
          >
            Zum Kundenportal <ArrowRight />
          </button>
        </div>
      )}
      <div className="tools">
        <Select list={templates} value={type} set={T} num={false} />
        <button className="primary" onClick={() => getPDF(r, type)}>
          <Download />
          PDF herunterladen
        </button>
      </div>
      <div className="paper">
        <div className="row">
          <img width="66" src="/logo.png" />
          <Tag tone={1}>Demodaten · {num}</Tag>
        </div>
        <h1>{type}</h1>
        <b>{c.name}</b>
        <p>
          {s.address}
          <br />
          {fmt(j.date)} · {name}
        </p>
        {rows.map((h, i) => (
          <div className="item" key={i}>
            <Tag tone={h.state}>{states[h.state]}</Tag> {code(h)} · {h.room} ·{" "}
            {h.pest}
            <p>
              {h.note} {h.action}
            </p>
            {h.photo && <img className="photo" src={h.photo} />}Nächste
            Kontrolle: {fmt(h.next)}
          </div>
        ))}
        {!rows.length && <Empty />}
        <p>
          {j.summary} {j.recommend}
        </p>
        {j.a && (
          <div className="row">
            <img width="45%" src={j.a} />
            <img width="45%" src={j.b} />
          </div>
        )}
      </div>
    </Dialog>
  );
}
function ReportList({ list }) {
  return (
    <>
      {list.map((r) => {
        let j = D.jobs[r.j];
        return (
          <div className="row item" key={r.id}>
            <button className="grow" onClick={() => preview(r)}>
              <FileText />
              <div>
                {r.type} {pad(r.id + 1)}
                <small>
                  {at(j.s)} · {fmt(j.date)}
                </small>
              </div>
            </button>
            <button className="outline" onClick={() => getPDF(r)}>
              <Download />
              PDF
            </button>
          </div>
        );
      })}
      {!list.length && <Empty />}
    </>
  );
}
async function bundle(s) {
  try {
    let { zipSync, strToU8 } = await import("fflate"),
      files: any = {},
      site = D.sites[s];
    let list = D.reports.filter((r) => D.jobs[r.j].s === s);
    for (let r of list)
      files["Bericht-" + r.id + ".pdf"] = new Uint8Array(
        await (await pdf(r)).arrayBuffer(),
      );
    files["Dokumentation.json"] = strToU8(
      JSON.stringify(
        {
          Objekt: site.name,
          Kontrollpunkte: points(s),
          Geraete: D.gear.filter((g) => g.s === s),
          Massnahmen: D.cases.filter((c) => c.s === s),
        },
        null,
        2,
      ),
    );
    let n = 0;
    for (let p of points(s))
      for (let h of p.hist)
        if (h.photo)
          files[code(p) + "-" + ++n + ".jpg"] = new Uint8Array(
            await (await fetch(h.photo)).arrayBuffer(),
          );
    if (site.plan)
      files["Grundriss.jpg"] = new Uint8Array(
        await (await fetch(site.plan)).arrayBuffer(),
      );
    else {
      const node = document.createElement("div"),
        temp = createRoot(node);
      flushSync(() => temp.render(<Drawing />));
      let svg = node.firstElementChild;
      for (const p of points(s)) {
        const ns = "http://www.w3.org/2000/svg",
          pin = document.createElementNS(ns, "circle"),
          text = document.createElementNS(ns, "text");
        const x = String(p.x * 9),
          y = String(p.y * 5.6);
        for (const [k, v] of Object.entries({
          cx: x,
          cy: y,
          r: "16",
          fill: colors[p.state],
          stroke: "white",
        }))
          pin.setAttribute(k, v);
        for (const [k, v] of Object.entries({
          x,
          y,
          fill: "white",
          stroke: "none",
          "text-anchor": "middle",
          "dominant-baseline": "central",
          "font-size": "13",
        }))
          text.setAttribute(k, v);
        text.textContent = String(p.id + 1);
        svg.append(pin, text);
      }
      files["Grundriss.svg"] = strToU8(
        new XMLSerializer().serializeToString(svg),
      );
      temp.unmount();
    }
    files["Kontrollpunkte.csv"] = strToU8(
      "\ufeffNummer;Bereich;Status;Schädling;Nächste Kontrolle\n" +
        points(s)
          .map((p) =>
            [code(p), p.room, states[p.state], p.pest, fmt(p.next)]
              .map(
                (t) =>
                  '"' +
                  String(t)
                    .replace(/^[=+@-]/, "'")
                    .replaceAll('"', '""') +
                  '"',
              )
              .join(";"),
          )
          .join("\n"),
    );
    download(new Blob([zipSync(files)]), "Dokumentation-" + s + ".zip");
  } catch {
    msg("Paket konnte nicht erstellt werden.");
  }
}
function Reports() {
  let [s, S] = use(""),
    [tab, B] = use(0);
  return (
    <>
      <Title
        title="Kontrollberichte"
        sub="Hygiene- und Auditdokumentation · Unverbindliche Muster"
      />
      <div className="tools">
        <Tabs
          list={["Berichte", "Abgeschlossene Einsätze", "Dokumentationspaket"]}
          value={tab}
          set={B}
        />
        <Select list={locations()} all="Alle Objekte" value={s} set={S} />
      </div>
      <div className="card">
        {tab === 0 ? (
          <ReportList
            list={D.reports.filter((r) => s === "" || D.jobs[r.j].s === s)}
          />
        ) : tab === 1 ? (
          D.jobs
            .filter((j) => j.status === 4 && (s === "" || j.s === s))
            .map((j) => (
              <Next key={j.id} onClick={() => viewJob(j)}>
                {at(j.s)} · {fmt(j.date)}
              </Next>
            ))
        ) : (
          <>
            <p>
              Grundriss, Kontrollverlauf, Maßnahmen, Geräte und vorhandene
              Berichte je Objekt.
            </p>
            {D.sites
              .filter((a) => s === "" || a.id === s)
              .map((a) => (
                <Next key={a.id} onClick={() => bundle(a.id)}>
                  {a.name} · ZIP herunterladen
                </Next>
              ))}
          </>
        )}
      </div>
    </>
  );
}
function editCase(a = null, portal = false) {
  let s = a?.s ?? D.sites.find((s) => s.c === client).id;
  show(
    <Form
      title="Befall melden"
      obj={
        a || {
          s,
          p: points(s)[0]?.id,
          pest: points(s)[0]?.pest || pests[0],
          phase: 0,
          t: D.sites[s].t,
          date: today,
          level: "Mittel",
          action: "",
          follow: "",
        }
      }
      fields={[
        ...(portal
          ? []
          : [
              ["s", "Objekt", locations()],
              ["t", "Zuständig", employees()],
              ["phase", "Status", phases],
            ]),
        ["pest", "Schädling", pests, "str"],
        ["level", "Schweregrad", ["Gering", "Mittel", "Hoch"], "str"],
        ["date", "Festgestellt am", "date", true],
        ...(portal ? [] : [["follow", "Nachkontrolle", "date"]]),
        ["note", "Beobachtung", "area"],
        ["action", "Sofortmaßnahmen", "area"],
        ["photo", "Foto hinzufügen", "image"],
      ]}
      extra={(o) => (
        <>
          {portal && <LocationSelect o={Object.assign(o, { c: client })} />}
          <label>
            Kontrollpunkt
            <select
              value={o.p ?? ""}
              onChange={(e) => {
                o.p = +e.target.value;
                o.pest = D.points[o.p].pest;
                renderForm();
              }}
            >
              {points(o.s).map((p) => (
                <option key={p.id} value={p.id}>
                  {code(p)} · {p.room}
                </option>
              ))}
            </select>
          </label>
        </>
      )}
      submit={(o) => {
        if (a) Object.assign(a, o);
        else D.cases.unshift({ ...o, id: D.cases.length });
        save("Meldung gespeichert", o.s);
      }}
    />,
  );
}
function Cases() {
  let [tab, B] = use(0),
    [only, O] = use(!!filters.open),
    list = D.cases.filter((c) => !only || c.phase < 3);
  return (
    <>
      <Title title="Befallsmeldungen" sub={open().length + " offen"}>
        <button className="primary" onClick={() => editCase()}>
          <Plus />
          Befall melden
        </button>
      </Title>
      <div className="tools">
        <Tabs list={["Kanban", "Tabelle"]} value={tab} set={B} />
        <label className="check">
          <input type="checkbox" checked={only} onChange={() => O(!only)} />
          Nur offene
        </label>
      </div>
      {tab ? (
        <Table
          heads={["Schädling", "Objekt", "Datum", "Status", "Zuständig"]}
          rows={list.map((a) => [
            a.pest,
            at(a.s),
            fmt(a.date),
            phases[a.phase],
            who(a.t),
          ])}
          pick={(i) => editCase(list[i])}
        />
      ) : (
        <div className="scroll">
          <div className="kanban">
            {phases.map((n, i) => (
              <div
                key={i}
                onDragOver={(e) => e.preventDefault()}
                onDrop={(e) => {
                  let a = list.find(
                    (c) => c.id === +e.dataTransfer.getData("case"),
                  );
                  if (a) {
                    a.phase = i;
                    save("Status aktualisiert", a.s);
                  }
                }}
              >
                <h3>{n}</h3>
                {list
                  .filter((a) => a.phase === i)
                  .map((a) => (
                    <div
                      draggable
                      onDragStart={(e) =>
                        e.dataTransfer.setData("case", String(a.id))
                      }
                      className="card"
                      key={a.id}
                    >
                      <Tag tone={i === 3 ? 0 : 2}>{a.level}</Tag>
                      <h3>{a.pest}</h3>
                      {at(a.s)}
                      <small>
                        {fmt(a.date)} · {who(a.t)}
                      </small>
                      <button onClick={() => editCase(a)}>Bearbeiten</button>
                      {a.follow && (
                        <button onClick={() => editJob(null, a.s, a.follow)}>
                          Nachkontrolle planen
                        </button>
                      )}
                    </div>
                  ))}
              </div>
            ))}
          </div>
        </div>
      )}
    </>
  );
}
function Table({ heads, rows, pick }) {
  return (
    <div className="scroll table">
      <table>
        <thead>
          <tr>
            {heads.map((n) => (
              <th key={n}>{n}</th>
            ))}
            <th />
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr
              key={i}
              tabIndex={0}
              onKeyDown={(e) => {
                if (e.key === "Enter") pick(i);
              }}
              onClick={() => pick(i)}
            >
              {r.map((v, k) => (
                <td key={k}>{v}</td>
              ))}
              <td>
                <ChevronRight size={16} />
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <Empty />}
    </div>
  );
}
function Portal() {
  let c = D.customers[client],
    own = (a) => D.sites[a.s].c === client,
    jobs = D.jobs.filter(own).sort(order),
    [tab, B] = use(0);
  return (
    <>
      <Title title={c.name} sub="Kundenportal · Demo-Konto">
        <button className="primary" onClick={() => editCase(null, true)}>
          <Plus />
          Befall melden
        </button>
      </Title>
      <div className="tools">
        <Tabs
          list={["Übersicht", "Berichte", "Monitoring", "Vertrag"]}
          value={tab}
          set={B}
        />
        <button
          className="outline"
          onClick={() =>
            show(
              <Form
                title="Service anfragen"
                obj={{
                  s: D.sites.find((ownSite) => ownSite.c === client).id,
                  c: client,
                }}
                fields={[
                  ["note", "Anliegen", "text", true],
                  ["photo", "Foto", "image"],
                ]}
                extra={(o) => <LocationSelect o={o} />}
                submit={(o) => {
                  D.requests.push(o);
                  save("Serviceanfrage gespeichert", o.s);
                }}
              />,
            )
          }
        >
          Service anfragen
        </button>
      </div>
      {!tab && (
        <div className="card">
          <h2>Nächste Einsätze</h2>
          {jobs
            .filter((j) => j.status < 4 || j.status === 5)
            .map((j) => (
              <div key={j.id} className="item">
                {fmt(j.date)} · {j.time} Uhr · {j.kind}
                <small>{D.sites[j.s].address}</small>
              </div>
            ))}
          <h2>Meine Meldungen</h2>
          {D.cases.filter(own).map((a) => (
            <p key={a.id}>
              {fmt(a.date)} · {a.pest} · {phases[a.phase]}
            </p>
          ))}
        </div>
      )}
      {tab < 2 && (
        <div className="card">
          <h2>Kontrollberichte</h2>
          <ReportList list={D.reports.filter((r) => own(D.jobs[r.j]))} />
          {tab === 1 &&
            jobs
              .filter((j) => j.status === 4)
              .reverse()
              .map((j) => (
                <p key={j.id}>
                  {fmt(j.date)} · {j.kind} · {at(j.s)}
                </p>
              ))}
        </div>
      )}
      {tab === 2 &&
        D.sites
          .filter((s) => s.c === client)
          .map((s) => (
            <div key={s.id} className="card">
              <h2>{s.name}</h2>
              <p>{s.address}</p>
              {points(s.id).map((p) => (
                <details key={p.id}>
                  <summary>
                    {code(p)} · {p.room} · {states[p.state]}
                  </summary>
                  {p.hist.map((h, i) => (
                    <p key={i}>
                      {fmt(h.date)} · {states[h.state]} · {h.action}
                    </p>
                  ))}
                </details>
              ))}
            </div>
          ))}
      {tab === 3 && <ContractInfo c={client} />}
    </>
  );
}
function editCustomer(c = null) {
  show(
    <Form
      title="Kundendaten"
      obj={
        c || { id: D.customers.length, pack: packs[0], industry: "Gastronomie" }
      }
      fields={[
        ["name", "Firma", "text", true],
        ["person", "Kontaktperson", "text", true],
        ["phone", "Telefon"],
        ["email", "E-Mail", "email"],
        ["billing", "Rechnungsanschrift", "text", true],
        ["industry", "Branche"],
        ["pack", "Servicepaket", packs, "str"],
        ["notes", "Interne Notizen", "area"],
      ]}
      submit={(o) => {
        if (c) Object.assign(c, o);
        else {
          D.customers.push(o);
          D.sites.push({
            id: D.sites.length,
            c: o.id,
            name: o.name + " · Hauptsitz",
            address: o.billing,
            t: 0,
            person: o.person,
            building: "EG",
          });
        }
        save("Kunde gespeichert", D.sites.find((s) => s.c === o.id).id);
        profile(o.id);
      }}
    />,
  );
}
function Customers() {
  let [q, Q] = use(""),
    [p, P] = use(""),
    list = D.customers.filter(
      (c) =>
        (!p || c.pack === p) &&
        [c.name, c.industry, c.person, c.billing]
          .join(" ")
          .toLowerCase()
          .includes(q.toLowerCase()),
    );
  return (
    <>
      <Title title="Kunden" sub={list.length + " Kunden"}>
        <button className="primary" onClick={() => editCustomer()}>
          <Plus />
          Kunde anlegen
        </button>
      </Title>
      <div className="tools">
        <input
          placeholder="Firma, Branche oder Ort"
          value={q}
          onChange={(e) => Q(e.target.value)}
        />
        <Select list={packs} num={false} value={p} set={P} all="Alle Pakete" />
      </div>
      <Table
        heads={["Firma", "Branche", "Kontakt", "Servicepaket", "Objekte"]}
        rows={list.map((c) => [
          c.name,
          c.industry,
          c.person,
          <Tag tone={1}>{c.pack}</Tag>,
          D.sites.filter((s) => s.c === c.id).length,
        ])}
        pick={(i) => profile(list[i].id)}
      />
    </>
  );
}
function Profile() {
  let [tab, B] = use(0),
    c = D.customers[client],
    own = (a) => D.sites[a.s].c === client,
    loc = D.sites.filter((s) => s.c === client);
  return (
    <>
      <button onClick={() => go(2)}>
        <ArrowLeft />
        Kunden
      </button>
      <Title title={c.name} sub={c.industry + " · " + c.pack}>
        <button className="outline" onClick={() => editCustomer(c)}>
          Bearbeiten
        </button>
        <Add s={loc[0].id} />
      </Title>
      <Tabs
        list={[
          "Stammdaten",
          "Objekte",
          "Einsätze",
          "Monitoring",
          "Dokumente",
          "Meldungen",
        ]}
        value={tab}
        set={B}
      />
      <div className="card">
        {
          [
            <>
              <h2>{c.person}</h2>
              <p>
                {c.phone} · {c.email}
                <br />
                {c.billing}
              </p>
              Interne Notizen: {c.notes || "–"}
              <ContractInfo c={client} />
              <h3>Verlauf</h3>
              <Events c={client} />
            </>,
            loc.map((s) => (
              <Next key={s.id} onClick={() => detail(s)}>
                {s.name} · {s.address}
              </Next>
            )),
            D.jobs
              .filter(own)
              .sort(order)
              .reverse()
              .map((j) => (
                <Next key={j.id} onClick={() => viewJob(j)}>
                  {fmt(j.date)} · {j.kind} · {status[j.status]}
                </Next>
              )),
            <PointList list={D.points.filter(own)} />,
            <ReportList list={D.reports.filter((r) => own(D.jobs[r.j]))} />,
            open()
              .filter(own)
              .map((a) => (
                <Next key={a.id} onClick={() => editCase(a)}>
                  {a.pest} · {phases[a.phase]}
                </Next>
              )),
          ][tab]
        }
      </div>
    </>
  );
}
function editSite(s = null) {
  show(
    <Form
      title="Objektdaten"
      obj={s || { id: D.sites.length, c: client, t: 0 }}
      fields={[
        ...(s ? [] : [["c", "Kunde", clients()]]),
        ["name", "Bezeichnung", "text", true],
        ["address", "Anschrift", "text", true],
        ["building", "Gebäude"],
        ["person", "Ansprechpartner"],
        ["hours", "Öffnungszeiten"],
        ["access", "Zutritt"],
        ["risk", "Risikobereiche"],
        ["t", "Zuständig", employees()],
        ["photo", "Objektfoto", "image"],
        ["doc", "Dokument als Bild", "image"],
      ]}
      submit={(o) => {
        if (s) Object.assign(s, o);
        else D.sites.push(o);
        save("Objekt gespeichert", o.id);
      }}
    />,
  );
}
function detail(s) {
  show(
    <Dialog title={s.name} wide>
      <p>
        {s.address} · {s.building}
        <br />
        {s.person} · {s.hours} · {s.access}
        <br />
        Risikobereiche: {s.risk} · {who(s.t)}
      </p>
      <div className="tools">
        <button className="primary" onClick={() => plan(s.id)}>
          Monitoringplan öffnen
        </button>
        <button onClick={() => editSite(s)}>Bearbeiten</button>
        <button onClick={() => bundle(s.id)}>Dokumentation (ZIP)</button>
      </div>
      <Plan site={s} points={points(s.id)} pick={point} />
      {[s.photo, s.doc].filter(Boolean).map((src) => (
        <img key={src.slice(-20)} className="photo" src={src} />
      ))}
      <h3>Kontrollverlauf</h3>
      {D.jobs
        .filter((j) => j.s === s.id && j.status === 4)
        .map((j) => (
          <Next key={j.id} onClick={() => viewJob(j)}>
            {fmt(j.date)} · {j.kind}
          </Next>
        ))}
      <ReportList list={D.reports.filter((r) => D.jobs[r.j].s === s.id)} />
    </Dialog>,
  );
}
function Sites() {
  return (
    <>
      <Title title="Objekte" sub={D.sites.length + " Standorte"}>
        <button className="primary" onClick={() => editSite()}>
          <Plus />
          Objekt anlegen
        </button>
      </Title>
      <Table
        heads={["Objekt", "Anschrift", "Zuständig", "Kontrollpunkte"]}
        rows={D.sites.map((s) => [
          s.name,
          s.address,
          who(s.t),
          points(s.id).length,
        ])}
        pick={(i) => detail(D.sites[i])}
      />
    </>
  );
}
function ContractInfo({ c }) {
  let a = D.contracts.find((a) => a.c === c),
    p = D.customers[c].pack;
  return a ? (
    <div className="card">
      <h2>{p}</h2>
      <p>
        {services[0]}{" "}
        {services[packs.indexOf(p)] !== services[0]
          ? services[packs.indexOf(p)]
          : ""}
      </p>
      {D.sites
        .filter((s) => s.c === c)
        .map((s) => (
          <small key={s.id}>{s.name}</small>
        ))}
      <p>
        {fmt(a.start)} – {fmt(a.end)} · {a.active} · alle {a.interval} Tage
        <br />
        Verlängerung prüfen: {fmt(a.renew)}
      </p>
      <small>
        Fiktiver Demowert: {a.price} € pro Einsatz · Keine PGS-Konditionen
      </small>
      {a.doc && <img className="photo" src={a.doc} />}
    </div>
  ) : (
    <Empty>Kein Vertrag hinterlegt.</Empty>
  );
}
function contract(a) {
  let sites = D.sites.filter((s) => s.c === a.c);
  show(
    <Dialog title={D.customers[a.c].name}>
      <ContractInfo c={a.c} />
      {sites.map((s) => (
        <Next
          key={s.id}
          onClick={() => editJob(null, s.id, day(1), a.interval)}
        >
          Serie planen · {s.name}
        </Next>
      ))}
      <button
        className="outline"
        onClick={() =>
          show(
            <Form
              title="Vertrag bearbeiten"
              obj={a}
              fields={[
                ["start", "Beginn", "date", true],
                ["end", "Ende", "date", true],
                ["renew", "Erinnerung", "date", true],
                ["interval", "Intervall (Tage)", "number", true],
                ["price", "Demowert (€)", "number"],
                ["active", "Status", ["Aktiv", "Pausiert", "Beendet"], "str"],
                ["doc", "Vertragsdokument als Bild", "image"],
              ]}
              submit={(o) => {
                if (o.start >= o.end || !o.interval)
                  return "Laufzeit und Intervall prüfen";
                Object.assign(a, o);
                save("Vertrag gespeichert", sites[0].id);
              }}
            />,
          )
        }
      >
        Bearbeiten
      </button>
    </Dialog>,
  );
}
function Contracts() {
  let [f, F] = use(!!filters.renew),
    a = f ? renew() : D.contracts;
  return (
    <>
      <Title
        title="Verträge"
        sub="Alle Laufzeiten und Beträge sind fiktive Beispiele."
      >
        <button className="outline" onClick={() => F(!f)}>
          {f ? "Alle anzeigen" : "Bald fällig"}
        </button>
      </Title>
      <Table
        heads={["Kunde", "Paket", "Intervall", "Verlängerung prüfen", "Status"]}
        rows={a.map((v) => [
          D.customers[v.c].name,
          D.customers[v.c].pack,
          v.interval + " Tage",
          fmt(v.renew),
          v.active,
        ])}
        pick={(i) => contract(a[i])}
      />
    </>
  );
}
function editGear(g) {
  show(
    <Form
      title={"G-" + pad(g.id + 1) + " · " + g.type}
      obj={g}
      fields={[
        ["s", "Objekt", locations()],
        ["condition", "Zustand"],
        ["install", "Installation", "date"],
        ["due", "Wartung", "date"],
        ["stock", "Bestand", "number"],
        ["min", "Mindestbestand", "number"],
        ["history", "Austauschverlauf", "area"],
      ]}
      extra={() => <QR id={"G-" + pad(g.id + 1)} />}
      submit={(o) => {
        Object.assign(g, o);
        save("Bestand aktualisiert", g.s);
      }}
    />,
  );
}
function Gear() {
  let [f, F] = use(!!filters.low),
    [s, S] = use(""),
    a = D.gear
      .filter((g) => (!f || g.stock < g.min) && (s === "" || g.s === s))
      .reverse();
  return (
    <>
      <Title title="Geräte & Material">
        <button className="outline" onClick={() => F(!f)}>
          {f ? "Alle anzeigen" : "Unter Mindestbestand"}
        </button>
        <Select all="Alle Objekte" list={locations()} value={s} set={S} />
      </Title>
      <Table
        heads={["Gerät", "Kategorie", "Objekt", "Wartung", "Bestand / Min."]}
        rows={a.map((g) => [
          "G-" + pad(g.id + 1),
          g.type,
          at(g.s),
          fmt(g.due),
          <Tag tone={g.stock < g.min ? 2 : 0}>{g.stock + " / " + g.min}</Tag>,
        ])}
        pick={(i) => editGear(a[i])}
      />
    </>
  );
}
function People() {
  return (
    <div className="card">
      <h2>Team & Verfügbarkeit</h2>
      {D.team.map((t) => {
        let a = daily().filter((j) => j.t === t.id && j.status !== 4);
        return (
          <Next
            key={t.id}
            onClick={() => {
              planDate = today;
              go(1, { t: t.id });
            }}
          >
            <div className="flex">
              <Avatar name={t.name} />
              <b className="grow">{t.name}</b>
              {a.length} offen
              <Tag
                tone={
                  t.avail === "Urlaub"
                    ? 3
                    : a.some((j) => [2, 3].includes(j.status))
                      ? 1
                      : 0
                }
              >
                {a.some((j) => [2, 3].includes(j.status))
                  ? "Im Einsatz"
                  : t.avail}
              </Tag>
            </div>
          </Next>
        );
      })}
    </div>
  );
}
function Team() {
  return (
    <>
      <Title title="Mitarbeiter" />
      <div className="grid">
        <People />
        <div className="card">
          <h2>Profile & Qualifikationen</h2>
          {D.team.map((t) => (
            <Next
              key={t.id}
              onClick={() =>
                show(
                  <Form
                    title={t.name}
                    obj={t}
                    fields={[
                      ["name", "Name", "text", true],
                      [
                        "avail",
                        "Verfügbarkeit",
                        ["Verfügbar", "Urlaub"],
                        "str",
                      ],
                      ["skill", "Qualifikationen"],
                      ["notes", "Interne Notizen", "area"],
                    ]}
                    submit={(o) => {
                      Object.assign(t, o);
                      save("Profil aktualisiert");
                    }}
                  />,
                )
              }
            >
              {t.name} · {t.skill}
              <small>
                {
                  D.points.flatMap((p) => p.hist).filter((h) => h.t === t.id)
                    .length
                }{" "}
                Kontrollen
              </small>
            </Next>
          ))}
        </div>
      </div>
    </>
  );
}
function Analytics() {
  let [a, A] = use(day(-90)),
    [b, B] = use(day(30)),
    within = (j) => j.date >= a && j.date <= b,
    jobs = D.jobs.filter(within),
    cases = D.cases.filter(within),
    months = Array.from(new Set(jobs.map((j) => j.date.slice(0, 7)))).sort(),
    done = jobs.filter((j) => j.status === 4).length;
  return (
    <>
      <Title
        title="Auswertungen"
        sub={
          done +
          " von " +
          jobs.length +
          " Einsätzen abgeschlossen · " +
          Math.round((100 * done) / Math.max(1, jobs.length)) +
          " %"
        }
      >
        <input
          type="date"
          value={a}
          onChange={(e) => A(e.target.value || today)}
        />
        <input
          type="date"
          value={b}
          onChange={(e) => B(e.target.value || today)}
        />
        <button
          className="outline"
          onClick={() =>
            download(
              new Blob([
                "\ufeffDatum;Objekt;Mitarbeiter;Status\n" +
                  jobs
                    .map((j) =>
                      [fmt(j.date), at(j.s), who(j.t), status[j.status]]
                        .map(
                          (v) =>
                            '"' +
                            v.replace(/^[\s=+@-]/, "'").replaceAll('"', '""') +
                            '"',
                        )
                        .join(";"),
                    )
                    .join("\n"),
              ]),
              "Einsaetze.csv",
            )
          }
        >
          <Download />
          CSV
        </button>
      </Title>
      <div className="grid">
        <Bars
          title="Einsätze pro Monat"
          data={months.map((m) => [
            m,
            jobs.filter((j) => j.date.startsWith(m)).length,
          ])}
        />
        <Trend data={cases} end={b} />
        <Distribution
          title="Einsatzstatus"
          labels={status}
          rows={jobs.map((j) => j.status)}
        />
        <Distribution
          title="Schädlinge"
          labels={pests}
          rows={cases.map((c) => pests.indexOf(c.pest))}
        />
        <Distribution
          title="Auslastung nach Einsätzen"
          labels={employees()}
          rows={jobs.map((j) => j.t)}
        />
        <Distribution
          title="Kontrollpunkte · aktuell"
          labels={states}
          rows={D.points.map((p) => p.state)}
        />
        <Distribution
          title="Verträge · aktuell"
          labels={packs}
          rows={D.contracts.map((a) => packs.indexOf(D.customers[a.c].pack))}
        />
        <div className="card">
          <h2>Verlängerungen · nächste 30 Tage</h2>
          {renew().map((a) => (
            <Next key={a.id} onClick={() => contract(a)}>
              {D.customers[a.c].name} · {fmt(a.renew)}
            </Next>
          ))}
        </div>
      </div>
    </>
  );
}
function SettingsPage() {
  return (
    <>
      <Title title="Einstellungen" />
      <div className="card">
        <h2>Ihre Demo-Sitzung</h2>
        <p>
          Alle Daten sind frei erfunden. Rollen dienen der Vorschau. Bitte keine
          echten Daten hochladen. Änderungen bleiben in diesem Browser und
          werden bei Verbindung mit der Demo synchronisiert. Die Kamera
          erfordert eine Freigabe. Die Sitzung läuft nach 24 Stunden ab.
          Gespeicherte Kontrollen werden bei erneuter Verbindung synchronisiert.
          Unfertige Kontrollen bleiben als Entwurf in diesem Tab. Für den ersten
          Aufruf und neue Funktionen ist Internet nötig.
        </p>
        <button className="outline" onClick={() => step(0)}>
          Tour starten
        </button>
        <button
          onClick={() =>
            show(
              <Dialog title="Eigene Demo zurücksetzen?">
                <p>
                  Ihre Änderungen und Fotos werden durch die Beispieldaten
                  ersetzt.
                </p>
                <button
                  className="primary"
                  onClick={() => {
                    sessionStorage.clear();
                    D = seed();
                    job = null;
                    site = client = tech = 0;
                    planDate = today;
                    persist();
                    enter(0);
                    msg("Demo zurückgesetzt");
                  }}
                >
                  Jetzt zurücksetzen
                </button>
              </Dialog>,
            )
          }
        >
          Demo zurücksetzen
        </button>
      </div>
    </>
  );
}
