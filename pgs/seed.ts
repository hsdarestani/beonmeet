export const seq = (n) => Array.from({ length: n }, (_, i) => i),
  day = (
    i = 0,
    d = new Date().toLocaleDateString("sv-SE", { timeZone: "Europe/Berlin" }),
  ) =>
    new Date(+new Date(d + "T12:00Z") + 86400000 * i)
      .toISOString()
      .slice(0, 10),
  today = day(),
  fmt = (d) => (d ? d.split("-").reverse().join(".") : "–"),
  pad = (n) => String(n).padStart(3, "0");
export const packs = ["Bronze Guard", "Silver Guard", "Gold Guard"],
  pests = ["Mäuse", "Schaben", "Lebensmittelmotten", "Ratten", "Fliegen"],
  states = [
    "Kein Befall",
    "Kontrolle erforderlich",
    "Befall festgestellt",
    "Noch nicht kontrolliert",
  ],
  status = [
    "Geplant",
    "Zugewiesen",
    "Unterwegs",
    "Vor Ort",
    "Abgeschlossen",
    "Verschoben",
    "Storniert",
  ],
  phases = ["Neu", "In Bearbeitung", "Nachkontrolle erforderlich", "Behoben"],
  devices = [
    "Monitoringstation",
    "Klebefalle",
    "Pheromonfalle",
    "Köderstation",
    "UV-LED-Gerät",
  ],
  rooms = [
    "Küche",
    "Lager",
    "Kühlraum",
    "Gastraum",
    "Technikraum",
    "Wareneingang",
    "Außenbereich",
  ],
  coords = [
    [47, 47],
    [18, 30],
    [48, 20],
    [79, 66],
    [12, 72],
    [11, 53],
    [91, 89],
    [61, 60],
    [31, 22],
    [69, 23],
    [29, 82],
    [7, 10],
  ];
export const services = [
  "Ratten, Mäuse, Schaben und Lebensmittelmotten · Monitoring und Dokumentation",
  "Zusätzlich Fliegenmonitoring mit UV-LED-Geräten",
  "Erweitertes Monitoring inkl. UV-LED und spezialisierter Schädlinge",
];
export const names =
  "Restaurant Lindenhof|Hotel Remsblick|Backstube Kornzeit|Albfrisch Feinkost|Kocherbogen Logistik|Pflegehaus Rosenhain|Markthalle Ostalb|Bistro Salzblatt|Hotel Waldterrasse|Bäckerei Morgenähre|Küchenwerk Süd|Remstal Depot|Praxis am Auenpark|Nahkauf Kiesel|Gasthaus Silberlinde|Hotel Bergfenster|Brotatelier Seidel|Frischemanufaktur Aue|Spedition Wegstern|Residenz Ahornau|Kaufhaus Eckstein|Café Mohnblüte|Pension Lichtwald|Backhaus Weizental".split(
    "|",
  );
export function seed() {
  let team = [
    "Lena Vogt",
    "Jonas Kern",
    "Emil Berger",
    "Mira Wolf",
    "Tim Brenner",
    "Paula Stein",
  ].map((name, id) => ({
    id,
    name,
    skill: ["Monitoring & Hygiene", "UV-Technik", "Nagermanagement"][id % 3],
    avail: id === 5 ? "Urlaub" : "Verfügbar",
    notes: "",
  }));
  let customers = names.map((name, id) => ({
    id,
    name,
    person:
      ["Anna", "Max", "Lukas", "Tanja", "Clara", "Nils"][id % 6] +
      " " +
      ["Winter", "Heller", "Bach", "Raab"][Math.floor(id / 6)],
    phone: "0711 0000" + pad(id),
    email: "betrieb" + id + "@example.invalid",
    industry: [
      "Gastronomie",
      "Hotellerie",
      "Bäckerei",
      "Lebensmittelproduktion",
      "Logistik",
      "Gesundheitswesen",
      "Einzelhandel",
    ][id % 7],
    pack: packs[[2, 1, 0, 2, 1, 0, 1][id % 7]],
    billing: "",
    notes: "",
  }));
  let sites = seq(35).map((id) => {
    let c = id % 24,
      address =
        ["Lindenweg", "Mühlgasse", "Talstraße", "Am Rosenrain", "Kornplatz"][
          id % 5
        ] +
        " " +
        (id + 4) +
        ", " +
        [
          "73525 Schwäbisch Gmünd",
          "73568 Durlangen",
          "73430 Aalen",
          "70173 Stuttgart",
        ][id % 4];
    if (id < 24) customers[c].billing = address;
    return {
      id,
      c,
      address,
      name: customers[c].name + (id < 24 ? " · Hauptsitz" : " · Filiale Süd"),
      person: customers[c].person,
      access: "Am Seiteneingang klingeln",
      hours: "07:00 – 18:00",
      building: id < 24 ? "Hauptgebäude · EG" : "Nebengebäude · EG",
      risk: "Wareneingang, Lager",
      t: id % 5,
    };
  });
  let contracts = customers.map(({ id: c }) => ({
    c,
    id: c,
    start: day(-360 + c * 6),
    end: day(14 + c * 6),
    renew: day(5 + c * 6),
    interval: [28, 42, 56][c % 3],
    price: 90 + c * 4,
    active: "Aktiv",
    notes: "",
  }));
  let jobs = seq(80).map((id) => {
    let s = id < 60 ? id % 35 : id === 65 ? 0 : (id - 59) % 35;
    return {
      id,
      s,
      t: sites[s].t,
      date: day(
        id < 60
          ? -1 - Math.floor(id * 1.6)
          : id < 66
            ? 0
            : 1 + Math.floor((id - 66) / 2),
      ),
      time: ["08:00", "09:30", "10:45", "12:00", "13:30", "15:00"][id % 6],
      kind: ["Regelkontrolle", "Nachkontrolle", "Gerätewartung"][id % 3],
      priority: id % 7 ? "Normal" : "Hoch",
      status: id < 60 ? 4 : id === 60 ? 3 : id === 61 ? 2 : 1,
      notes: "Zutritt über den Wareneingang.",
    };
  });
  let points: any[] = [],
    cases: any[] = [];
  sites.forEach(({ id: s, c, t }) =>
    seq(s === 0 ? 12 : s < 5 ? 6 : 5).forEach((i) => {
      let id = points.length,
        k = i % (customers[c].pack === packs[0] ? 4 : 5),
        [x, y] = coords[i],
        pest = pests[k],
        hist = jobs
          .filter((j) => j.s === s && j.id < 60 && id % 29 !== 28)
          .map((j, b) => {
            let state =
              b === 0 && [4, 14, 24, 31, 38, 47, 51, 61, 73].includes(id)
                ? 2
                : b === 0 && id % 11 === 1
                  ? 1
                  : 0;
            if (state === 2)
              cases.push({
                id: cases.length,
                s,
                p: id,
                t,
                pest,
                date: j.date,
                level: "Mittel",
                action: "Station erneuert",
                phase: cases.length % 4,
                follow: "",
              });
            return {
              j: j.id,
              t,
              date: j.date,
              state,
              note: state === 2 ? "Frische Spuren" : "Sichtprüfung",
              action: state === 2 ? "Station erneuert" : "Kontrolliert",
              next: day(contracts[c].interval, j.date),
            };
          });
      points.push({
        id,
        s,
        x,
        y,
        room: rooms[[0, 1, 2, 3, 4, 5, 6, 0, 1, 3, 4, 6][i]],
        pest,
        device: devices[k],
        install: day(-180),
        next: hist[0]?.next || day(7),
        state: hist[0]?.state ?? 3,
        hist,
        notes: "",
      });
    }),
  );
  let gear = points
    .map((p) => ({
      id: p.id,
      s: p.s,
      type: p.device,
      install: p.install,
      due: day(30 + (p.id % 60)),
      condition: "Einsatzbereit",
      history: "",
      stock: 1,
      min: 1,
    }))
    .concat(
      ["Klebeflächen", "Schutzhandschuhe", "Ersatzröhren"].map((type, i) => ({
        id: 186 + i,
        s: 0,
        type,
        install: today,
        due: day(90),
        condition: "Lager",
        history: "",
        stock: [4, 32, 12][i],
        min: 8,
      })),
    );
  return {
    team,
    customers,
    sites,
    contracts,
    jobs,
    points,
    cases,
    gear,
    reports: seq(12).map((id) => ({ id, j: id, type: "Kontrollbericht" })),
    events: [],
    requests: [],
  };
}
