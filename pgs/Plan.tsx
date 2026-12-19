import React from "react";
import { seq } from "./seed";
export const colors = ["#168661", "#e7a01c", "#db483c", "#88939e"];
export function Drawing() {
  return (
    <svg
      viewBox="0 0 900 560"
      className="drawing"
      fill="#e7e8e4"
      stroke="#bcc3bf"
      strokeWidth="2"
    >
      <defs>
        <pattern id="grid" width="22" height="22" patternUnits="userSpaceOnUse">
          <path d="M22 0H0V22" fill="none" stroke="#e5e6e1" strokeWidth="1" />
        </pattern>
        <g id="tree">
          <circle r="23" cy="5" fill="#cad6c0" stroke="none" />
          <circle r="22" fill="#e4ecdb" stroke="#bacbab" />
          <path d="M-14 3L1 -3L7 -17M0 -3L13 7" fill="none" stroke="#becfb0" />
        </g>
        <g id="table">
          {[0, 90, 180, 270].map((a) => (
            <rect
              key={a}
              transform={"rotate(" + a + ")"}
              x="-13"
              y="-39"
              width="26"
              height="18"
              rx="6"
            />
          ))}
          <rect x="-26" y="-26" width="52" height="52" rx="6" fill="#fff" />
        </g>
      </defs>
      <rect width="900" height="560" fill="#f3f4ed" stroke="none" />
      {[52, 148, 267, 685, 773, 855].map((x) => (
        <use key={x} href="#tree" x={x} y={x === 685 ? 512 : 35} />
      ))}
      <path d="M40 77H860V480H40Z" fill="#fff" />
      <path d="M40 77H860V480H40Z" fill="url(#grid)" />
      <path d="M320 77H570V480H320Z" fill="#fff0d9" opacity=".42" />
      <path d="M40 270H320V365H40" fill="#e8eff2" />
      {seq(4).map((i) => (
        <g key={i}>
          <rect x={56 + 60 * i} y="90" width="50" height="40" />
          <path d={"M" + (56 + 60 * i) + " 110h50"} />
        </g>
      ))}
      {[100, 200].map((x) => (
        <g key={x}>
          <rect x={x} y="223" width="70" height="31" />
          <rect x={x} y="438" width="68" height="30" rx="7" />
        </g>
      ))}
      <rect x="335" y="214" width="40" height="250" />
      <rect x="416" y="310" width="99" height="46" rx="5" />
      <rect x="395" y="423" width="163" height="41" />
      {seq(6).map((i) => (
        <circle
          key={i}
          cx={350 + 14 * (i % 2)}
          cy={350 + 18 * Math.floor(i / 2)}
          r="6"
          fill="white"
        />
      ))}
      {seq(4).map((i) => (
        <rect
          key={i}
          x={330 + i * 57}
          y="91"
          width="48"
          height="44"
          rx="5"
          fill="#e6eff1"
        />
      ))}
      {[626, 727, 807].map((x) =>
        [149, 324, 420].map((y) => (
          <use key={x + y} href="#table" x={x} y={y} />
        )),
      )}
      <path
        stroke="#4a5555"
        strokeWidth="8"
        fill="none"
        d="M40 286V77H860V480H738M665 480H40V344M40 270H240M285 270H320M40 365H223M273 365H320M320 77V171M320 215V295M320 343V480M320 199H472M520 199H570M570 77V225M570 285V480"
      />
      <path
        fill="none"
        d="M40 286h58a58 58 0 0 1-58 58M665 480v-73a73 73 0 0 1 73 73M570 225h60a60 60 0 0 1-60 60M320 295h48a48 48 0 0 1-48 48M223 365v50a50 50 0 0 0 50-50M472 199v-48a48 48 0 0 1 48 48M240 270v-45a45 45 0 0 1 45 45"
      />
      <path
        stroke="#a9c7d1"
        strokeWidth="5"
        d="M610 77h170M860 127v85M860 311v100M395 480h130M100 77h100"
      />
      {[
        ["Küche", 465, 392],
        ["Lager", 176, 205],
        ["Kühlraum", 451, 168],
        ["Gastraum", 716, 240],
        ["Technikraum", 207, 411],
        ["Wareneingang", 203, 325],
        ["Außenbereich", 445, 525],
      ].map(([n, x, y]) => (
        <text
          key={n}
          x={x}
          y={y}
          stroke="white"
          strokeWidth="5"
          paintOrder="stroke"
          fill="#404944"
          fontSize="18"
          fontWeight="600"
          textAnchor="middle"
        >
          {n}
        </text>
      ))}
    </svg>
  );
}
export function Plan({ points, site, pick, move, add, small = false }: any) {
  return (
    <div
      className={"plan " + (small ? "mini" : "")}
      onClick={(e) => {
        if (add) {
          let b = e.currentTarget.getBoundingClientRect();
          add(
            (100 * (e.clientX - b.left)) / b.width,
            (100 * (e.clientY - b.top)) / b.height,
          );
        }
      }}
    >
      {site?.plan ? <img className="drawing" src={site.plan} /> : <Drawing />}
      {points.map((p) => (
        <button
          aria-label={"KP-" + String(p.id + 1).padStart(3, "0") + " " + p.room}
          key={p.id}
          className="pin"
          style={{
            left: p.x + "%",
            top: p.y + "%",
            background: colors[p.state],
          }}
          onPointerDown={(e) => {
            if (!move) return;
            let a = e.currentTarget,
              b = a.parentElement.getBoundingClientRect(),
              x = e.clientX,
              y = e.clientY,
              drag = false;
            a.setPointerCapture(e.pointerId);
            a.onpointermove = (v) => {
              if (Math.hypot(v.clientX - x, v.clientY - y) > 5) drag = true;
              if (drag) {
                a.style.left =
                  Math.max(
                    3,
                    Math.min(97, ((v.clientX - b.left) * 100) / b.width),
                  ) + "%";
                a.style.top =
                  Math.max(
                    4,
                    Math.min(96, ((v.clientY - b.top) * 100) / b.height),
                  ) + "%";
              }
            };
            a.onpointerup = () => {
              a.onpointermove = null;
              a.dataset.drag = drag ? "1" : "";
              if (drag)
                move(p, parseFloat(a.style.left), parseFloat(a.style.top));
            };
          }}
          onClick={(e) => {
            e.stopPropagation();
            if (!e.currentTarget.dataset.drag) pick?.(p);
            e.currentTarget.dataset.drag = "";
          }}
        >
          {p.id + 1}
        </button>
      ))}
    </div>
  );
}
