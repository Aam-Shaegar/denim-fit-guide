export function Pattern() {
  return (
    <svg
      className="drafting"
      role="presentation"
      aria-hidden="true"
      viewBox="0 0 510 324"
      fill="none"
    >
      <defs>
        <pattern
          id="twill"
          width="4"
          height="4"
          patternUnits="userSpaceOnUse"
          patternTransform="rotate(32)"
        >
          <path stroke="#e1edff" opacity=".14" d="M1 0v4" strokeWidth="1.2" />
        </pattern>
        <linearGradient id="wash" x1="0" x2=".95" y1="0" y2="1">
          <stop stopColor="#5986d3" />
          <stop offset="1" stopColor="#274580" />
        </linearGradient>
        <linearGradient id="tape" x1=".7" x2=".3" y1="1" y2="0">
          <stop stopColor="#ffba59" />
          <stop offset=".52" stopColor="#ffe4ab" />
          <stop offset="1" stopColor="#ffd384" />
        </linearGradient>
      </defs>
      <g stroke="#c3d6fd" opacity=".35" strokeWidth="1.2" strokeDasharray="4 7">
        <path d="M27 89h461M27 254h461M90 26v272M425 24v274" />
        <circle cx="266" cy="158" r="151" />
      </g>
      <g stroke="#d7e6ff" strokeLinecap="round" strokeWidth="1.4" opacity=".65">
        <path d="M30 154h36m-8-7 8 7-8 7m413 6h-33m7-7-7 7 7 7M425 84v10m-5-5h10M85 254h10m-5-5v10M85 89h10m-5-5v10" />
        <circle cx="425" cy="254" r="5" />
      </g>
      <g
        transform="translate(255 160) rotate(-8) translate(-255 -160)"
        strokeLinejoin="round"
        strokeLinecap="round"
      >
        <path
          d="M145 70q103 18 215-3c22 60 41 140 43 198q-49 14-137-4l-10-25-8 25q-71 15-142 1c2-73 16-137 39-192Z"
          fill="#152f66"
          opacity=".48"
          transform="translate(3 10)"
        />
        <path
          id="shorts"
          d="M145 70q103 18 215-3c22 60 41 140 43 198q-49 14-137-4l-10-25-8 25q-71 15-142 1c2-73 16-137 39-192Z"
          stroke="#adccff"
          strokeWidth="2"
          fill="url(#wash)"
        />
        <use href="#shorts" fill="url(#twill)" />
        <path
          d="M142 62q113 17 220-4l6 29q-107 22-232 4Z"
          fill="#3261a5"
          stroke="#c6defe"
          strokeWidth="2"
        />
        <path
          d="M145 67q113 17 214-4m-219 23q118 18 224-3M114 256q61 12 129 0l11-30 14 29q68 15 128 4"
          stroke="#ffd293"
          strokeWidth="1.6"
          strokeDasharray="3 4"
        />
        <path
          d="M129 144c41 7 72-10 87-46m69-1q17 45 93 47M235 100l1 70q2 38 20 60V98m4 102q19-15 17-52V98"
          stroke="#bcd7ff"
          strokeWidth="2"
        />
        <path
          d="M129 149c45 6 80-14 92-50m58 0q20 50 99 50M240 101v68q0 26 11 43M260 205q24-18 22-54"
          stroke="#fdd293"
          strokeWidth="1.7"
          strokeDasharray="3 4"
        />
        <path
          d="M152 95l-6 28q25 4 35-2l3-24M243 100l-1 67"
          stroke="#cfe2ff"
          strokeWidth="1.5"
        />
        {[181, 316].map((x) => (
          <rect
            key={x}
            x={x}
            y={x === 181 ? 63 : 61}
            width="12"
            height="39"
            rx="1"
            transform={"rotate(" + (x === 181 ? 8 : -6) + " " + x + " 85)"}
            stroke="#d3e6ff"
            strokeWidth="1.6"
            fill="#3464ad"
          />
        ))}
        <circle
          cx="248"
          cy="84"
          r="7"
          stroke="#ffdfa1"
          strokeWidth="1.6"
          fill="#f3a342"
        />
        <circle cx="248" cy="84" r="3" stroke="#9e6124" />
        <circle cx="133" cy="137" r="3.5" fill="#f5ba6b" />
        <circle cx="371" cy="137" r="3.5" fill="#f5ba6b" />
      </g>
      <g transform="translate(68 171) rotate(10)">
        <rect
          x="0"
          y="6"
          width="389"
          height="35"
          rx="4"
          fill="#122857"
          opacity=".5"
        />
        <rect
          width="389"
          height="35"
          rx="4"
          fill="url(#tape)"
          stroke="#ffe0a6"
          strokeWidth="1.5"
        />
        {Array.from({ length: 73 }, (_, index) => (
          <path
            key={index}
            d={
              "M" +
              (19 + index * 5) +
              " 1v" +
              (index % 10 === 0 ? 19 : index % 5 === 0 ? 13 : 7)
            }
            stroke="#624021"
            strokeWidth={index % 5 === 0 ? 1.9 : 1}
          />
        ))}
        <path d="M9 2v31m375-31v31" stroke="#b9792e" strokeWidth="3" />
        <path d="M20 27h350" stroke="#9e5e27" strokeDasharray="2 4" />
      </g>
    </svg>
  );
}
