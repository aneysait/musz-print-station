#!/usr/bin/env python3
"""Generate modular multi-A4 wall signage kit for the muShenzhen 3D Print Station.

Outputs three print-ready A4 PDFs (100% scale, zero external network assets):
1. MuShenzhen_Giant_Wall_Poster_3xA4_SideBySide.pdf (3x A4 Portrait, 630 x 297 mm tiled)
2. MuShenzhen_Printer_Wall_Sheets_5xA4.pdf (5x A4 Portrait, 1 full A4 plaque per printer)
3. MuShenzhen_Giant_URL_Banner_3xA4_Landscape.pdf (3x A4 Landscape, 891 x 210 mm tiled URL)
"""

from __future__ import annotations

import argparse
import base64
import html
import io
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import qrcode
import qrcode.image.svg
from PIL import Image

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = PROJECT_ROOT / "static" / "brand"
THUMBS_DIR = Path(__file__).resolve().parent / "hardware_thumbs"
CHROME_BIN = Path("/Applications/Google Chrome.app/Contents/MacOS/Google Chrome")

DEFAULT_BASE_URL = "https://print.example.com/musz-print/"
DEFAULT_OUT_DIR = PROJECT_ROOT / "printables" / "output"

PRINTERS = [
    {
        "id": "01-amber",
        "num": "01",
        "name": "AMBER",
        "track": "fdm",
        "model": "Bambu X2D",
        "build_vol": "256x256x256 mm",
        "accent": "#F58A00",
        "accent_ink": "#212121",
        "thumb": "bambu_x2d.png",
        "spools": [
            ("Slot 1", "Green", "#00AE42", False),
            ("Slot 2", "Blue", "#0A2989", False),
            ("Slot 3", "Black", "#1A1A1A", False),
            ("Slot 4", "White", "#FFFFFF", True),
        ],
    },
    {
        "id": "02-cobalt",
        "num": "02",
        "name": "COBALT",
        "track": "fdm",
        "model": "Bambu X2D",
        "build_vol": "256x256x256 mm",
        "accent": "#1B5CE8",
        "accent_ink": "#FFFFFF",
        "thumb": "bambu_x2d.png",
        "spools": [
            ("Slot 1", "Purple", "#5E43B7", False),
            ("Slot 2", "Blue", "#0A2989", False),
            ("Slot 3", "Yellow", "#F4EE2A", True),
            ("Slot 4", "White", "#FFFFFF", True),
        ],
    },
    {
        "id": "03-jade",
        "num": "03",
        "name": "JADE",
        "track": "fdm",
        "model": "Bambu X2D",
        "build_vol": "256x256x256 mm",
        "accent": "#008F5A",
        "accent_ink": "#FFFFFF",
        "thumb": "bambu_x2d.png",
        "spools": [
            ("Slot 1", "Green", "#00AE42", False),
            ("Slot 2", "Purple", "#5E43B7", False),
            ("Slot 3", "Black", "#1A1A1A", False),
            ("Slot 4", "Yellow", "#F4EE2A", True),
        ],
    },
    {
        "id": "04-ruby",
        "num": "04",
        "name": "RUBY",
        "track": "sla",
        "model": "Form Studio 1",
        "build_vol": "200x125x210 mm",
        "accent": "#DC1E3C",
        "accent_ink": "#FFFFFF",
        "thumb": "formlabs_ruby.png",
        "resin_name": "Alpha Clear V1",
        "resin_zh": "高透光固化树脂",
        "resin_swatch": "linear-gradient(135deg, #FFFFFF 0%, #D9F2FF 55%, #B2E0F7 100%)",
    },
    {
        "id": "05-quartz",
        "num": "05",
        "name": "QUARTZ",
        "track": "sla",
        "model": "Form Studio 1",
        "build_vol": "200x125x210 mm",
        "accent": "#7C3AED",
        "accent_ink": "#FFFFFF",
        "thumb": "formlabs_quartz.png",
        "resin_name": "Alpha Grey V1",
        "resin_zh": "高精度灰色光固化树脂",
        "resin_swatch": "linear-gradient(135deg, #C7CACF 0%, #8C9199 60%, #6A7078 100%)",
    },
]


def make_qr_data_uri(payload: str) -> str:
    """Build a crisp vector SVG QR code embedded as a base64 data URI."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg_text = buf.getvalue().decode("utf-8").replace('fill="#000000"', 'fill="#212121"')
    b64 = base64.b64encode(svg_text.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def svg_data_uri(rel_path: str) -> str:
    p = BRAND_DIR / rel_path
    if not p.is_file():
        raise FileNotFoundError(f"Missing brand asset: {p}")
    return f"data:image/svg+xml;base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def thumb_data_uri(filename: str) -> str:
    p = THUMBS_DIR / filename
    if not p.is_file():
        raise FileNotFoundError(f"Missing hardware thumbnail: {p}")
    return f"data:image/png;base64,{base64.b64encode(p.read_bytes()).decode('ascii')}"


def font_css() -> str:
    fonts_dir = BRAND_DIR / "fonts"
    return f"""
    @font-face {{
      font-family: "Chakra Petch";
      src: url("{(fonts_dir / "ChakraPetch-Regular.ttf").as_uri()}") format("truetype");
      font-weight: 400;
      font-style: normal;
    }}
    @font-face {{
      font-family: "Chakra Petch";
      src: url("{(fonts_dir / "ChakraPetch-Medium.ttf").as_uri()}") format("truetype");
      font-weight: 500;
      font-style: normal;
    }}
    @font-face {{
      font-family: "Chakra Petch";
      src: url("{(fonts_dir / "ChakraPetch-SemiBold.ttf").as_uri()}") format("truetype");
      font-weight: 600;
      font-style: normal;
    }}
    @font-face {{
      font-family: "Chakra Petch";
      src: url("{(fonts_dir / "ChakraPetch-Bold.ttf").as_uri()}") format("truetype");
      font-weight: 700;
      font-style: normal;
    }}
    @font-face {{
      font-family: "IBM Plex Sans SC";
      src: url("{(fonts_dir / "IBMPlexSansSC-Medium.woff2").as_uri()}") format("woff2");
      font-weight: 500;
      font-style: normal;
    }}
    @font-face {{
      font-family: "IBM Plex Sans SC";
      src: url("{(fonts_dir / "IBMPlexSansSC-SemiBold.woff2").as_uri()}") format("woff2");
      font-weight: 600;
      font-style: normal;
    }}
    """


def build_giant_wall_poster_4xa4_html(url: str) -> str:
    """Build 4-page oversized A4 Portrait wall kit (840 x 297 mm when hung 1 | 2 | 3 | 4):
    Page 1: Full-page giant QR code (188x188 mm)
    Page 2: Giant How to Print steps (22pt+)
    Page 3: Giant 01-03 FDM Bambu Lab X2D rules (23pt+)
    Page 4: Giant 04-05 SLA Resin Formlabs rules (23pt+)
    """
    qr_uri = make_qr_data_uri(url)
    logo_simple = svg_data_uri("logos/mushenzhen-simple-white.svg")
    logo_mach_simple = svg_data_uri("logos/machines-simple-white.svg")
    glyph0 = svg_data_uri("elements/machines-glyph-0.svg")
    glyph1 = svg_data_uri("elements/machines-glyph-1.svg")
    glyph2 = svg_data_uri("elements/machines-glyph-2.svg")
    glyph3 = svg_data_uri("elements/machines-glyph-3.svg")
    display_url = url.replace("https://", "").rstrip("/")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>muShenzhen 3D Print Station Giant Wall Poster (4x A4)</title>
  <style>
    {font_css()}
    @page {{
      size: A4 portrait;
      margin: 0;
    }}
    * {{
      box-sizing: border-box;
      border-radius: 0;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    html, body {{
      margin: 0;
      padding: 0;
      background: #FAFAED;
      color: #212121;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .page {{
      width: 210mm;
      height: 297mm;
      overflow: hidden;
      page-break-after: always;
      break-after: page;
      display: flex;
      flex-direction: column;
      background-color: #FAFAED;
      background-image:
        linear-gradient(to right, rgba(33, 33, 33, 0.05) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(33, 33, 33, 0.05) 1px, transparent 1px);
      background-size: 7.5mm 7.5mm;
    }}
    .page:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}

    /* Slim unified top bar (15mm) */
    .top-bar {{
      height: 15mm;
      background: #795E4B;
      border-bottom: 1.8mm solid #DFFF2F;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .top-bar--dark {{
      background: #212121;
    }}
    .top-logo {{
      width: 42mm;
      height: auto;
      display: block;
    }}
    .top-tag {{
      background: #212121;
      color: #DFFF2F;
      border: 0.6mm solid #DFFF2F;
      padding: 1.1mm 3.2mm;
      font-size: 9.5pt;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
    }}
    .top-tag--sla {{
      background: #00B3FA;
      color: #212121;
      border-color: #00B3FA;
    }}

    /* PAGE 1: FULL-PAGE GIANT QR */
    .qr-page-main {{
      flex: 1 1 auto;
      padding: 5.5mm 6.5mm 5.5mm;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
      gap: 4.5mm;
    }}
    .qr-giant-frame {{
      width: 194mm;
      height: 194mm;
      background: #FFFFFF;
      border: 1.8mm solid #212121;
      box-shadow: 3mm 3mm 0 #212121;
      padding: 2mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .qr-giant-frame img {{
      width: 100%;
      height: 100%;
      display: block;
    }}
    .qr-giant-footer {{
      width: 194mm;
      background: #212121;
      border: 1.4mm solid #212121;
      box-shadow: 3mm 3mm 0 #795E4B;
      padding: 4.5mm 6mm;
      text-align: center;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 1.8mm;
      flex: 1 1 auto;
    }}
    .qr-scan-en {{
      font-size: 32pt;
      font-weight: 700;
      line-height: 1;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: #DFFF2F;
    }}
    .qr-scan-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 16.5pt;
      font-weight: 600;
      color: #FFFFFF;
      letter-spacing: 0.05em;
    }}
    .qr-scan-url {{
      margin-top: 1.2mm;
      padding-top: 2mm;
      border-top: 0.6mm solid #44443E;
      width: 100%;
      font-size: 15pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      color: #DFFF2F;
    }}

    /* PAGES 2, 3, 4: GIANT HERO BANNER + FULL-PAGE CARD */
    .panel-hero {{
      height: 46mm;
      padding: 0 10mm;
      border-bottom: 1.6mm solid #212121;
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 1.8mm;
    }}
    .panel-hero--ink {{
      background: #212121;
      color: #FFFFFF;
    }}
    .panel-hero--fdm {{
      background: #795E4B;
      color: #FFFFFF;
    }}
    .panel-hero--sla {{
      background: #212121;
      color: #FFFFFF;
    }}
    .panel-hero-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4mm;
    }}
    .panel-hero-title {{
      margin: 0;
      font-size: 35pt;
      font-weight: 700;
      line-height: 1;
      letter-spacing: 0.03em;
      text-transform: uppercase;
    }}
    .panel-hero-title--lime {{
      color: #DFFF2F;
    }}
    .panel-hero-pill {{
      background: #DFFF2F;
      color: #212121;
      border: 0.8mm solid #212121;
      padding: 1.6mm 3.6mm;
      font-size: 12pt;
      font-weight: 700;
      letter-spacing: 0.06em;
      white-space: nowrap;
      text-transform: uppercase;
    }}
    .panel-hero-pill--sla {{
      background: #00B3FA;
      color: #212121;
    }}
    .panel-hero-sub {{
      font-size: 13pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      color: #FFFFFF;
      text-transform: uppercase;
    }}
    .panel-hero-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 15.5pt;
      font-weight: 600;
      color: #DFFF2F;
      letter-spacing: 0.04em;
    }}
    .panel-hero-zh--sla {{
      color: #00B3FA;
    }}

    .panel-main {{
      flex: 1 1 auto;
      padding: 7.5mm 9mm;
      display: flex;
      flex-direction: column;
    }}
    .big-card {{
      flex: 1 1 auto;
      background: #FFFFFF;
      border: 1.5mm solid #212121;
      box-shadow: 3mm 3mm 0 #212121;
      padding: 7.5mm 8mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .big-card-head {{
      margin: 0;
      font-size: 17pt;
      font-weight: 700;
      letter-spacing: 0.07em;
      text-transform: uppercase;
      color: #795E4B;
      border-bottom: 1.1mm solid #212121;
      padding-bottom: 3mm;
    }}
    .big-card-head--sla {{
      color: #0077B3;
    }}

    /* Huge Steps on Page 2 */
    .big-steps {{
      flex: 1 1 auto;
      display: flex;
      flex-direction: column;
      justify-content: space-evenly;
      gap: 6mm;
      padding-top: 3mm;
    }}
    .big-step-row {{
      display: grid;
      grid-template-columns: 23mm 1fr;
      gap: 5.5mm;
      align-items: start;
    }}
    .big-step-num {{
      background: #212121;
      color: #DFFF2F;
      border: 0.9mm solid #212121;
      font-size: 25pt;
      font-weight: 700;
      text-align: center;
      padding: 3.5mm 0;
      line-height: 1;
      font-variant-numeric: tabular-nums;
    }}
    .big-step-en {{
      font-size: 22pt;
      font-weight: 700;
      line-height: 1.14;
      color: #212121;
    }}
    .big-step-zh {{
      margin-top: 2mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 15.5pt;
      font-weight: 500;
      color: #4A4A44;
      line-height: 1.28;
    }}

    /* Huge Rules on Pages 3 & 4 */
    .big-rules {{
      flex: 1 1 auto;
      list-style: none;
      margin: 0;
      padding: 3mm 0 0;
      display: flex;
      flex-direction: column;
      justify-content: space-evenly;
      gap: 6mm;
    }}
    .big-rules li {{
      padding-left: 5.5mm;
      border-left: 2.6mm solid #795E4B;
    }}
    .big-rules--sla li {{
      border-left-color: #00B3FA;
    }}
    .big-rule-en {{
      font-size: 23pt;
      font-weight: 700;
      line-height: 1.12;
      color: #212121;
    }}
    .big-rule-detail {{
      margin-top: 1.8mm;
      font-size: 14pt;
      font-weight: 600;
      line-height: 1.24;
      color: #3A3A35;
    }}
    .big-rule-zh {{
      margin-top: 1.8mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 15pt;
      font-weight: 500;
      color: #52524C;
      line-height: 1.26;
    }}

    .glyph-row {{
      display: flex;
      align-items: center;
      gap: 2.2mm;
    }}
    .glyph-row img {{
      width: 9mm;
      height: 9mm;
      display: block;
    }}

    /* Slim unified bottom footer (11mm) */
    .bot-bar {{
      height: 11mm;
      background: #212121;
      border-top: 1.2mm solid #795E4B;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 9pt;
      color: #FAFAED;
    }}
    .bot-left {{
      display: flex;
      align-items: center;
      gap: 3.5mm;
      color: #DFFF2F;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .bot-logo {{
      height: 5mm;
      width: auto;
      display: block;
    }}
    .bot-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
    }}
  </style>
</head>
<body>

  <!-- PAGE 1 OF 4: FULL-PAGE GIANT QR CODE -->
  <section class="page">
    <header class="top-bar">
      <img class="top-logo" src="{logo_simple}" alt="mushenzhen">
      <span class="top-tag">3D PRINT STATION · PANEL 1 / 4</span>
    </header>
    <main class="qr-page-main">
      <div class="qr-giant-frame">
        <img src="{qr_uri}" alt="3D Print Station QR Code">
      </div>
      <div class="qr-giant-footer">
        <div class="qr-scan-en">SCAN TO PRINT</div>
        <div class="qr-scan-zh">扫码上传 .STL · 查看实时排队看板</div>
        <div class="qr-scan-url">{html.escape(display_url)}</div>
      </div>
    </main>
  </section>

  <!-- PAGE 2 OF 4: GIANT HOW TO PRINT STEPS -->
  <section class="page">
    <header class="top-bar">
      <img class="top-logo" src="{logo_simple}" alt="mushenzhen">
      <span class="top-tag">HOW TO PRINT · PANEL 2 / 4</span>
    </header>
    <section class="panel-hero panel-hero--ink">
      <div class="panel-hero-top">
        <h1 class="panel-hero-title panel-hero-title--lime">UPLOAD .STL ONLY</h1>
        <div class="glyph-row">
          <img src="{glyph0}" alt="">
          <img src="{glyph1}" alt="">
          <img src="{glyph2}" alt="">
          <img src="{glyph3}" alt="">
        </div>
      </div>
      <div class="panel-hero-sub">Sign in with Mu Pass · 1-10 .stl Parts · Single or 2-Color AMS</div>
      <div class="panel-hero-zh">仅上传 .STL 模型 · 支持多件拼盘与双色打印</div>
    </section>
    <main class="panel-main">
      <div class="big-card">
        <h2 class="big-card-head">3 Steps to Join Queue · 排队流程</h2>
        <div class="big-steps">
          <div class="big-step-row">
            <div class="big-step-num">01</div>
            <div>
              <div class="big-step-en">Upload 1-10 .stl files &amp; pick color</div>
              <div class="big-step-zh">上传 1-10 个 .stl 模型并选择单色、双色或树脂</div>
            </div>
          </div>
          <div class="big-step-row">
            <div class="big-step-num">02</div>
            <div>
              <div class="big-step-en">Check 3D preview &amp; print time</div>
              <div class="big-step-zh">查看 3D 底板预览与实时打印时间估算后确认</div>
            </div>
          </div>
          <div class="big-step-row">
            <div class="big-step-num">03</div>
            <div>
              <div class="big-step-en">Staff start print, collect at Ready</div>
              <div class="big-step-zh">工作人员切片并启动，状态变为待取件后领取</div>
            </div>
          </div>
        </div>
      </div>
    </main>
    <footer class="bot-bar">
      <div class="bot-left">
        <img class="bot-logo" src="{logo_mach_simple}" alt="machines">
        <span>mushenzhen · a city for makers</span>
      </div>
      <span class="bot-zh">视觉素材来源：mushenzhen</span>
    </footer>
  </section>

  <!-- PAGE 3 OF 4: GIANT 01-03 FDM RULES -->
  <section class="page">
    <header class="top-bar">
      <img class="top-logo" src="{logo_simple}" alt="mushenzhen">
      <span class="top-tag">FDM RULES · PANEL 3 / 4</span>
    </header>
    <section class="panel-hero panel-hero--fdm">
      <div class="panel-hero-top">
        <h1 class="panel-hero-title">01-03 FDM</h1>
        <span class="panel-hero-pill">BAMBU LAB X2D</span>
      </div>
      <div class="panel-hero-zh">熔融打印 · 4 色 AMS 自动换色 · 强韧实用结构件</div>
    </section>
    <main class="panel-main">
      <div class="big-card">
        <h2 class="big-card-head">FDM Station Rules · 熔融打印规则</h2>
        <ul class="big-rules">
          <li>
            <div class="big-rule-en">Pick 1 or 2 filament colors</div>
            <div class="big-rule-detail">Auto-routed to a matching X2D · 1 to 10 .stl parts per plate</div>
            <div class="big-rule-zh">支持单色或双色 AMS · 按颜色自动分配可用打印机</div>
          </li>
          <li>
            <div class="big-rule-en">Daytime limit: 3 hours</div>
            <div class="big-rule-detail">Longer prints automatically queue for overnight runs</div>
            <div class="big-rule-zh">日间单次打印上限 3 小时，超时任务安排过夜打印</div>
          </li>
          <li>
            <div class="big-rule-en">Staff check bed &amp; launch</div>
            <div class="big-rule-detail">Wait until your ticket shows Ready before pickup</div>
            <div class="big-rule-zh">工作人员确认底板洁净后启动，显示待取件后领取</div>
          </li>
        </ul>
      </div>
    </main>
    <footer class="bot-bar">
      <div class="bot-left">
        <img class="bot-logo" src="{logo_mach_simple}" alt="machines">
        <span>01 AMBER · 02 COBALT · 03 JADE</span>
      </div>
      <span class="bot-zh">视觉素材来源：mushenzhen</span>
    </footer>
  </section>

  <!-- PAGE 4 OF 4: GIANT 04-05 SLA RESIN RULES -->
  <section class="page">
    <header class="top-bar top-bar--dark">
      <img class="top-logo" src="{logo_simple}" alt="mushenzhen">
      <span class="top-tag top-tag--sla">SLA RESIN RULES · PANEL 4 / 4</span>
    </header>
    <section class="panel-hero panel-hero--sla">
      <div class="panel-hero-top">
        <h1 class="panel-hero-title">04-05 SLA RESIN</h1>
        <span class="panel-hero-pill panel-hero-pill--sla">W · C · WC</span>
      </div>
      <div class="panel-hero-zh panel-hero-zh--sla">Formlabs 光固化树脂 · 高精度与光滑表面</div>
    </section>
    <main class="panel-main">
      <div class="big-card">
        <h2 class="big-card-head big-card-head--sla">Resin Safety &amp; Rules · 光固化规则与安全</h2>
        <ul class="big-rules big-rules--sla">
          <li>
            <div class="big-rule-en">Smooth, fine-detail parts</div>
            <div class="big-rule-detail">04 RUBY: Alpha Clear V1 · 05 QUARTZ: Alpha Grey V1</div>
            <div class="big-rule-zh">适合精细结构与光滑表面（透明 / 灰色树脂）</div>
          </li>
          <li>
            <div class="big-rule-en">Operator runs Wash &amp; Cure</div>
            <div class="big-rule-detail">Staff handle plate batching, IPA Wash (W), UV Cure (C)</div>
            <div class="big-rule-zh">仅限工作人员操作拼盘、酒精清洗(W)与紫外固化(C)</div>
          </li>
          <li>
            <div class="big-rule-en">Wear nitrile gloves always</div>
            <div class="big-rule-detail">Required near uncured resin &amp; IPA wash stations</div>
            <div class="big-rule-zh">靠近未固化树脂与酒精清洗槽必须佩戴丁腈手套</div>
          </li>
        </ul>
      </div>
    </main>
    <footer class="bot-bar">
      <div class="bot-left">
        <img class="bot-logo" src="{logo_mach_simple}" alt="machines">
        <span>04 RUBY · 05 QUARTZ · OPERATOR ONLY</span>
      </div>
      <span class="bot-zh">视觉素材来源：mushenzhen</span>
    </footer>
  </section>

</body>
</html>
"""


def build_giant_wall_poster_3xa4_html(url: str) -> str:
    """Build 3-page A4 Portrait tiled wall centerpiece (630 x 297 mm when taped 1 | 2 | 3)."""
    qr_uri = make_qr_data_uri(url)
    logo_musz = svg_data_uri("logos/mushenzhen-full-white.svg")
    logo_mach = svg_data_uri("logos/machines-full-white.svg")
    glyph0 = svg_data_uri("elements/machines-glyph-0.svg")
    glyph1 = svg_data_uri("elements/machines-glyph-1.svg")
    glyph2 = svg_data_uri("elements/machines-glyph-2.svg")
    glyph3 = svg_data_uri("elements/machines-glyph-3.svg")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>muShenzhen 3D Print Station Giant Wall Poster (3x A4 Side-by-Side)</title>
  <style>
    {font_css()}
    @page {{
      size: A4 portrait;
      margin: 0;
    }}
    * {{
      box-sizing: border-box;
      border-radius: 0;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    html, body {{
      margin: 0;
      padding: 0;
      background: #FAFAED;
      color: #212121;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .page {{
      width: 210mm;
      height: 297mm;
      overflow: hidden;
      page-break-after: always;
      break-after: page;
      display: flex;
      flex-direction: column;
      background-color: #FAFAED;
      background-image:
        linear-gradient(to right, rgba(33, 33, 33, 0.055) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(33, 33, 33, 0.055) 1px, transparent 1px);
      background-size: 7.5mm 7.5mm;
      position: relative;
    }}
    .page:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}

    /* Seam join guides on inner vertical edges */
    .seam-right {{
      position: absolute;
      top: 0;
      right: 0;
      width: 0;
      height: 297mm;
      border-right: 0.45mm dashed rgba(223, 255, 47, 0.45);
      pointer-events: none;
    }}
    .seam-left {{
      position: absolute;
      top: 0;
      left: 0;
      width: 0;
      height: 297mm;
      border-left: 0.45mm dashed rgba(223, 255, 47, 0.45);
      pointer-events: none;
    }}

    /* ROW 1: Assembly Bar + Brand Header (Exact 40mm height on all 3 pages) */
    .top-guide {{
      height: 7.5mm;
      background: #5E4839;
      color: #F3EFE2;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 7.6pt;
      font-weight: 700;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      border-bottom: 0.4mm solid rgba(255, 255, 255, 0.16);
    }}
    .top-guide .lime {{
      color: #DFFF2F;
    }}
    .header-band {{
      height: 32.5mm;
      background: #795E4B;
      border-bottom: 2mm solid #DFFF2F;
      padding: 0 10mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .header-band--left {{
      justify-content: flex-start;
    }}
    .header-band--right {{
      justify-content: flex-end;
    }}
    .header-logo {{
      width: 72mm;
      height: auto;
      display: block;
    }}
    .header-center-copy {{
      text-align: center;
    }}
    .header-kicker {{
      font-size: 11.5pt;
      font-weight: 700;
      letter-spacing: 0.14em;
      text-transform: uppercase;
      color: #DFFF2F;
    }}
    .header-zh-big {{
      margin-top: 1.5mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 15.5pt;
      font-weight: 600;
      color: #FFFFFF;
      letter-spacing: 0.08em;
    }}

    /* ROW 2: Continuous Giant Title Band (Exact 32mm height on all 3 pages) */
    .title-band {{
      height: 32mm;
      background: #212121;
      color: #FFFFFF;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: center;
      border-bottom: 1.2mm solid #212121;
    }}
    .title-band--left {{
      justify-content: flex-end;
      padding-right: 7mm;
    }}
    .title-band--right {{
      justify-content: space-between;
      padding-left: 7mm;
      padding-right: 9mm;
    }}
    .mega-title {{
      margin: 0;
      font-size: 40pt;
      font-weight: 700;
      line-height: 1;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .mega-title--lime {{
      color: #DFFF2F;
    }}
    .glyph-row {{
      display: flex;
      align-items: center;
      gap: 2.2mm;
      flex-shrink: 0;
    }}
    .glyph-row img {{
      width: 11.5mm;
      height: 11.5mm;
      display: block;
    }}

    /* ROW 3: Main Body Area (Exact 165mm height on all 3 pages) */
    .body-area {{
      height: 165mm;
      padding: 8mm 10mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 5.5mm;
    }}

    /* Sheet 1: Giant QR Card */
    .qr-hero {{
      flex: 1 1 auto;
      background: #FFFFFF;
      border: 1.3mm solid #212121;
      box-shadow: 2.8mm 2.8mm 0 #212121;
      padding: 5.5mm;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
    }}
    .qr-frame {{
      width: 113mm;
      height: 113mm;
      background: #FFFFFF;
      border: 0.8mm solid #212121;
      padding: 2mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .qr-frame img {{
      width: 100%;
      height: 100%;
      display: block;
    }}
    .scan-banner {{
      width: 100%;
      background: #212121;
      padding: 3.4mm 4mm;
      text-align: center;
    }}
    .scan-en {{
      font-size: 16.5pt;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
      color: #DFFF2F;
      line-height: 1.1;
    }}
    .scan-zh {{
      margin-top: 1mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 12pt;
      font-weight: 600;
      color: #FFFFFF;
      letter-spacing: 0.05em;
    }}

    /* Sheet 2: Upload .STL Callout + 3 Big Steps */
    .stl-banner {{
      background: #212121;
      border: 1.2mm solid #212121;
      box-shadow: 2.5mm 2.5mm 0 #795E4B;
      padding: 4.5mm 5.5mm;
      text-align: center;
    }}
    .stl-kicker {{
      font-size: 10pt;
      font-weight: 700;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      color: #FFFFFF;
    }}
    .stl-big {{
      margin-top: 1.2mm;
      font-size: 23.5pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: #DFFF2F;
      line-height: 1.08;
    }}
    .stl-zh {{
      margin-top: 1.2mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 10.5pt;
      font-weight: 500;
      color: #E2E2D8;
    }}
    .steps-card {{
      flex: 1 1 auto;
      background: #FFFFFF;
      border: 1.3mm solid #212121;
      box-shadow: 2.8mm 2.8mm 0 #212121;
      padding: 5.5mm 6mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .section-head {{
      margin: 0;
      font-size: 12.5pt;
      font-weight: 700;
      letter-spacing: 0.07em;
      text-transform: uppercase;
      color: #795E4B;
      border-bottom: 0.9mm solid #212121;
      padding-bottom: 2.2mm;
    }}
    .step-item {{
      display: grid;
      grid-template-columns: 15mm 1fr;
      gap: 4mm;
      align-items: start;
    }}
    .step-badge {{
      background: #212121;
      color: #DFFF2F;
      font-size: 16pt;
      font-weight: 700;
      text-align: center;
      padding: 2mm 0;
      line-height: 1;
      border: 0.6mm solid #212121;
    }}
    .step-en {{
      font-size: 13.8pt;
      font-weight: 700;
      line-height: 1.18;
      color: #212121;
    }}
    .step-zh {{
      margin-top: 1mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 10.6pt;
      font-weight: 500;
      color: #4A4A44;
      line-height: 1.25;
    }}

    /* Sheet 3: FDM vs SLA Rules */
    .rule-card {{
      flex: 1 1 0;
      background: #FFFFFF;
      border: 1.2mm solid #212121;
      box-shadow: 2.5mm 2.5mm 0 #212121;
      display: flex;
      flex-direction: column;
    }}
    .rule-head {{
      background: #795E4B;
      color: #FFFFFF;
      padding: 3.2mm 4.8mm;
      border-bottom: 0.9mm solid #212121;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 3mm;
    }}
    .rule-head--sla {{
      background: #212121;
    }}
    .rule-title {{
      font-size: 12.2pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
    }}
    .rule-pill {{
      background: #DFFF2F;
      color: #212121;
      font-size: 8.8pt;
      font-weight: 700;
      padding: 0.9mm 2.4mm;
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .rule-pill--sla {{
      background: #00B3FA;
      color: #212121;
    }}
    .rule-list {{
      flex: 1 1 auto;
      list-style: none;
      margin: 0;
      padding: 4mm 5mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 2.5mm;
    }}
    .rule-list li {{
      padding-left: 3.5mm;
      border-left: 1.4mm solid #795E4B;
    }}
    .rule-card--sla .rule-list li {{
      border-left-color: #00B3FA;
    }}
    .rule-en {{
      font-size: 11.4pt;
      font-weight: 700;
      line-height: 1.18;
      color: #212121;
    }}
    .rule-zh {{
      margin-top: 0.7mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 9.6pt;
      font-weight: 500;
      color: #4A4A44;
    }}

    /* ROW 4: GIANT CONTINUOUS 3-SHEET URL STRIP (Exact 60mm height on all 3 pages) */
    .url-band {{
      height: 60mm;
      background: #212121;
      border-top: 2.2mm solid #DFFF2F;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
    }}
    .url-meta {{
      height: 13mm;
      padding: 2.5mm 9mm 0;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 9.2pt;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #C7C7BC;
    }}
    .https-pill {{
      background: #DFFF2F;
      color: #212121;
      padding: 0.6mm 2.4mm;
      font-size: 9pt;
      font-weight: 700;
      letter-spacing: 0.08em;
    }}
    .url-giant-row {{
      height: 36mm;
      display: flex;
      align-items: center;
      padding: 0 7mm;
    }}
    .url-giant-row--left {{
      justify-content: flex-end;
      padding-right: 6mm;
    }}
    .url-giant-row--center {{
      justify-content: center;
      padding: 0 4mm;
    }}
    .url-giant-row--right {{
      justify-content: flex-start;
      padding-left: 6mm;
    }}
    .url-giant-text {{
      font-size: 62pt;
      font-weight: 700;
      line-height: 1;
      letter-spacing: 0.005em;
      color: #DFFF2F;
      white-space: nowrap;
    }}
    .url-footer {{
      height: 10mm;
      background: #161616;
      border-top: 0.5mm solid #3B3B36;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 8.4pt;
      color: #D8D8CE;
    }}
    .url-footer .lime {{
      color: #DFFF2F;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .url-footer .zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
    }}
  </style>
</head>
<body>

  <!-- PANEL 1 OF 3 (LEFT) -->
  <section class="page">
    <div class="seam-right"></div>
    <div class="top-guide">
      <span class="lime">WALL POSTER · PANEL 1 OF 3 · LEFT</span>
      <span>TAPE RIGHT EDGE TO PANEL 2 -&gt;</span>
    </div>
    <header class="header-band header-band--left">
      <img class="header-logo" src="{logo_musz}" alt="mushenzhen">
    </header>
    <div class="title-band title-band--left">
      <h1 class="mega-title">3D PRINT</h1>
    </div>
    <main class="body-area">
      <div class="qr-hero">
        <div class="qr-frame">
          <img src="{qr_uri}" alt="3D Print Station QR Code">
        </div>
        <div class="scan-banner">
          <div class="scan-en">Scan to join the print queue</div>
          <div class="scan-zh">扫码上传模型 · 查看实时打印队列</div>
        </div>
      </div>
    </main>
    <footer class="url-band">
      <div class="url-meta">
        <span class="https-pill">HTTPS://</span>
        <span>Open in browser · 浏览器直接访问</span>
      </div>
      <div class="url-giant-row url-giant-row--left">
        <div class="url-giant-text">print.</div>
      </div>
      <div class="url-footer">
        <span class="lime">mushenzhen · a city for makers</span>
        <span>PANEL 1 / 3</span>
      </div>
    </footer>
  </section>

  <!-- PANEL 2 OF 3 (CENTER) -->
  <section class="page">
    <div class="seam-left"></div>
    <div class="seam-right"></div>
    <div class="top-guide">
      <span>&lt;- TAPE TO PANEL 1</span>
      <span class="lime">PANEL 2 OF 3 · CENTER</span>
      <span>TAPE TO PANEL 3 -&gt;</span>
    </div>
    <header class="header-band">
      <div class="header-center-copy">
        <div class="header-kicker">5 Printers · Live Queue &amp; 3D Preview</div>
        <div class="header-zh-big">3D 打印与光固化工作站 · 扫码排队看板</div>
      </div>
    </header>
    <div class="title-band">
      <div class="mega-title mega-title--lime">&amp; SLA RESIN</div>
    </div>
    <main class="body-area">
      <div class="stl-banner">
        <div class="stl-kicker">Sign in with Mu Pass or staff access</div>
        <div class="stl-big">UPLOAD .STL ONLY</div>
        <div class="stl-zh">仅上传 .STL 模型文件 · 使用 Mu 通行证登录</div>
      </div>

      <div class="steps-card">
        <h2 class="section-head">How to print · 排队流程</h2>
        <div class="step-item">
          <div class="step-badge">01</div>
          <div>
            <div class="step-en">Upload .stl &amp; pick color or resin</div>
            <div class="step-zh">上传 .stl 文件并选择耗材颜色或树脂型号</div>
          </div>
        </div>
        <div class="step-item">
          <div class="step-badge">02</div>
          <div>
            <div class="step-en">Check 3D build-plate preview &amp; confirm</div>
            <div class="step-zh">查看 3D 底板预览与尺寸估算后确认排队</div>
          </div>
        </div>
        <div class="step-item">
          <div class="step-badge">03</div>
          <div>
            <div class="step-en">Staff slice &amp; start, collect when Ready</div>
            <div class="step-zh">工作人员切片并启动，显示待取件后领取成品</div>
          </div>
        </div>
      </div>
    </main>
    <footer class="url-band">
      <div class="url-meta" style="justify-content:center;">
        <span>Live Fleet Status · Auto Color Routing · Instant 3D Check</span>
      </div>
      <div class="url-giant-row url-giant-row--center">
        <div class="url-giant-text">example.com</div>
      </div>
      <div class="url-footer">
        <span>Print A4 at 100% scale</span>
        <span class="lime">TAPE PANELS 1 | 2 | 3 SIDE BY SIDE</span>
        <span>PANEL 2 / 3</span>
      </div>
    </footer>
  </section>

  <!-- PANEL 3 OF 3 (RIGHT) -->
  <section class="page">
    <div class="seam-left"></div>
    <div class="top-guide">
      <span>&lt;- TAPE LEFT EDGE TO PANEL 2</span>
      <span class="lime">WALL POSTER · PANEL 3 OF 3 · RIGHT</span>
    </div>
    <header class="header-band header-band--right">
      <img class="header-logo" src="{logo_mach}" alt="mushenzhen machines">
    </header>
    <div class="title-band title-band--right">
      <div class="mega-title">STATION</div>
      <div class="glyph-row">
        <img src="{glyph0}" alt="">
        <img src="{glyph1}" alt="">
        <img src="{glyph2}" alt="">
        <img src="{glyph3}" alt="">
      </div>
    </div>
    <main class="body-area">
      <article class="rule-card">
        <div class="rule-head">
          <span class="rule-title">01-03 FDM · 熔融打印</span>
          <span class="rule-pill">BAMBU X2D</span>
        </div>
        <ul class="rule-list">
          <li>
            <div class="rule-en">Pick filament color, auto-routed to any X2D</div>
            <div class="rule-zh">按颜色自动分配可用机器，无需指定单台打印机</div>
          </li>
          <li>
            <div class="rule-en">Daytime limit: 3 hours. Longer runs overnight.</div>
            <div class="rule-zh">日间单次打印上限 3 小时，超时任务安排过夜打印</div>
          </li>
          <li>
            <div class="rule-en">Staff verify a clear bed &amp; launch every job</div>
            <div class="rule-zh">工作人员确认底板洁净后启动打印</div>
          </li>
        </ul>
      </article>

      <article class="rule-card rule-card--sla">
        <div class="rule-head rule-head--sla">
          <span class="rule-title">04-05 SLA RESIN · 光固化</span>
          <span class="rule-pill rule-pill--sla">W · C · WC</span>
        </div>
        <ul class="rule-list">
          <li>
            <div class="rule-en">Smooth, high-detail parts in Alpha Clear or Grey</div>
            <div class="rule-zh">精细表面与小尺寸结构件，透明或灰色树脂</div>
          </li>
          <li>
            <div class="rule-en">Operator runs batching, IPA Wash, UV Cure</div>
            <div class="rule-zh">仅限工作人员执行拼盘、酒精清洗(W)与固化(C)</div>
          </li>
          <li>
            <div class="rule-en">Wear nitrile gloves near uncured resin &amp; IPA</div>
            <div class="rule-zh">靠近未固化树脂与清洗槽必须佩戴丁腈手套</div>
          </li>
        </ul>
      </article>
    </main>
    <footer class="url-band">
      <div class="url-meta" style="justify-content:flex-end;">
        <span>3D Print &amp; Formlabs Resin Station</span>
      </div>
      <div class="url-giant-row url-giant-row--right">
        <div class="url-giant-text">/musz-print</div>
      </div>
      <div class="url-footer">
        <span>PANEL 3 / 3</span>
        <span class="zh">视觉素材来源：mushenzhen</span>
      </div>
    </footer>
  </section>

</body>
</html>
"""


def build_printer_wall_sheets_5xa4_html(url: str) -> str:
    """Build 5-page A4 Portrait PDF: 1 uncluttered high-visibility wall plaque per printer."""
    logo_simple = svg_data_uri("logos/mushenzhen-simple-white.svg")
    logo_mach_simple = svg_data_uri("logos/machines-simple-white.svg")
    sep = "&" if "?" in url else "?"

    pages_html = []
    for p in PRINTERS:
        deep_url = f"{url}{sep}{urlencode({'machine': p['id']})}"
        short_query = f"?machine={p['id']}"
        qr_uri = make_qr_data_uri(deep_url)
        is_sla = p["track"] == "sla"

        if not is_sla:
            track_badge = "FDM · BAMBU LAB X2D"
            badge_cls = "track-pill--fdm"
            top_bg = "#795E4B"
            spools_rows = []
            for slot, cname, chex, is_light in p["spools"]:
                fg = "#212121" if is_light else "#FFFFFF"
                slot_bg = "rgba(33,33,33,0.12)" if is_light else "rgba(255,255,255,0.2)"
                spools_rows.append(
                    f"""
                    <div class="spool-row" style="background:{chex};color:{fg};">
                      <span class="spool-name" style="color:{fg};">{html.escape(cname)}</span>
                      <span class="spool-slot" style="color:{fg};background:{slot_bg};">{html.escape(slot)}</span>
                    </div>
                    """
                )
            material_card = f"""
              <section class="spec-card">
                <div class="spec-head">
                  <span>AMS 2 PRO · LOADED COLORS</span>
                  <span class="spec-head-zh">当前耗材</span>
                </div>
                <div class="spool-grid">
                  {"".join(spools_rows)}
                </div>
              </section>
            """
        else:
            track_badge = "SLA RESIN · OPERATOR ONLY"
            badge_cls = "track-pill--sla"
            top_bg = "#212121"
            material_card = f"""
              <section class="spec-card spec-card--sla">
                <div class="spec-head spec-head--sla">
                  <span>LOADED RESIN · 光固化树脂</span>
                  <span class="spec-head-zh">OPERATOR ONLY</span>
                </div>
                <div class="resin-body">
                  <div class="resin-hero">
                    <div class="resin-swatch" style="background:{p['resin_swatch']};"></div>
                    <div>
                      <div class="resin-name">{html.escape(p['resin_name'])}</div>
                      <div class="resin-zh">{html.escape(p['resin_zh'])}</div>
                    </div>
                  </div>
                  <div class="sla-stages">
                    <span class="stage-pill">1. PRINT</span>
                    <span class="stage-arrow">-&gt;</span>
                    <span class="stage-pill stage-pill--blue">2. WASH (W)</span>
                    <span class="stage-arrow">-&gt;</span>
                    <span class="stage-pill stage-pill--blue">3. CURE (C)</span>
                  </div>
                </div>
              </section>
            """

        pages_html.append(
            f"""
            <section class="page">
              <header class="brand-bar" style="background:{top_bg};">
                <img class="brand-logo" src="{logo_simple}" alt="mushenzhen">
                <span class="track-pill {badge_cls}">{html.escape(track_badge)}</span>
              </header>

              <section class="machine-hero" style="background:{p['accent']};color:{p['accent_ink']};">
                <div class="machine-num-box" style="border-color:{p['accent_ink']};">{html.escape(p['num'])}</div>
                <div class="machine-id-text">
                  <h1 class="machine-name">{html.escape(p['name'])}</h1>
                  <div class="machine-sub">{html.escape(p['model'])} &middot; {html.escape(p['build_vol'])}</div>
                </div>
              </section>

              <main class="sheet-body">
                {material_card}

                <section class="qr-section">
                  <div class="qr-box">
                    <img src="{qr_uri}" alt="QR for {html.escape(p['num'])} {html.escape(p['name'])}">
                  </div>
                  <div class="qr-copy">
                    <div class="qr-kicker">SCAN · {html.escape(p['num'])} {html.escape(p['name'])}</div>
                    <h2 class="qr-title">Live Status<br>&amp; Queue</h2>
                    <div class="qr-title-zh">扫码查看实时进度与排队</div>
                    <div class="qr-url">print.example.com/musz-print/<br><strong>{html.escape(short_query)}</strong></div>
                  </div>
                </section>
              </main>

              <footer class="sheet-footer">
                <div class="footer-left">
                  <img class="footer-logo" src="{logo_mach_simple}" alt="mushenzhen machines">
                  <span>mushenzhen · a city for makers</span>
                </div>
                <span class="footer-zh">视觉素材来源：mushenzhen</span>
              </footer>
            </section>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>muShenzhen Per-Printer Wall Plaques (5x A4 Portrait)</title>
  <style>
    {font_css()}
    @page {{
      size: A4 portrait;
      margin: 0;
    }}
    * {{
      box-sizing: border-box;
      border-radius: 0;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    html, body {{
      margin: 0;
      padding: 0;
      background: #FAFAED;
      color: #212121;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .page {{
      width: 210mm;
      height: 297mm;
      overflow: hidden;
      page-break-after: always;
      break-after: page;
      display: flex;
      flex-direction: column;
      background-color: #FAFAED;
      background-image:
        linear-gradient(to right, rgba(33, 33, 33, 0.05) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(33, 33, 33, 0.05) 1px, transparent 1px);
      background-size: 7.5mm 7.5mm;
    }}
    .page:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}

    /* 1. Brand Bar (18mm) */
    .brand-bar {{
      height: 18mm;
      padding: 0 9mm;
      border-bottom: 1.8mm solid #DFFF2F;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .brand-logo {{
      width: 46mm;
      height: auto;
      display: block;
    }}
    .track-pill {{
      font-size: 14.5pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      padding: 1.8mm 4.2mm;
      border: 0.8mm solid #212121;
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .track-pill--fdm {{
      background: #DFFF2F;
      color: #212121;
    }}
    .track-pill--sla {{
      background: #00B3FA;
      color: #212121;
    }}

    /* 2. Huge Machine Identity Hero (58mm) */
    .machine-hero {{
      height: 58mm;
      padding: 0 9mm;
      border-bottom: 1.8mm solid #212121;
      display: flex;
      align-items: center;
      gap: 7mm;
    }}
    .machine-num-box {{
      width: 38mm;
      height: 38mm;
      border: 1.8mm solid currentColor;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 50pt;
      font-weight: 700;
      line-height: 1;
      font-variant-numeric: tabular-nums;
      flex-shrink: 0;
    }}
    .machine-id-text {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      min-width: 0;
    }}
    .machine-name {{
      margin: 0;
      font-size: 56pt;
      font-weight: 700;
      line-height: 0.94;
      letter-spacing: 0.03em;
      text-transform: uppercase;
    }}
    .machine-sub {{
      margin-top: 2.2mm;
      font-size: 20.5pt;
      font-weight: 700;
      letter-spacing: 0.02em;
      line-height: 1.05;
      white-space: nowrap;
    }}

    /* 3. Uncluttered Sheet Body (211mm) */
    .sheet-body {{
      flex: 1 1 auto;
      padding: 8mm 9mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 8mm;
    }}

    /* Giant Full-Width Loaded Materials Card (100mm) */
    .spec-card {{
      height: 100mm;
      background: #FFFFFF;
      border: 1.5mm solid #212121;
      box-shadow: 3mm 3mm 0 #212121;
      display: flex;
      flex-direction: column;
    }}
    .spec-head {{
      background: #795E4B;
      color: #FFFFFF;
      padding: 3.6mm 5.5mm;
      border-bottom: 1.2mm solid #212121;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 18.5pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      line-height: 1.05;
    }}
    .spec-head--sla {{
      background: #212121;
      color: #DFFF2F;
    }}
    .spec-head-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 16.5pt;
      font-weight: 600;
      color: #DFFF2F;
    }}
    .spec-head--sla .spec-head-zh {{
      color: #00B3FA;
      font-family: "Chakra Petch", sans-serif;
      font-size: 16pt;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}

    .spool-grid {{
      flex: 1 1 auto;
      padding: 5mm 5.5mm;
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 4.5mm 5mm;
      align-content: stretch;
    }}
    .spool-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 2.5mm;
      border: 1.3mm solid #212121;
      padding: 4.5mm 5mm;
    }}
    .spool-name {{
      font-size: 27pt;
      font-weight: 700;
      line-height: 1;
      letter-spacing: 0.02em;
      text-transform: uppercase;
    }}
    .spool-slot {{
      font-size: 14pt;
      font-weight: 700;
      text-transform: uppercase;
      padding: 1.5mm 2.6mm;
      letter-spacing: 0.04em;
      white-space: nowrap;
    }}

    .resin-body {{
      flex: 1 1 auto;
      padding: 5mm 5.5mm 5.5mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 4.5mm;
    }}
    .resin-hero {{
      display: flex;
      align-items: center;
      gap: 6mm;
    }}
    .resin-swatch {{
      width: 26mm;
      height: 26mm;
      border: 1.3mm solid #212121;
      flex-shrink: 0;
    }}
    .resin-name {{
      font-size: 36pt;
      font-weight: 700;
      line-height: 1;
      color: #212121;
    }}
    .resin-zh {{
      margin-top: 2mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 19pt;
      font-weight: 600;
      color: #4A4A44;
    }}
    .sla-stages {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 2.2mm;
    }}
    .stage-pill {{
      flex: 1 1 0;
      text-align: center;
      background: #212121;
      color: #DFFF2F;
      border: 1.2mm solid #212121;
      font-size: 20.5pt;
      font-weight: 700;
      padding: 5.5mm 2mm;
      line-height: 1;
      white-space: nowrap;
      letter-spacing: 0.01em;
    }}
    .stage-pill--blue {{
      background: #00B3FA;
      color: #212121;
    }}
    .stage-arrow {{
      font-size: 19pt;
      font-weight: 700;
      color: #795E4B;
    }}

    /* 4. Giant Per-Machine QR Section */
    .qr-section {{
      flex: 1 1 auto;
      background: #FFFFFF;
      border: 1.5mm solid #212121;
      box-shadow: 3mm 3mm 0 #212121;
      padding: 4.8mm;
      display: grid;
      grid-template-columns: 74mm 1fr;
      gap: 5.5mm;
      align-items: center;
    }}
    .qr-box {{
      width: 74mm;
      height: 74mm;
      background: #FFFFFF;
      border: 1.1mm solid #212121;
      padding: 1.4mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .qr-box img {{
      width: 100%;
      height: 100%;
      display: block;
    }}
    .qr-copy {{
      display: flex;
      flex-direction: column;
      justify-content: center;
      gap: 3mm;
    }}
    .qr-kicker {{
      display: inline-block;
      align-self: flex-start;
      background: #212121;
      color: #DFFF2F;
      font-size: 17pt;
      font-weight: 700;
      letter-spacing: 0.06em;
      padding: 1.8mm 4mm;
    }}
    .qr-title {{
      margin: 0;
      font-size: 28pt;
      font-weight: 700;
      line-height: 1.02;
      color: #212121;
    }}
    .qr-title-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 19pt;
      font-weight: 600;
      line-height: 1.15;
      color: #212121;
    }}
    .qr-url {{
      margin-top: 0.8mm;
      background: #FAFAED;
      border: 1mm solid #212121;
      padding: 2.4mm 3.2mm;
      font-size: 14pt;
      font-weight: 700;
      line-height: 1.22;
      color: #212121;
    }}
    .qr-url strong {{
      font-size: 18pt;
      font-weight: 700;
      color: #212121;
    }}

    /* 5. Footer (13mm) */
    .sheet-footer {{
      height: 13mm;
      background: #212121;
      border-top: 1.4mm solid #795E4B;
      padding: 0 9mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      color: #FFFFFF;
      font-size: 12pt;
    }}
    .footer-left {{
      display: flex;
      align-items: center;
      gap: 4mm;
      color: #DFFF2F;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .footer-logo {{
      height: 5.5mm;
      width: auto;
      display: block;
    }}
    .footer-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      color: #FAFAED;
    }}
  </style>
</head>
<body>
  {"".join(pages_html)}
</body>
</html>
"""


def build_giant_url_banner_3xa4_landscape_html() -> str:
    """Build 3-page A4 Landscape mega URL banner (891 x 210 mm when taped 1 | 2 | 3)."""
    logo_simple = svg_data_uri("logos/mushenzhen-simple-white.svg")
    logo_mach_simple = svg_data_uri("logos/machines-simple-white.svg")
    glyph0 = svg_data_uri("elements/machines-glyph-0.svg")
    glyph1 = svg_data_uri("elements/machines-glyph-1.svg")
    glyph2 = svg_data_uri("elements/machines-glyph-2.svg")
    glyph3 = svg_data_uri("elements/machines-glyph-3.svg")

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>muShenzhen 3D Print Station Giant URL Banner (3x A4 Landscape)</title>
  <style>
    {font_css()}
    @page {{
      size: A4 landscape;
      margin: 0;
    }}
    * {{
      box-sizing: border-box;
      border-radius: 0;
      -webkit-print-color-adjust: exact;
      print-color-adjust: exact;
    }}
    html, body {{
      margin: 0;
      padding: 0;
      background: #212121;
      color: #FFFFFF;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .page {{
      width: 297mm;
      height: 210mm;
      overflow: hidden;
      page-break-after: always;
      break-after: page;
      display: flex;
      flex-direction: column;
      background: #212121;
      position: relative;
    }}
    .page:last-child {{
      page-break-after: auto;
      break-after: auto;
    }}
    .seam-right {{
      position: absolute;
      top: 0;
      right: 0;
      height: 210mm;
      border-right: 0.5mm dashed rgba(223, 255, 47, 0.45);
    }}
    .seam-left {{
      position: absolute;
      top: 0;
      left: 0;
      height: 210mm;
      border-left: 0.5mm dashed rgba(223, 255, 47, 0.45);
    }}

    /* Slim Top Band (26mm total on all 3 sheets -> leaves 166mm pure URL height!) */
    .top-band {{
      height: 26mm;
      background: #795E4B;
      border-bottom: 2.5mm solid #DFFF2F;
      padding: 0 11mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .top-band--center {{
      justify-content: center;
      gap: 7mm;
    }}
    .banner-logo {{
      height: 8.5mm;
      width: auto;
      display: block;
    }}
    .banner-tag {{
      font-size: 17pt;
      font-weight: 700;
      letter-spacing: 0.07em;
      text-transform: uppercase;
      color: #FFFFFF;
    }}
    .https-pill {{
      background: #DFFF2F;
      color: #212121;
      padding: 1.2mm 3.8mm;
      font-size: 13pt;
      font-weight: 700;
      letter-spacing: 0.08em;
    }}
    .banner-kicker {{
      font-size: 17pt;
      font-weight: 700;
      letter-spacing: 0.08em;
      text-transform: uppercase;
      color: #DFFF2F;
    }}
    .banner-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 15pt;
      font-weight: 600;
      color: #FFFFFF;
      letter-spacing: 0.06em;
    }}
    .glyph-row {{
      display: flex;
      align-items: center;
      gap: 2.5mm;
    }}
    .glyph-row img {{
      width: 10mm;
      height: 10mm;
      display: block;
    }}

    /* MASSIVE Edge-to-Edge URL Band (164mm height!) */
    .mega-band {{
      height: 164mm;
      background: #212121;
      display: flex;
      align-items: center;
      padding: 0 6mm;
    }}
    .mega-band--left {{
      justify-content: flex-end;
      padding-right: 5mm;
    }}
    .mega-band--center {{
      justify-content: center;
      padding: 0 4mm;
    }}
    .mega-band--right {{
      justify-content: flex-start;
      padding-left: 5mm;
    }}
    .mega-url {{
      font-size: 126pt;
      font-weight: 700;
      line-height: 0.95;
      letter-spacing: -0.025em;
      color: #DFFF2F;
      white-space: nowrap;
      transform: scaleY(1.16);
      transform-origin: center center;
    }}

    /* Slim Bottom Strip (20mm on all 3 sheets) */
    .bottom-band {{
      height: 20mm;
      background: #FAFAED;
      color: #212121;
      border-top: 2mm solid #DFFF2F;
      padding: 0 11mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .bot-text {{
      font-size: 13.5pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
      color: #212121;
    }}
    .bot-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 12.5pt;
      font-weight: 600;
      color: #52524C;
      margin-left: 4mm;
      text-transform: none;
    }}
    .bot-pill {{
      background: #212121;
      color: #DFFF2F;
      padding: 1.5mm 4mm;
      font-size: 11pt;
      font-weight: 700;
      letter-spacing: 0.08em;
      white-space: nowrap;
    }}
  </style>
</head>
<body>

  <!-- BANNER 1 OF 3 (LEFT) -->
  <section class="page">
    <div class="seam-right"></div>
    <header class="top-band">
      <img class="banner-logo" src="{logo_simple}" alt="mushenzhen">
      <div style="display:flex;align-items:center;gap:4mm;">
        <span class="https-pill">HTTPS://</span>
        <span class="banner-tag">3D PRINT STATION</span>
      </div>
    </header>
    <main class="mega-band mega-band--left">
      <div class="mega-url">print.</div>
    </main>
    <footer class="bottom-band">
      <div class="bot-text">Upload 1-10 .stl files<span class="bot-zh">支持多模型与双色 AMS</span></div>
      <div class="bot-pill">PANEL 1 / 3 -&gt;</div>
    </footer>
  </section>

  <!-- BANNER 2 OF 3 (CENTER) -->
  <section class="page">
    <div class="seam-left"></div>
    <div class="seam-right"></div>
    <header class="top-band top-band--center">
      <span class="banner-kicker">LIVE QUEUE &middot; 3D PREVIEW</span>
      <span class="banner-zh">3D 打印与光固化工作站</span>
    </header>
    <main class="mega-band mega-band--center">
      <div class="mega-url">example.com</div>
    </main>
    <footer class="bottom-band" style="justify-content:center;">
      <div class="bot-text">Sign in with Mu Pass<span class="bot-zh">使用 Mu 通行证登录 · 实时查看打印时间</span></div>
    </footer>
  </section>

  <!-- BANNER 3 OF 3 (RIGHT) -->
  <section class="page">
    <div class="seam-left"></div>
    <header class="top-band">
      <div class="glyph-row">
        <img src="{glyph0}" alt="">
        <img src="{glyph1}" alt="">
        <img src="{glyph2}" alt="">
        <img src="{glyph3}" alt="">
      </div>
      <img class="banner-logo" src="{logo_mach_simple}" alt="mushenzhen machines">
    </header>
    <main class="mega-band mega-band--right">
      <div class="mega-url">/musz-print</div>
    </main>
    <footer class="bottom-band">
      <div class="bot-pill">&lt;- PANEL 3 / 3</div>
      <div class="bot-text">01-03 Bambu X2D &middot; 04-05 Formlabs SLA</div>
    </footer>
  </section>

</body>
</html>
"""


def render_pdf_and_qa_pngs(
    html_content: str,
    pdf_path: Path,
    qa_dir: Path,
    prefix: str,
    *,
    stitch_horizontal: bool = False,
) -> list[Path]:
    """Render HTML to print-ready A4 PDF via headless Chrome, then rasterize every page for QA."""
    if not CHROME_BIN.is_file():
        raise FileNotFoundError(f"Google Chrome not found at {CHROME_BIN}")

    pdf_path.parent.mkdir(parents=True, exist_ok=True)
    qa_dir.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory(prefix="musz_wallkit_") as tmpdir:
        html_file = Path(tmpdir) / f"{prefix}.html"
        html_file.write_text(html_content, encoding="utf-8")
        cmd = [
            str(CHROME_BIN),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--allow-file-access-from-files",
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            html_file.as_uri(),
        ]
        subprocess.run(cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

    # Rasterize every PDF page using native macOS PDFKit via Swift for exact pagination QA
    for old in qa_dir.glob(f"{prefix}-*.png"):
        old.unlink()
    swift_code = r"""
import Foundation
import PDFKit
import AppKit

let args = CommandLine.arguments
let pdfURL = URL(fileURLWithPath: args[1])
let outDir = URL(fileURLWithPath: args[2])
let prefix = args[3]
let scale: CGFloat = 2.0

guard let doc = PDFDocument(url: pdfURL) else {
    fputs("Failed to open PDF\n", stderr)
    exit(1)
}
for idx in 0..<doc.pageCount {
    guard let page = doc.page(at: idx) else { continue }
    let rect = page.bounds(for: .mediaBox)
    let w = Int((rect.width * scale).rounded())
    let h = Int((rect.height * scale).rounded())
    guard let rep = NSBitmapImageRep(
        bitmapDataPlanes: nil,
        pixelsWide: w,
        pixelsHigh: h,
        bitsPerSample: 8,
        samplesPerPixel: 4,
        hasAlpha: true,
        isPlanar: false,
        colorSpaceName: .deviceRGB,
        bytesPerRow: 0,
        bitsPerPixel: 0
    ) else { continue }
    NSGraphicsContext.saveGraphicsState()
    let ctx = NSGraphicsContext(bitmapImageRep: rep)!
    NSGraphicsContext.current = ctx
    let cg = ctx.cgContext
    cg.setFillColor(NSColor.white.cgColor)
    cg.fill(CGRect(x: 0, y: 0, width: w, height: h))
    cg.scaleBy(x: scale, y: scale)
    page.draw(with: .mediaBox, to: cg)
    NSGraphicsContext.restoreGraphicsState()
    if let data = rep.representation(using: .png, properties: [:]) {
        let outURL = outDir.appendingPathComponent(String(format: "%@-%02d.png", prefix, idx + 1))
        try! data.write(to: outURL)
    }
}
"""
    with tempfile.TemporaryDirectory(prefix="musz_pdfkit_") as stmp:
        swift_file = Path(stmp) / "rasterize.swift"
        swift_file.write_text(swift_code, encoding="utf-8")
        subprocess.run(
            ["swift", str(swift_file), str(pdf_path), str(qa_dir), prefix],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
    pages = sorted(qa_dir.glob(f"{prefix}-*.png"))
    if not pages:
        raise RuntimeError(f"PDFKit produced no pages for {pdf_path}")

    if stitch_horizontal and len(pages) > 1:
        imgs = [Image.open(p) for p in pages]
        gap = 8
        total_w = sum(im.width for im in imgs) + gap * (len(imgs) - 1)
        max_h = max(im.height for im in imgs)
        canvas = Image.new("RGB", (total_w, max_h), (210, 210, 200))
        x = 0
        for im in imgs:
            canvas.paste(im, (x, 0))
            x += im.width + gap
        stitched_path = qa_dir / f"{prefix}_stitched.png"
        canvas.save(stitched_path)
        pages.append(stitched_path)

    return pages


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate muShenzhen modular multi-A4 wall poster kit.")
    parser.add_argument("--url", default=DEFAULT_BASE_URL)
    parser.add_argument("--out-dir", default=str(DEFAULT_OUT_DIR))
    parser.add_argument(
        "--qa-dir",
        default=str(PROJECT_ROOT / "printables" / "output" / "qa"),
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    qa_dir = Path(args.qa_dir).resolve()

    wall_4xa4_pdf = out_dir / "MuShenzhen_Giant_Wall_Poster_4xA4.pdf"
    printers_5xa4_pdf = out_dir / "MuShenzhen_Printer_Wall_Sheets_5xA4.pdf"
    url_banner_3xa4_pdf = out_dir / "MuShenzhen_Giant_URL_Banner_3xA4_Landscape.pdf"

    old_3xa4 = out_dir / "MuShenzhen_Giant_Wall_Poster_3xA4_SideBySide.pdf"
    if old_3xa4.exists():
        old_3xa4.unlink()

    p1 = render_pdf_and_qa_pngs(
        build_giant_wall_poster_4xa4_html(args.url),
        wall_4xa4_pdf,
        qa_dir,
        "wall_4xa4",
        stitch_horizontal=True,
    )
    print(f"OK {wall_4xa4_pdf.name}: {len(p1) - 1} pages -> {wall_4xa4_pdf}")

    p2 = render_pdf_and_qa_pngs(
        build_printer_wall_sheets_5xa4_html(args.url),
        printers_5xa4_pdf,
        qa_dir,
        "printers_5xa4",
        stitch_horizontal=True,
    )
    print(f"OK {printers_5xa4_pdf.name}: {len(p2) - 1} pages -> {printers_5xa4_pdf}")

    p3 = render_pdf_and_qa_pngs(
        build_giant_url_banner_3xa4_landscape_html(),
        url_banner_3xa4_pdf,
        qa_dir,
        "url_banner_3xa4",
        stitch_horizontal=True,
    )
    print(f"OK {url_banner_3xa4_pdf.name}: {len(p3) - 1} pages -> {url_banner_3xa4_pdf}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
