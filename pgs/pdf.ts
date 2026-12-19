import { jsPDF } from "jspdf";
import { fmt, states, pad } from "./seed";
export async function make({ j, s, c, rows, type, num, name }) {
  let pdf = new jsPDF({ compress: true }),
    y = 0;
  let logo = await fetch("/logo.png")
    .then((r) => r.arrayBuffer())
    .then((b) => new Uint8Array(b));
  function page() {
    pdf.setFillColor(250, 142, 48).rect(0, 0, 210, 2, "F");
    pdf.addImage(logo, "PNG", 16, 10, 19, 17);
    pdf
      .setTextColor(33, 38, 44)
      .setFont("helvetica", "bold")
      .setFontSize(18)
      .text(type, 41, 18);
    pdf
      .setFontSize(9)
      .text(num + "   /   DEMODATEN", 41, 25)
      .text("PGS Digital   /   Muster", 194, 19, { align: "right" });
    pdf
      .setFont("helvetica", "normal")
      .setTextColor(90)
      .text(
        "Fiktive Dokumentation zur Veranschaulichung  ·  Kein Zertifizierungsnachweis",
        16,
        287,
      )
      .text(String(pdf.getNumberOfPages()), 194, 287, { align: "right" });
    y = 38;
  }
  function space(h) {
    if (y + h > 277) {
      pdf.addPage();
      page();
    }
  }
  function line(t, b = false) {
    let a = pdf
      .setFont("helvetica", b ? "bold" : "normal")
      .setFontSize(10)
      .splitTextToSize(t, 175);
    for (let l of a) {
      space(6);
      pdf.setTextColor(b ? 25 : 73).text(l, 16, y);
      y += 5;
    }
    y += 2;
  }
  page();
  line(c.name + "  /  " + c.person, true);
  line("Rechnungsanschrift: " + c.billing);
  line("Objekt: " + s.name + "  ·  " + s.address);
  line(
    fmt(j.date) +
      "  ·  " +
      j.time +
      " Uhr  /  " +
      j.kind +
      "  /  " +
      name +
      (j.minutes ? "  ·  " + j.minutes + " Min." : ""),
  );
  y += 4;
  function header() {
    pdf.setFillColor(241, 242, 241).rect(15, y - 5, 180, 9, "F");
    pdf.setFontSize(9).setFont("helvetica", "bold");
    ["Punkt", "Bereich", "Schädling", "Befund", "Nächste Prüfung"].forEach(
      (t, i) => pdf.text(t, [17, 36, 74, 111, 163][i], y + 1),
    );
    y += 11;
  }
  header();
  for (let h of rows) {
    if (y > 249) {
      pdf.addPage();
      page();
      header();
    }
    pdf.setFontSize(9).setFont("helvetica", "normal");
    [
      "KP-" + pad(h.id + 1),
      h.room.slice(0, 19),
      h.pest,
      states[h.state],
      fmt(h.next),
    ].forEach((t, i) => pdf.text(t, [17, 36, 74, 111, 163][i], y));
    y += 7;
    line(
      fmt(h.date) +
        " · " +
        h.device +
        " · " +
        (h.activity ?? 0) +
        " Spuren / Tiere · " +
        (h.note || "–"),
    );
    line("Maßnahmen: " + (h.action || "–"));
    if (h.photo) {
      space(52);
      let a = pdf.getImageProperties(h.photo),
        k = Math.min(80 / a.width, 46 / a.height);
      pdf.addImage(h.photo, "JPEG", 16, y, a.width * k, a.height * k);
      y += 50;
    }
    y += 3;
  }
  if (!rows.length) line("Keine zugehörigen Kontrollen.");
  line("Empfehlungen und Abschluss", true);
  line(
    [j.summary, j.recommend, +j.qty ? j.qty + " × " + j.material : ""]
      .filter(Boolean)
      .join(" · ") || "Keine weiteren Angaben",
  );
  space(38);
  y += 4;
  [j.a, j.b].forEach((img, i) => {
    if (img) pdf.addImage(img, "PNG", 16 + 94 * i, y, 76, 19);
    pdf
      .setDrawColor(190)
      .line(16 + i * 94, y + 20, 96 + i * 94, y + 20)
      .text(
        i ? "Servicetechniker · " + name : "Kundenunterschrift",
        16 + i * 94,
        y + 26,
      );
  });
  return pdf.output("blob");
}
