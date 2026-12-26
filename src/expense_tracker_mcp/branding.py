# ruff: noqa: E501
"""Project logo shared by the README asset and the live server routes."""

from __future__ import annotations

LOGO_PATH = "/logo.svg"
LOGO_MEDIA_TYPE = "image/svg+xml"
LOGO_SVG = """<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-labelledby="logo-title logo-desc">
  <title id="logo-title">Expense Tracker MCP</title>
  <desc id="logo-desc">A rupee coin and rising spending bars on a receipt, linked to network nodes.</desc>
  <defs>
    <linearGradient id="bg" x1="24" y1="16" x2="232" y2="240" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#111C44"/>
      <stop offset="0.55" stop-color="#0B4F6C"/>
      <stop offset="1" stop-color="#0E9F6E"/>
    </linearGradient>
    <linearGradient id="coin" x1="104" y1="70" x2="152" y2="126" gradientUnits="userSpaceOnUse">
      <stop offset="0" stop-color="#2DD4BF"/>
      <stop offset="1" stop-color="#0D9488"/>
    </linearGradient>
    <radialGradient id="glow" cx="0" cy="0" r="1" gradientUnits="userSpaceOnUse" gradientTransform="translate(204 48) rotate(135) scale(140)">
      <stop offset="0" stop-color="#5EEAD4" stop-opacity="0.38"/>
      <stop offset="1" stop-color="#5EEAD4" stop-opacity="0"/>
    </radialGradient>
    <filter id="shadow" x="46" y="20" width="164" height="212" filterUnits="userSpaceOnUse">
      <feDropShadow dx="0" dy="10" stdDeviation="9" flood-color="#04101F" flood-opacity="0.35"/>
    </filter>
  </defs>

  <rect width="256" height="256" rx="58" fill="url(#bg)"/>
  <rect width="256" height="256" rx="58" fill="url(#glow)"/>
  <circle cx="128" cy="128" r="104" fill="none" stroke="#99F6E4" stroke-opacity="0.14" stroke-width="2"/>

  <g fill="none" stroke="#5EEAD4" stroke-width="2.5" stroke-linecap="round" opacity="0.9">
    <path d="M178 62 L204 48 L224 76"/>
    <path d="M204 48 L206 26"/>
    <path d="M224 76 L236 104"/>
  </g>
  <g fill="#FDE68A">
    <circle cx="204" cy="48" r="5.5"/>
    <circle cx="224" cy="76" r="4"/>
    <circle cx="206" cy="26" r="3.5"/>
    <circle cx="236" cy="104" r="3.5"/>
  </g>

  <path
    filter="url(#shadow)"
    d="M72 58 C72 46.954 80.954 38 92 38 H164 C175.046 38 184 46.954 184 58 V192 L172 200 L160 192 L148 200 L136 192 L124 200 L112 192 L100 200 L88 192 L76 200 L72 196 Z"
    fill="#FFFFFF"
  />

  <circle cx="128" cy="98" r="31" fill="url(#coin)"/>
  <g fill="none" stroke="#FFFFFF" stroke-width="5" stroke-linecap="round" stroke-linejoin="round">
    <path d="M113 80 H143"/>
    <path d="M113 93 H143"/>
    <path d="M120 80 V124"/>
    <path d="M120 93 H127 C138 93 138 107 127 107 H120"/>
    <path d="M129 107 L141 124"/>
  </g>

  <g>
    <rect x="92" y="156" width="16" height="20" rx="5" fill="#99F6E4"/>
    <rect x="120" y="144" width="16" height="32" rx="5" fill="#5EEAD4"/>
    <rect x="148" y="130" width="16" height="46" rx="5" fill="#2DD4BF"/>
  </g>
</svg>
"""
