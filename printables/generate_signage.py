#!/usr/bin/env python3
"""Generate official mushenzhen A4 3D Print Station Wall Poster and Machine QR Stickers PDFs + PNG previews."""

from __future__ import annotations

import argparse
import base64
import html
import io
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlencode

import qrcode
import qrcode.image.svg

PROJECT_ROOT = Path(__file__).resolve().parent.parent
BRAND_DIR = PROJECT_ROOT / "static" / "brand"
THUMBS_DIR = Path(__file__).resolve().parent / "hardware_thumbs"
CHROME_BIN = Path(
    os.environ.get("MUSZ_CHROME_BIN")
    or shutil.which("google-chrome")
    or shutil.which("chromium")
    or "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
)
DEFAULT_PREVIEW_DIR: Path | None = None


def make_qr_data_uri(payload: str) -> str:
    """Build a crisp, vector SVG QR code embedded as a base64 data URI."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=4,
    )
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(image_factory=qrcode.image.svg.SvgPathImage)
    buf = io.BytesIO()
    img.save(buf)
    svg_text = buf.getvalue().decode("utf-8")
    # Ensure solid white background and crisp #212121 modules
    svg_text = svg_text.replace('fill="#000000"', 'fill="#212121"')
    b64 = base64.b64encode(svg_text.encode("utf-8")).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def svg_data_uri(rel_path: str) -> str:
    """Read an official brand SVG from static/brand/ and return a data URI."""
    p = BRAND_DIR / rel_path
    if not p.is_file():
        raise FileNotFoundError(f"Missing official brand asset: {p}")
    raw = p.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/svg+xml;base64,{b64}"


def thumb_data_uri(filename: str) -> str:
    """Read a hardware thumbnail PNG from printables/hardware_thumbs/ and return a data URI."""
    p = THUMBS_DIR / filename
    if not p.is_file():
        raise FileNotFoundError(f"Missing hardware thumbnail: {p}")
    raw = p.read_bytes()
    b64 = base64.b64encode(raw).decode("ascii")
    return f"data:image/png;base64,{b64}"


def font_css() -> str:
    """Build local @font-face declarations using staged brand fonts (zero Google Fonts)."""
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


def build_poster_html(url: str, code: str) -> str:
    """Build A4 portrait Wall Poster HTML with 100% official mushenzhen Machines branding."""
    qr_uri = make_qr_data_uri(url)
    logo_musz = svg_data_uri("logos/mushenzhen-full-white.svg")
    logo_mach = svg_data_uri("logos/machines-full-white.svg")
    glyph0 = svg_data_uri("elements/machines-glyph-0.svg")
    glyph1 = svg_data_uri("elements/machines-glyph-1.svg")
    glyph2 = svg_data_uri("elements/machines-glyph-2.svg")
    glyph3 = svg_data_uri("elements/machines-glyph-3.svg")
    strip_svg = svg_data_uri("elements/musz_machines.svg")
    thumb_bambu = thumb_data_uri("bambu_x2d.png")
    thumb_ruby = thumb_data_uri("formlabs_ruby.png")
    thumb_quartz = thumb_data_uri("formlabs_quartz.png")

    safe_url = html.escape(url)
    safe_code = html.escape(code)

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>mushenzhen 3D Print Station A4 Wall Poster</title>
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
      width: 210mm;
      height: 297mm;
      overflow: hidden;
      background: #FAFAED;
      color: #212121;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .page {{
      width: 210mm;
      height: 297mm;
      display: flex;
      flex-direction: column;
      background-color: #FAFAED;
      background-image:
        linear-gradient(to right, rgba(33, 33, 33, 0.05) 1px, transparent 1px),
        linear-gradient(to bottom, rgba(33, 33, 33, 0.05) 1px, transparent 1px);
      background-size: 7mm 7mm;
    }}
    /* 1. Brand Header */
    .header-band {{
      background: #795E4B;
      border-bottom: 1.5mm solid #DFFF2F;
      padding: 5.2mm 10mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 8mm;
    }}
    .header-logo {{
      width: 52mm;
      height: auto;
      display: block;
    }}
    /* 2. Station Title Strip */
    .title-band {{
      background: #212121;
      color: #FFFFFF;
      padding: 4.2mm 10mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 6mm;
      border-bottom: 1mm solid #212121;
    }}
    .title-main {{
      margin: 0;
      font-size: 20.5pt;
      font-weight: 700;
      line-height: 1.08;
      letter-spacing: 0.03em;
      text-transform: uppercase;
      color: #FFFFFF;
    }}
    .title-zh {{
      margin: 1.2mm 0 0;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 11.5pt;
      font-weight: 600;
      color: #DFFF2F;
      letter-spacing: 0.04em;
    }}
    .glyph-row {{
      display: flex;
      align-items: center;
      gap: 2.2mm;
      flex-shrink: 0;
    }}
    .glyph-row img {{
      width: 10mm;
      height: 10mm;
      display: block;
    }}
    /* 3. Content Area */
    .body-wrap {{
      flex: 1 1 auto;
      padding: 5.2mm 10mm 4.8mm;
      display: flex;
      flex-direction: column;
      gap: 5.4mm;
    }}
    .hero-grid {{
      display: grid;
      grid-template-columns: 82mm 1fr;
      gap: 5.5mm;
      align-items: stretch;
    }}
    .qr-card {{
      background: #FFFFFF;
      border: 0.9mm solid #212121;
      box-shadow: 2mm 2mm 0 #212121;
      padding: 3.5mm;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: space-between;
      gap: 2.2mm;
    }}
    .qr-img {{
      width: 62mm;
      height: 62mm;
      display: block;
      background: #FFFFFF;
      border: 0.5mm solid #212121;
      padding: 1.2mm;
    }}
    .scan-cue {{
      width: 100%;
      background: #212121;
      color: #DFFF2F;
      text-align: center;
      padding: 2mm 2mm;
      font-size: 9.8pt;
      font-weight: 700;
      letter-spacing: 0.05em;
      text-transform: uppercase;
    }}
    .scan-cue-zh {{
      display: block;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 8.6pt;
      font-weight: 600;
      color: #FFFFFF;
      margin-top: 0.5mm;
      letter-spacing: 0.04em;
    }}
    .url-box {{
      width: 100%;
      text-align: center;
      font-size: 7.8pt;
      font-weight: 600;
      color: #212121;
      word-break: break-all;
      line-height: 1.2;
    }}
    .right-col {{
      display: flex;
      flex-direction: column;
      gap: 3.8mm;
      justify-content: space-between;
    }}
    .code-box {{
      background: #212121;
      border: 0.9mm solid #212121;
      box-shadow: 2mm 2mm 0 #795E4B;
      padding: 3.6mm 4mm 3.8mm;
      text-align: center;
    }}
    .code-label {{
      font-size: 8.6pt;
      font-weight: 700;
      letter-spacing: 0.09em;
      text-transform: uppercase;
      color: #FFFFFF;
      white-space: nowrap;
      line-height: 1.2;
    }}
    .code-label-zh {{
      display: block;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 8.4pt;
      font-weight: 500;
      color: #D9D9CF;
      margin-top: 0.8mm;
      letter-spacing: 0.08em;
      white-space: nowrap;
    }}
    .code-digits {{
      margin-top: 2.2mm;
      font-size: 20pt;
      font-weight: 700;
      line-height: 1.05;
      letter-spacing: 0.05em;
      color: #DFFF2F;
      font-variant-numeric: tabular-nums;
      white-space: nowrap;
    }}
    .steps-card {{
      background: #FFFFFF;
      border: 0.9mm solid #212121;
      padding: 3.2mm 4.2mm;
      display: flex;
      flex-direction: column;
      gap: 2.4mm;
      flex: 1 1 auto;
      justify-content: center;
    }}
    .steps-title {{
      font-size: 9pt;
      font-weight: 700;
      text-transform: uppercase;
      letter-spacing: 0.06em;
      color: #795E4B;
      border-bottom: 0.5mm solid #212121;
      padding-bottom: 1.2mm;
      margin: 0;
      white-space: nowrap;
    }}
    .step-row {{
      display: grid;
      grid-template-columns: 8.5mm 1fr;
      gap: 2.6mm;
      align-items: start;
    }}
    .step-num {{
      background: #212121;
      color: #DFFF2F;
      font-size: 9.2pt;
      font-weight: 700;
      text-align: center;
      padding: 0.9mm 0;
    }}
    .step-en {{
      font-size: 9.4pt;
      font-weight: 700;
      line-height: 1.2;
      color: #212121;
    }}
    .step-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 8.2pt;
      font-weight: 500;
      color: #4A4A44;
      margin-top: 0.35mm;
    }}
    .fleet-roster {{
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 2.6mm;
    }}
    .fleet-chip {{
      border: 0.7mm solid #212121;
      box-shadow: 1.1mm 1.1mm 0 #212121;
      background: #FFFFFF;
      display: flex;
      flex-direction: column;
    }}
    .fleet-chip-top {{
      padding: 1.5mm 2.2mm;
      font-size: 8.8pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      display: flex;
      justify-content: space-between;
      align-items: center;
      border-bottom: 0.5mm solid #212121;
      white-space: nowrap;
    }}
    .fleet-chip-photo {{
      background: #FFFFFF;
      height: 26.5mm;
      padding: 1.5mm 1.8mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .fleet-chip-photo img {{
      width: 100%;
      height: 23.5mm;
      object-fit: contain;
      object-position: center bottom;
      display: block;
    }}
    .fleet-chip-sub {{
      padding: 1.2mm 1.6mm;
      background: #FAFAED;
      border-top: 0.4mm solid #D8D8CE;
      font-size: 7.2pt;
      font-weight: 700;
      color: #212121;
      text-transform: uppercase;
      letter-spacing: 0.03em;
      text-align: center;
      white-space: nowrap;
    }}
    /* 4. Rules Grid */
    .rules-grid {{
      display: grid;
      grid-template-columns: 1fr 1fr;
      gap: 5.5mm;
    }}
    .rule-card {{
      background: #FFFFFF;
      border: 0.9mm solid #212121;
      display: flex;
      flex-direction: column;
    }}
    .rule-head {{
      background: #795E4B;
      color: #FFFFFF;
      padding: 2.3mm 3.8mm;
      border-bottom: 0.7mm solid #212121;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 2.5mm;
    }}
    .rule-head--sla {{
      background: #212121;
    }}
    .rule-head-title {{
      font-size: 9.6pt;
      font-weight: 700;
      letter-spacing: 0.04em;
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .rule-head-tag {{
      background: #DFFF2F;
      color: #212121;
      font-size: 7.4pt;
      font-weight: 700;
      padding: 0.6mm 1.8mm;
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .rule-head-tag--blue {{
      background: #00B3FA;
      color: #212121;
    }}
    .rule-body {{
      padding: 3.3mm 4mm;
      margin: 0;
      list-style: none;
      display: flex;
      flex-direction: column;
      gap: 2.4mm;
    }}
    .rule-body li {{
      padding-left: 2.8mm;
      border-left: 1mm solid #795E4B;
    }}
    .rule-card--sla .rule-body li {{
      border-left-color: #00B3FA;
    }}
    .rule-en {{
      font-size: 8.9pt;
      font-weight: 700;
      line-height: 1.18;
      color: #212121;
    }}
    .rule-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 8pt;
      font-weight: 500;
      color: #4A4A44;
      margin-top: 0.35mm;
    }}
    /* 5. Strip + Footer */
    .strip-wrap {{
      margin-top: auto;
      border: 0.7mm solid #212121;
      background: #FFFFFF;
      padding: 1.6mm 4mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .strip-wrap img {{
      height: 8mm;
      width: auto;
      display: block;
    }}
    .footer-band {{
      background: #212121;
      color: #FFFFFF;
      border-top: 1.2mm solid #795E4B;
      padding: 3.4mm 10mm;
      display: flex;
      align-items: center;
      justify-content: space-between;
      font-size: 9pt;
    }}
    .footer-left {{
      color: #DFFF2F;
      font-weight: 700;
      letter-spacing: 0.06em;
    }}
    .footer-right {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-weight: 500;
      color: #FAFAED;
    }}
  </style>
</head>
<body>
  <div class="page">
    <header class="header-band">
      <img class="header-logo" src="{logo_musz}" alt="mushenzhen">
      <img class="header-logo" src="{logo_mach}" alt="mushenzhen machines">
    </header>

    <section class="title-band">
      <div>
        <h1 class="title-main">3D Print &amp; Formlabs SLA Station</h1>
        <div class="title-zh">3D 打印与光固化工作站 · 扫码排队与进度看板</div>
      </div>
      <div class="glyph-row">
        <img src="{glyph0}" alt="">
        <img src="{glyph1}" alt="">
        <img src="{glyph2}" alt="">
        <img src="{glyph3}" alt="">
      </div>
    </section>

    <main class="body-wrap">
      <section class="hero-grid">
        <div class="qr-card">
          <img class="qr-img" src="{qr_uri}" alt="Station QR Code">
          <div class="scan-cue">
            Scan to open the print queue
            <span class="scan-cue-zh">扫码打开打印队列</span>
          </div>
          <div class="url-box">{safe_url}</div>
        </div>

        <div class="right-col">
          <div class="code-box">
            <div class="code-label">Sign in with Mu Pass or staff access</div>
            <div class="code-label-zh">使用 Mu 通行证或工作人员账号登录</div>
            <div class="code-digits">UPLOAD .STL</div>
          </div>

          <div class="steps-card">
            <h2 class="steps-title">How to queue / 排队流程</h2>
            <div class="step-row">
              <div class="step-num">01</div>
              <div>
                <div class="step-en">Choose your filament color or resin and check the queue</div>
                <div class="step-zh">选择耗材颜色或树脂并查看实时队列</div>
              </div>
            </div>
            <div class="step-row">
              <div class="step-num">02</div>
              <div>
                <div class="step-en">Upload 1-10 .stl files (FDM or SLA) and verify the 3D preview</div>
                <div class="step-zh">上传 1-10 个 .stl 模型文件并确认 3D 预览与时长</div>
              </div>
            </div>
            <div class="step-row">
              <div class="step-num">03</div>
              <div>
                <div class="step-en">Collect your print when it shows Ready</div>
                <div class="step-zh">任务显示待取件后领取成品</div>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section class="fleet-roster" aria-label="Station Fleet">
        <div class="fleet-chip">
          <div class="fleet-chip-top" style="background:#F58A00;color:#212121;"><span>01</span><span>AMBER</span></div>
          <div class="fleet-chip-photo"><img src="{thumb_bambu}" alt="01 AMBER Bambu Lab X2D"></div>
          <div class="fleet-chip-sub">Bambu X2D · FDM</div>
        </div>
        <div class="fleet-chip">
          <div class="fleet-chip-top" style="background:#1B5CE8;color:#FFFFFF;"><span>02</span><span>COBALT</span></div>
          <div class="fleet-chip-photo"><img src="{thumb_bambu}" alt="02 COBALT Bambu Lab X2D"></div>
          <div class="fleet-chip-sub">Bambu X2D · FDM</div>
        </div>
        <div class="fleet-chip">
          <div class="fleet-chip-top" style="background:#008F5A;color:#FFFFFF;"><span>03</span><span>JADE</span></div>
          <div class="fleet-chip-photo"><img src="{thumb_bambu}" alt="03 JADE Bambu Lab X2D"></div>
          <div class="fleet-chip-sub">Bambu X2D · FDM</div>
        </div>
        <div class="fleet-chip">
          <div class="fleet-chip-top" style="background:#DC1E3C;color:#FFFFFF;"><span>04</span><span>RUBY</span></div>
          <div class="fleet-chip-photo"><img src="{thumb_ruby}" alt="04 RUBY Formlabs Form Studio"></div>
          <div class="fleet-chip-sub">Formlabs · SLA</div>
        </div>
        <div class="fleet-chip">
          <div class="fleet-chip-top" style="background:#7C3AED;color:#FFFFFF;"><span>05</span><span>QUARTZ</span></div>
          <div class="fleet-chip-photo"><img src="{thumb_quartz}" alt="05 QUARTZ Formlabs Form Studio"></div>
          <div class="fleet-chip-sub">Formlabs · SLA</div>
        </div>
      </section>

      <section class="rules-grid">
        <div class="rule-card">
          <div class="rule-head">
            <span class="rule-head-title">01–03 FDM / 熔融打印</span>
            <span class="rule-head-tag">BAMBU X2D</span>
          </div>
          <ul class="rule-body">
            <li>
              <div class="rule-en">Daytime limit: 3 hours per print</div>
              <div class="rule-zh">日间单次打印上限 3 小时，提高设备周转</div>
            </li>
            <li>
              <div class="rule-en">Use Overnight for jobs over 3 hours</div>
              <div class="rule-zh">超过 3 小时任务请选择过夜队列排队</div>
            </li>
            <li>
              <div class="rule-en">Staff check the build plate and start the print</div>
              <div class="rule-zh">管理员确认底板已清后启动打印</div>
            </li>
          </ul>
        </div>

        <div class="rule-card rule-card--sla">
          <div class="rule-head rule-head--sla">
            <span class="rule-head-title">04–05 SLA / 光固化</span>
            <span class="rule-head-tag rule-head-tag--blue">W · C · WC</span>
          </div>
          <ul class="rule-body">
            <li>
              <div class="rule-en">Operator runs plate batching, Wash (W), Cure (C)</div>
              <div class="rule-zh">仅限管理员操作拼盘、IPA 清洗(W)与 UV 固化(C)</div>
            </li>
            <li>
              <div class="rule-en">Same-resin jobs pool on 04 RUBY / 05 QUARTZ</div>
              <div class="rule-zh">相同树脂型号任务自动归组等待拼盘打印</div>
            </li>
            <li>
              <div class="rule-en">Wear nitrile gloves near uncured resin &amp; IPA</div>
              <div class="rule-zh">靠近未固化树脂与酒精清洗槽须佩戴丁腈手套</div>
            </li>
          </ul>
        </div>
      </section>

      <div class="strip-wrap">
        <img src="{strip_svg}" alt="mushenzhen machines">
      </div>
    </main>

    <footer class="footer-band">
      <span class="footer-left">mushenzhen · a city for makers</span>
      <span class="footer-right">视觉素材来源：mushenzhen</span>
    </footer>
  </div>
</body>
</html>
"""


def build_stickers_html(url: str, code: str) -> str:
    """Build A4 cut-out sheet with all 5 named per-machine deep-link QR sticker cards."""
    logo_simple = svg_data_uri("logos/mushenzhen-simple-white.svg")
    machines = [
        {
            "id": "01-amber",
            "num": "01",
            "name": "AMBER",
            "accent": "#F58A00",
            "num_ink": "#212121",
            "sub_en": "Bambu Lab X2D · FDM Filament (PLA / PETG / TPU)",
            "sub_zh": "熔融打印 · 日间上限 3 小时 · 预约排队或上报故障",
            "badge": "FDM TRACK",
            "badge_cls": "badge--green",
            "header_cls": "card-head--brown",
        },
        {
            "id": "02-cobalt",
            "num": "02",
            "name": "COBALT",
            "accent": "#1B5CE8",
            "num_ink": "#FFFFFF",
            "sub_en": "Bambu Lab X2D · FDM Filament (PLA / PETG / TPU)",
            "sub_zh": "熔融打印 · 日间上限 3 小时 · 预约排队或上报故障",
            "badge": "FDM TRACK",
            "badge_cls": "badge--green",
            "header_cls": "card-head--brown",
        },
        {
            "id": "03-jade",
            "num": "03",
            "name": "JADE",
            "accent": "#008F5A",
            "num_ink": "#FFFFFF",
            "sub_en": "Bambu Lab X2D · FDM Filament (PLA / PETG / TPU)",
            "sub_zh": "熔融打印 · 日间上限 3 小时 · 预约排队或上报故障",
            "badge": "FDM TRACK",
            "badge_cls": "badge--green",
            "header_cls": "card-head--brown",
        },
        {
            "id": "04-ruby",
            "num": "04",
            "name": "RUBY",
            "accent": "#DC1E3C",
            "num_ink": "#FFFFFF",
            "sub_en": "Formlabs Form Studio 1 · SLA Resin + Wash (W) / Cure (C)",
            "sub_zh": "光固化树脂 · 仅限管理员拼盘、清洗与固化",
            "badge": "OPERATOR ONLY",
            "badge_cls": "badge--blue",
            "header_cls": "card-head--ink",
        },
        {
            "id": "05-quartz",
            "num": "05",
            "name": "QUARTZ",
            "accent": "#7C3AED",
            "num_ink": "#FFFFFF",
            "sub_en": "Formlabs Form Studio 1 · SLA Resin + Wash (W) / Cure (C)",
            "sub_zh": "光固化树脂 · 仅限管理员拼盘、清洗与固化",
            "badge": "OPERATOR ONLY",
            "badge_cls": "badge--blue",
            "header_cls": "card-head--ink",
        },
    ]

    sep = "&" if "?" in url else "?"
    cards_html = []
    for m in machines:
        deep_url = f"{url}{sep}{urlencode({'machine': m['id']})}"
        qr_uri = make_qr_data_uri(deep_url)
        cards_html.append(
            f"""
            <div class="cut-frame">
              <article class="sticker">
                <div class="card-head {m['header_cls']}">
                  <img class="sticker-logo" src="{logo_simple}" alt="mushenzhen">
                  <div class="head-right">
                    <span class="badge {m['badge_cls']}">{html.escape(m['badge'])}</span>
                  </div>
                </div>
                <div class="card-body">
                  <div class="card-info">
                    <div class="name-row">
                      <div class="num-swatch" style="background:{m['accent']};color:{m['num_ink']};">{html.escape(m['num'])}</div>
                      <div>
                        <h2 class="machine-title">{html.escape(m['num'])} · {html.escape(m['name'])}</h2>
                        <div class="machine-sub-en">{html.escape(m['sub_en'])}</div>
                        <div class="machine-sub-zh">{html.escape(m['sub_zh'])}</div>
                      </div>
                    </div>
                    <div class="qr-instruction">Sign in to Mu. Select {m['num']} {m['name']}.
                      <span lang="zh-CN">登录 Mu 后，选择对应打印机</span>
                    </div>
                    <div class="deep-url">{html.escape(deep_url)}</div>
                  </div>
                  <div class="qr-wrap">
                    <img src="{qr_uri}" alt="{html.escape(m['num'])} {html.escape(m['name'])} QR">
                  </div>
                </div>
              </article>
            </div>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8">
  <title>mushenzhen Machine QR Stickers A4 (01-05)</title>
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
      width: 210mm;
      height: 297mm;
      overflow: hidden;
      background: #FAFAED;
      color: #212121;
      font-family: "Chakra Petch", "IBM Plex Sans SC", sans-serif;
    }}
    .sheet {{
      width: 210mm;
      height: 297mm;
      padding: 6mm 10mm 5.5mm;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 2.2mm;
      background: #FAFAED;
    }}
    .sheet-top {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-bottom: 0.7mm solid #212121;
      padding-bottom: 1.6mm;
      font-size: 8.8pt;
      font-weight: 700;
      letter-spacing: 0.06em;
      text-transform: uppercase;
    }}
    .sheet-top-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-weight: 500;
      color: #52524C;
      text-transform: none;
    }}
    .cards-stack {{
      flex: 1 1 auto;
      display: flex;
      flex-direction: column;
      justify-content: space-between;
      gap: 2.2mm;
    }}
    .cut-frame {{
      border: 0.4mm dashed #795E4B;
      padding: 1.4mm;
      background: #FFFFFF;
    }}
    .sticker {{
      border: 0.75mm solid #212121;
      background: #FAFAED;
      display: flex;
      flex-direction: column;
    }}
    .card-head {{
      padding: 1.8mm 3.8mm;
      border-bottom: 0.9mm solid #DFFF2F;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 4mm;
    }}
    .card-head--brown {{
      background: #795E4B;
    }}
    .card-head--ink {{
      background: #212121;
    }}
    .sticker-logo {{
      width: 34mm;
      height: auto;
      display: block;
    }}
    .head-right {{
      display: flex;
      align-items: center;
      gap: 2mm;
    }}
    .badge {{
      font-size: 7.2pt;
      font-weight: 700;
      letter-spacing: 0.06em;
      padding: 0.7mm 2mm;
      border: 0.45mm solid #212121;
      text-transform: uppercase;
    }}
    .badge--green {{
      background: #DFFF2F;
      color: #212121;
    }}
    .badge--blue {{
      background: #00B3FA;
      color: #212121;
    }}
    .code-chip {{
      background: #212121;
      color: #DFFF2F;
      border: 0.45mm solid #DFFF2F;
      font-size: 7.6pt;
      font-weight: 700;
      padding: 0.7mm 2mm;
      letter-spacing: 0.08em;
      font-variant-numeric: tabular-nums;
    }}
    .card-body {{
      padding: 2mm 3.8mm;
      display: grid;
      grid-template-columns: 1fr 29mm;
      gap: 3.5mm;
      align-items: center;
      background: #FFFFFF;
    }}
    .card-info {{
      display: flex;
      flex-direction: column;
      gap: 1.6mm;
    }}
    .name-row {{
      display: flex;
      align-items: center;
      gap: 3mm;
    }}
    .num-swatch {{
      width: 13mm;
      height: 13mm;
      border: 0.7mm solid #212121;
      flex-shrink: 0;
      display: flex;
      align-items: center;
      justify-content: center;
      font-size: 15pt;
      font-weight: 700;
      font-variant-numeric: tabular-nums;
    }}
    .machine-title {{
      margin: 0;
      font-size: 16pt;
      font-weight: 700;
      line-height: 1.05;
      color: #212121;
    }}
    .machine-sub-en {{
      font-size: 8.4pt;
      font-weight: 700;
      color: #795E4B;
      margin-top: 0.6mm;
    }}
    .machine-sub-zh {{
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 7.8pt;
      font-weight: 500;
      color: #4A4A44;
      margin-top: 0.3mm;
    }}
    .qr-instruction {{
      font-size: 8pt;
      font-weight: 700;
      color: #212121;
    }}
    .qr-instruction span {{
      margin-left: 2mm;
      font-family: "IBM Plex Sans SC", sans-serif;
      font-size: 7.8pt;
      font-weight: 500;
    }}
    .deep-url {{
      font-size: 7.2pt;
      font-weight: 600;
      color: #52524C;
      word-break: break-all;
    }}
    .qr-wrap {{
      background: #FFFFFF;
      border: 0.65mm solid #212121;
      padding: 1.2mm;
      width: 29mm;
      height: 29mm;
      display: flex;
      align-items: center;
      justify-content: center;
    }}
    .qr-wrap img {{
      width: 26mm;
      height: 26mm;
      display: block;
    }}
    .sheet-foot {{
      display: flex;
      align-items: center;
      justify-content: space-between;
      border-top: 0.7mm solid #212121;
      padding-top: 1.6mm;
      font-size: 8.4pt;
    }}
    .sheet-foot-left {{
      font-weight: 700;
      color: #212121;
    }}
    .sheet-foot-right {{
      font-family: "IBM Plex Sans SC", sans-serif;
      color: #52524C;
    }}
  </style>
</head>
<body>
  <div class="sheet">
    <div class="sheet-top">
      <span>mushenzhen · Per-Machine QR Stickers (A4)</span>
      <span class="sheet-top-zh">沿虚线裁剪，张贴在对应打印机旁</span>
    </div>
    <div class="cards-stack">
      {"".join(cards_html)}
    </div>
    <div class="sheet-foot">
      <span class="sheet-foot-left">mushenzhen · a city for makers</span>
      <span class="sheet-foot-right">视觉素材来源：mushenzhen</span>
    </div>
  </div>
</body>
</html>
"""


def render_with_chrome(html_content: str, pdf_path: Path, png_path: Path) -> None:
    """Render an HTML A4 sheet to exact print PDF and 2x high-res PNG preview via headless Chrome."""
    if not CHROME_BIN.is_file():
        raise FileNotFoundError(f"Google Chrome not found at {CHROME_BIN}")

    with tempfile.TemporaryDirectory(prefix="musz_signage_") as tmpdir:
        tmp = Path(tmpdir)
        html_file = tmp / "sheet.html"
        html_file.write_text(html_content, encoding="utf-8")
        file_uri = html_file.as_uri()

        base_flags = [
            str(CHROME_BIN),
            "--headless=new",
            "--disable-gpu",
            "--no-sandbox",
            "--allow-file-access-from-files",
            "--hide-scrollbars",
        ]

        # 1. Print to A4 PDF
        pdf_cmd = base_flags + [
            "--no-pdf-header-footer",
            f"--print-to-pdf={pdf_path}",
            file_uri,
        ]
        subprocess.run(pdf_cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)

        # 2. High-res 2x screenshot matching exact 210mm x 297mm @ 96 DPI (794 x 1123 -> 1588 x 2246 px)
        png_cmd = base_flags + [
            "--window-size=794,1123",
            "--force-device-scale-factor=2",
            f"--screenshot={png_path}",
            file_uri,
        ]
        subprocess.run(png_cmd, check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate mushenzhen 3D print station A4 signage PDFs and previews.")
    parser.add_argument(
        "--url",
        default="https://print.example.com/musz-print",
        help="Public URL of the print station",
    )
    parser.add_argument("--code", default="4829", help="4-digit station access code")
    parser.add_argument(
        "--out-dir",
        default=str(PROJECT_ROOT / "printables" / "output"),
        help="Output directory for generated PDFs",
    )
    parser.add_argument(
        "--preview-dir",
        default=str(DEFAULT_PREVIEW_DIR) if (DEFAULT_PREVIEW_DIR and DEFAULT_PREVIEW_DIR.is_dir()) else "",
        help="Directory to export high-res PNG previews",
    )
    args = parser.parse_args()

    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    poster_pdf = out_dir / "mushenzhen_3d_print_poster_A4.pdf"
    stickers_pdf = out_dir / "mushenzhen_machine_stickers_A4.pdf"
    poster_png = out_dir / "poster_A4_preview.png"
    stickers_png = out_dir / "stickers_A4_preview.png"

    print(f"Generating poster for {args.url} (code {args.code})...")
    render_with_chrome(build_poster_html(args.url, args.code), poster_pdf, poster_png)
    print(f"  PDF: {poster_pdf}")

    print("Generating per-machine QR stickers sheet...")
    render_with_chrome(build_stickers_html(args.url, args.code), stickers_pdf, stickers_png)
    print(f"  PDF: {stickers_pdf}")

    if args.preview_dir:
        pdir = Path(args.preview_dir).resolve()
        pdir.mkdir(parents=True, exist_ok=True)
        if pdir != out_dir:
            shutil.copy2(poster_png, pdir / "poster_A4_preview.png")
            shutil.copy2(stickers_png, pdir / "stickers_A4_preview.png")
        print(f"  Previews exported to: {pdir}")

    return 0


if __name__ == "__main__":
    sys.exit(main())
